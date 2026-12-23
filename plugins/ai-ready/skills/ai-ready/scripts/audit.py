# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml==6.0.5"]
# ///
"""Audit a repo: which quality gates are working, there but not working, or missing?

Read-only. Never runs the repo's code and never prints a secret value.

    uv run audit.py PATH [--json] [--no-github] [--no-scan]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

MAX_FILE = 1_000_000
# A repo's own git settings must not make a read-only command run or fetch anything.
SAFE_ENV = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}
SAFE_GIT = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null"]

SECRETS = re.compile(r"gitleaks|trufflehog|detect-secrets|ggshield", re.IGNORECASE)
TESTS = re.compile(
    r"pytest|unittest|vitest|jest|playwright test|\bgo test|cargo test|\b(?:make|just|task) test"
    r"|(?:npm|pnpm|yarn)(?: run)? test|tox\b|nox\b",
    re.IGNORECASE,
)
LINT = re.compile(r"\bruff\b|lint-staged|flake8|pylint|eslint|biome|pre[-_]commit(?:@\S+)? run", re.IGNORECASE)
FORMAT = re.compile(
    r"ruff-format|lint-staged|ruff format|\bblack\b|prettier|biome|pre[-_]commit(?:@\S+)? run", re.IGNORECASE
)
TYPES = re.compile(r"\bmypy\b|pyright|\btsc\b|typecheck|type-check|\bty check", re.IGNORECASE)
DEP_AUDIT = re.compile(
    r"pip[-_]audit|(?:npm|pnpm|yarn)(?: npm)? audit|osv-scanner|dependency-review|trivy|snyk", re.IGNORECASE
)
BUILD = re.compile(r"(?:npm|pnpm|yarn) run build|docker build|python3? -m build|uv build|next build|vite build")
# Asking a tool for its version, or listing tests, checks nothing.
IDLE = re.compile(
    r"\s--(?:version|help|collect-only|co)\b|\s-V\s*$"
    r"|(?:gitleaks|trufflehog|osv-scanner|trivy|snyk|ruff)[\"']?\s+(?:version|help)\s*$"
)
# Installing a tool, or downloading it, is not running it.
SETUP = re.compile(
    r"\b(?:pip3?|pipx|uv|npm|pnpm|yarn|brew|apt|apt-get|go|cargo)\b[^\n]*?\s(?:install|add|sync|ci|i)\b"
    r"|^\s*(?:curl|wget|tar|unzip|chmod|sudo mv|mv|cp|echo|export|cd|mkdir|sha256sum)\b|^\s*\w+=\S*\s*$",
    re.IGNORECASE,
)
FULL_SHA = re.compile(r"@[0-9a-f]{40}$")
ENV_FILE = re.compile(r"(^|/)\.env(\.[^/]*)?$")
ENV_SAMPLE = re.compile(r"\.env\.(example|sample|template)$")


@dataclass
class Check:
    id: str
    gate: str
    status: str  # ok | broken | missing | unknown | na
    detail: str
    fix: str = ""


# ---------------------------------------------------------------- helpers


def run(cmd: list[str], cwd: Path | None = None, timeout: int = 60) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            cmd, cwd=cwd, env=SAFE_ENV, capture_output=True, text=True, timeout=timeout, errors="replace", check=False
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 127, "", type(e).__name__)


def clean(text: str) -> str:
    """Make control and direction-changing characters visible."""
    return "".join(c if c.isprintable() else f"\\x{ord(c):02x}" for c in text)


def listed(items: list[str], limit: int = 5) -> str:
    more = f" and {len(items) - limit} more" if len(items) > limit else ""
    return ", ".join(items[:limit]) + more


def as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


class Loader(yaml.SafeLoader):
    """Safe loading, minus the trick where a tiny file expands to gigabytes."""

    aliases = 0

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            self.aliases += 1
            if self.aliases > 20:
                raise yaml.YAMLError("too many aliases")
        return super().compose_node(parent, index)


class Repo:
    def __init__(self, path: Path):
        self.path = path.resolve()
        self.bad_yaml: list[str] = []
        self.is_git = self.git("rev-parse", "--is-inside-work-tree").returncode == 0
        self.tracked = [f for f in self.git("ls-files", "-z").stdout.split("\0") if f] if self.is_git else []
        self.hooks = self._hooks()
        self.workflows = self._workflows()

    def git(self, *args: str) -> subprocess.CompletedProcess:
        return run(["git", *SAFE_GIT, *args], cwd=self.path)

    def read(self, name: str) -> str | None:
        """Text of a file in the repo. Links that lead outside the repo are never followed."""
        p = self.path / name
        try:
            real = p.resolve(strict=True)
            if not real.is_relative_to(self.path) or not real.is_file() or real.stat().st_size > MAX_FILE:
                return None
            return real.read_text(errors="replace")
        except OSError:
            return None

    def load_yaml(self, name: str) -> dict:
        text = self.read(name)
        if text is None:
            return {}
        try:
            data = yaml.load(text, Loader)
        except (yaml.YAMLError, ValueError, RecursionError):
            data = None
        if not isinstance(data, dict):
            self.bad_yaml.append(name)
            return {}
        return data

    def _hooks(self) -> list[dict]:
        """Every local hook as {id, text, stages, own_entry}."""
        cfg = self.load_yaml(".pre-commit-config.yaml")
        installed = as_list(cfg.get("default_install_hook_types")) or ["pre-commit"]
        default = as_list(cfg.get("default_stages")) or installed
        rename = {"commit": "pre-commit", "push": "pre-push"}
        out = []
        for repo in as_list(cfg.get("repos")):
            if not isinstance(repo, dict):
                continue
            for hook in as_list(repo.get("hooks")):
                if not isinstance(hook, dict):
                    continue
                args = " ".join(map(str, as_list(hook.get("args"))))
                out.append(
                    {
                        "id": str(hook.get("id", "")),
                        "text": f"{hook.get('id', '')} {hook.get('entry', '')} {args}",
                        "stages": [rename.get(s, s) for s in map(str, as_list(hook.get("stages")) or default)],
                        "own_entry": "entry" in hook,
                        "blocks": str(hook.get("language")) == "fail",
                        "files": str(hook.get("files", "")),
                        "always": hook.get("always_run") is True,
                    }
                )
        for stage in ("pre-commit", "pre-push"):
            text = self.read(f".husky/{stage}")
            if text:
                out.append(
                    {
                        "id": "husky",
                        "text": text,
                        "stages": [stage],
                        "own_entry": True,
                        "blocks": False,
                        "files": "",
                        "always": True,
                    }
                )
        return out

    def hooks_at(self, stage: str, pattern: re.Pattern) -> list[dict]:
        return [h for h in self.hooks if stage in h["stages"] and pattern.search(h["text"])]

    def _workflows(self) -> dict[str, dict]:
        folder = self.path / ".github" / "workflows"
        if not folder.is_dir() or not folder.resolve().is_relative_to(self.path):
            return {}
        names = sorted(p.name for p in folder.iterdir() if p.suffix in (".yml", ".yaml"))
        found = {n: self.load_yaml(f".github/workflows/{n}") for n in names}
        return {n: w for n, w in found.items() if w}


def triggers(wf: dict) -> dict:
    on = wf.get("on", wf.get(True))  # YAML 1.1 reads a bare `on` as true
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {str(k): None for k in on}
    return on if isinstance(on, dict) else {}


def jobs(wf: dict) -> dict[str, dict]:
    found = wf.get("jobs")
    return {str(k): v for k, v in found.items() if isinstance(v, dict)} if isinstance(found, dict) else {}


def steps(job: dict) -> list[dict]:
    return [s for s in as_list(job.get("steps")) if isinstance(s, dict)]


def step_with(step: dict) -> dict:
    value = step.get("with")
    return value if isinstance(value, dict) else {}


def step_text(step: dict) -> str:
    """The commands a step really runs. Leaves out comments, setup, and anything after `||`."""
    text = f"{step.get('uses', '')}\n{step.get('run', '')}"
    text = re.sub(r"^\s*#.*$", "", text, flags=re.MULTILINE)
    text = re.sub(r"\bSKIP=\S+", "", text)  # SKIP=gitleaks means gitleaks does NOT run
    parts = re.split(r"\n|&&|;", text.replace("\\\n", " "))
    return "\n".join(p for p in parts if not SETUP.search(p) and not IDLE.search(p))


def never(cond) -> bool:
    return cond is False or str(cond).strip().lower() in ("false", "${{ false }}")


def depends(job: dict) -> bool:
    """True if an `if` we can't judge decides whether this runs."""
    cond = str(job.get("if", "")).strip()
    return bool(cond) and not re.fullmatch(r"(?:\$\{\{)?\s*(?:always|success|!\s*cancelled)\(\)\s*(?:\}\})?", cond)


def commands(step: dict, pattern: re.Pattern) -> list[str]:
    return [c for c in step_text(step).splitlines() if pattern.search(c)]


def excused(job: dict, step: dict, pattern: re.Pattern) -> bool:
    """True if this step can fail without failing the run."""
    if job.get("continue-on-error") or step.get("continue-on-error"):
        return True
    raw = str(step.get("run", "")).replace("\\\n", " ").splitlines()

    def swallowed(command: str) -> bool:
        # Look at the rest of the line too: in `a && b || true` neither one can fail.
        line = next((ln for ln in raw if command.strip() in ln), command)
        rest = line[line.find(command.strip()) :].split(";")[0]
        return bool(re.search(r"\|\|(?!\s*exit [1-9])", rest))

    found = commands(step, pattern)
    return bool(found) and all(map(swallowed, found))


def default_shell(level: dict) -> str | None:
    defaults = level.get("defaults")
    run_ = defaults.get("run") if isinstance(defaults, dict) else None
    return run_.get("shell") if isinstance(run_, dict) else None


def piped(wf: dict, job: dict, step: dict, pattern: re.Pattern) -> bool:
    """True if the check is piped into something else, which can hide a failure."""
    shell = str(step.get("shell") or default_shell(job) or default_shell(wf) or "")
    # GitHub turns pipefail on for exactly `bash`, and not for a custom command line.
    if shell == "bash" or "pipefail" in shell + str(step.get("run")):
        return False
    found = commands(step, pattern)
    return bool(found) and all(re.search(r"(?<!\|)\|(?!\|)", c[pattern.search(c).start() :]) for c in found)  # type: ignore[union-attr]


def reads_history(text: str) -> bool:
    """True if gitleaks reads commits here. `gitleaks dir` only reads the files that are there now."""
    if "gitleaks-action" in text:
        return True
    for line in re.split(r"\n|&&|;", text.lower().replace("\\\n", " ")):
        words = line.partition("gitleaks")[2].replace("=true", "").split()
        mode = next((w for w in words if w in ("git", "detect", "dir", "directory", "file", "protect", "stdin")), None)
        if mode in ("git", "detect") and not {"--no-git", "--staged", "--pre-commit"} & set(words):
            return True
    return False


# ---------------------------------------------------------------- local gates


def check_instructions(r: Repo) -> list[Check]:
    name = next((n for n in ("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md") if r.read(n)), None)
    gate = "Agent instructions"
    if not name:
        return [
            Check(
                "instructions",
                gate,
                "missing",
                "no AGENTS.md or CLAUDE.md",
                "Add a short AGENTS.md: build, test, off limits, known traps.",
            )
        ]
    text = r.read(name) or ""
    lines = text.count("\n") + 1
    if not TESTS.search(text):
        return [
            Check(
                "instructions", gate, "broken", f"{name} never says how to run the tests", "Add the exact test command."
            )
        ]
    if lines > 200:
        return [
            Check(
                "instructions",
                gate,
                "broken",
                f"{name} is {lines} lines; long files get followed less reliably",
                "Cut it to what an agent can't work out from the code.",
            )
        ]
    return [Check("instructions", gate, "ok", f"{name}, {lines} lines, says how to test")]


def check_hooks(r: Repo) -> list[Check]:
    out = []
    gate = "Commit"

    def simple(cid, name, pattern, fix):
        hit = r.hooks_at("pre-commit", pattern)
        out.append(
            Check(
                cid,
                gate,
                "ok" if hit else "missing",
                f"{name}: {hit[0]['id']}" if hit else f"no {name} at commit",
                "" if hit else fix,
            )
        )

    if not r.hooks:
        out.append(Check("hooks", gate, "missing", "no commit or push hooks", "Add .pre-commit-config.yaml."))
    else:
        out.append(installed_hooks(r))
    simple("commit-secrets", "secret scan", SECRETS, "Add the gitleaks hook.")
    simple("commit-lint", "lint", LINT, "Add the linter as a hook.")
    simple("commit-format", "format check", FORMAT, "Add the formatter as a hook.")
    if TYPES.search(" ".join(h["text"] for h in r.hooks)):
        out.append(Check("types", gate, "ok", "type check runs as a hook"))
    elif any(
        TYPES.search(step_text(s)) and not excused(j, s, TYPES)
        for w in r.workflows.values()
        for j in jobs(w).values()
        for s in steps(j)
    ):
        out.append(Check("types", gate, "ok", "type check runs in CI"))
    else:
        out.append(Check("types", gate, "missing", "no type check", "Add tsc, mypy or pyright at commit or in CI."))
    simple(
        "commit-main",
        "block on committing to main",
        # With no arguments it protects main and master.
        re.compile(r"no-commit-to-branch(?!.*(?:-b|--branch)(?!.*\b(?:main|master)\b))"),
        "Add no-commit-to-branch for main.",
    )

    env_hook = [h for h in r.hooks if h["blocks"] and "env" in h["files"] and "pre-commit" in h["stages"]]
    tracked = [f for f in r.tracked if ENV_FILE.search(f) and not ENV_SAMPLE.search(f)]
    if tracked:
        out.append(
            Check(
                "env",
                gate,
                "broken",
                f".env files are in git: {listed(tracked)}",
                "Replace every key in them first, then remove the files from git.",
            )
        )
    elif r.is_git and not re.match(r"[^/]*\.gitignore:", r.git("check-ignore", "-v", ".env").stdout):
        out.append(Check("env", gate, "missing", ".env is not ignored", "Add .env* to .gitignore, keep .env.example."))
    elif not env_hook:
        out.append(
            Check(
                "env",
                gate,
                "missing",
                ".env is ignored, but `git add -f` still gets it in",
                "Add a hook that refuses .env files.",
            )
        )
    else:
        out.append(Check("env", gate, "ok", ".env is ignored and refused at commit"))

    gate = "Push"
    push = r.hooks_at("pre-push", SECRETS)
    # The stock gitleaks hook scans staged changes. At push time nothing is staged.
    real = [h for h in push if "gitleaks" not in h["text"].lower() or (h["own_entry"] and reads_history(h["text"]))]
    skips = [h for h in real if "gitleaks" in h["text"].lower() and not h["always"]]
    if real and len(skips) == len(real):
        out.append(
            Check(
                "push-secrets",
                gate,
                "broken",
                "the history scan is skipped when a push changes no files overall, such as a secret added and then removed",
                "Add always_run: true to that hook.",
            )
        )
    elif real:
        out.append(
            Check(
                "push-secrets",
                gate,
                "ok",
                "history is scanned at push"
                if any(reads_history(h["text"]) for h in real)
                else "changed files are scanned at push",
            )
        )
    elif push:
        out.append(
            Check(
                "push-secrets",
                gate,
                "broken",
                "gitleaks runs at push but doesn't read the history"
                if any(h["own_entry"] for h in push)
                else "gitleaks runs at push but only looks at staged files, and nothing is staged then",
                'Give the push hook its own entry: gitleaks git --redact --log-opts="--all -m" .',
            )
        )
    else:
        out.append(
            Check(
                "push-secrets", gate, "missing", "no secret scan at push", "Add a full-history gitleaks hook at push."
            )
        )
    hit = r.hooks_at("pre-push", TESTS)
    out.append(
        Check(
            "push-tests",
            gate,
            "ok" if hit else "missing",
            "tests run at push" if hit else "tests don't run at push",
            "" if hit else "Run the fast tests as a pre-push hook.",
        )
    )
    return out


def installed_hooks(r: Repo) -> Check:
    if not r.is_git:
        return Check("hooks", "Commit", "unknown", "not a git repo")
    custom = run(["git", "config", "--path", "--get", "core.hooksPath"], cwd=r.path).stdout.strip()
    common = r.git("rev-parse", "--git-common-dir").stdout.strip()
    folder = (r.path / custom) if custom else (r.path / common / "hooks")
    want = sorted({s for h in r.hooks for s in h["stages"] if s in ("pre-commit", "pre-push")})
    # Git silently skips a hook that isn't executable.
    absent = [s for s in want if not ((folder / s).is_file() and os.access(folder / s, os.X_OK))]
    if absent:
        return Check(
            "hooks",
            "Commit",
            "broken",
            f"hooks are configured but not installed on this copy: {', '.join(absent)}",
            "Run `pre-commit install`, and put it in the setup steps so every new copy gets it.",
        )
    return Check("hooks", "Commit", "ok", f"installed here: {', '.join(want)}")


# ---------------------------------------------------------------- CI


def check_ci(r: Repo, public: bool | None) -> list[Check]:
    gate = "CI"
    if not r.workflows:
        return [Check("ci", gate, "missing", "no GitHub Actions workflows", "Add CI that runs on every pull request.")]
    pr = {n: w for n, w in r.workflows.items() if "pull_request" in triggers(w)}
    if not pr:
        return [
            Check(
                "ci", gate, "broken", "workflows exist, but none run on pull requests", "Trigger CI on pull_request."
            ),
            *ci_safety(r, public),
        ]
    pr_jobs = [(f"{n}:{j}", job) for n, w in pr.items() for j, job in jobs(w).items() if not never(job.get("if"))]
    # Checks can hide in a shared workflow or a Makefile, where we don't look.
    hidden = any(
        "uses" in j or any(re.search(r"\b(?:make|just|task) \w", step_text(s)) for s in steps(j)) for _, j in pr_jobs
    )
    out = [Check("ci", gate, "ok", f"{len(pr_jobs)} job(s) run on pull requests")]

    def find(pattern):
        return [
            (n, j, s) for n, j in pr_jobs for s in steps(j) if not never(s.get("if")) and pattern.search(step_text(s))
        ]

    def gate_check(cid, name, pattern, fix):
        hits = find(pattern)
        if not hits:
            found = "unknown" if hidden else "missing"
            where = "; it may be inside a shared workflow or Makefile" if hidden else ""
            out.append(Check(cid, gate, found, f"no {name} found on pull requests{where}", fix))
        elif all(excused(j, s, pattern) for _, j, s in hits):
            out.append(
                Check(
                    cid,
                    gate,
                    "broken",
                    f"{name} runs, but a failure is ignored",
                    "Remove continue-on-error or the `||` part.",
                )
            )
        elif all(excused(j, s, pattern) or piped(pr[n.rsplit(":", 1)[0]], j, s, pattern) for n, j, s in hits):
            out.append(
                Check(
                    cid,
                    gate,
                    "unknown",
                    f"{name} is piped into another command, which can hide a failure: {hits[0][0]}",
                    "Add `shell: bash` to that step, or drop the pipe.",
                )
            )
        elif all(depends(j) or depends(s) for _, j, s in hits):
            out.append(
                Check(
                    cid,
                    gate,
                    "unknown",
                    f"{name} only runs under a condition: {hits[0][0]}",
                    "Check it runs on every pull request.",
                )
            )
        else:
            out.append(Check(cid, gate, "ok", f"{name}: {hits[0][0]}"))

    gate_check("ci-lint", "lint", LINT, "Run the same hooks in CI: pre-commit run --all-files.")
    gate_check("ci-secrets", "secret scan", SECRETS, "Add a gitleaks job over the full history.")
    if out[-1].status == "ok":
        # The scan that reads history has to be in the job that checked the history out.
        deep, whole = False, False
        for _, job, step in find(SECRETS):
            text = step_text(step)
            history = "gitleaks" not in text.lower() or reads_history(text)
            full = any(
                "actions/checkout" in str(x.get("uses", "")) and str(step_with(x).get("fetch-depth")) == "0"
                for x in steps(job)
            )
            deep, whole = deep or history, whole or (history and full)
        if not deep:
            why, fix = "gitleaks runs in CI but doesn't read the history", "Use `gitleaks git`, not `gitleaks dir`."
            out[-1] = Check("ci-secrets", gate, "broken", why, fix)
        elif not whole:
            why, fix = "the secret scan only sees the latest commit", "Set fetch-depth: 0 on that job's checkout."
            out[-1] = Check("ci-secrets", gate, "broken", why, fix)
    gate_check("ci-tests", "tests", TESTS, "Run the tests on every pull request.")
    gate_check("ci-deps", "dependency audit", DEP_AUDIT, "Add pip-audit, npm audit or osv-scanner, and let it block.")

    builds = find(BUILD)
    if not builds:
        out.append(Check("ci-build", gate, "na", "no build step found"))
    else:
        checks = [(*n.rsplit(":", 1), s) for p in (TESTS, SECRETS, DEP_AUDIT) for n, _, s in find(p)]

        def waits(hit):
            """Every check runs earlier: in a job this one needs, or in a step above it."""
            name, job, step = hit
            wf, jname = name.rsplit(":", 1)
            todo, seen = list(map(str, as_list(job.get("needs")))), set()
            while todo:
                n = todo.pop()
                if n not in seen:
                    seen.add(n)
                    todo += map(str, as_list(jobs(pr[wf]).get(n, {}).get("needs")))
            above = []
            for s in steps(job):
                if s is step:
                    break
                above.append(id(s))
            # A job can't wait for another workflow, so only this one counts.
            return all(id(s) in above if j == jname else j in seen for w, j, s in checks if w == wf)

        apart = {w for w, _, _ in checks} - {n.rsplit(":", 1)[0] for n, _, _ in builds}
        if not all(map(waits, builds)):
            why, fix = "build doesn't wait for every check", "Add `needs:` with every check job."
            out.append(Check("ci-build", gate, "broken", why, fix))
        elif apart:
            why = f"build can't wait for checks in another workflow: {listed(sorted(apart))}"
            out.append(
                Check("ci-build", gate, "unknown", why, "Put them in one workflow, or don't publish from the build.")
            )
        else:
            out.append(Check("ci-build", gate, "ok", "build waits for the checks"))
    return out + ci_safety(r, public)


def ci_safety(r: Repo, public: bool | None) -> list[Check]:
    gate = "CI safety"
    loose, no_perms, wide, no_timeout, cancels, own_runner, target = [], [], [], [], [], [], []
    for name, wf in r.workflows.items():
        trig = triggers(wf)
        top = wf.get("permissions")
        push = trig.get("push", False)
        on_branches = push is None or (isinstance(push, dict) and ("branches" in push or "tags" not in push))
        for conc in [wf.get("concurrency"), *(j.get("concurrency") for j in jobs(wf).values())]:
            if not on_branches or not isinstance(conc, dict):
                continue
            shared = not re.search(r"github\.(?:sha|run_id)", str(conc.get("group")))
            if shared and conc.get("cancel-in-progress") is True:
                cancels.append(name)
        if top == "write-all":
            wide.append(name)
        for jname, job in jobs(wf).items():
            label = f"{name}:{jname}"
            if top is None and job.get("permissions") is None:
                no_perms.append(label)
            if job.get("permissions") == "write-all":
                wide.append(label)
            if "uses" not in job and "timeout-minutes" not in job:
                no_timeout.append(label)
            if "pull_request" in trig and "self-hosted" in str(job.get("runs-on")):
                own_runner.append(label)
            for use in [job.get("uses"), *(s.get("uses") for s in steps(job))]:
                if use and not str(use).startswith(("./", "docker://")) and not FULL_SHA.search(str(use)):
                    loose.append(str(use))
            if "pull_request_target" in trig and any("pull_request.head" in str(s.get("with")) for s in steps(job)):
                target.append(label)

    def verdict(cid, bad, good, problem, fix, status="broken"):
        return Check(
            cid,
            gate,
            status if bad else "ok",
            f"{problem}: {listed(sorted(set(bad)))}" if bad else good,
            fix if bad else "",
        )

    out = [
        verdict(
            "ci-pinned",
            loose,
            "actions pinned to a commit",
            "actions can change under you",
            "Pin each action to a full commit hash.",
        ),
        verdict(
            "ci-token",
            wide or no_perms,
            "token permissions are set",
            "full write access" if wide else "no permissions set, so the repo default applies",
            "Add `permissions: contents: read` at the top.",
            "broken" if wide else "missing",
        ),
        verdict(
            "ci-timeout",
            no_timeout,
            "every job has a timeout",
            "no timeout",
            "Add timeout-minutes to each job.",
            "missing",
        ),
        verdict(
            "ci-cancel",
            cancels,
            "main runs aren't cancelled",
            "merging twice in a row cancels the first main run",
            "Only cancel when the branch isn't main.",
        ),
    ]
    if target:
        out.append(
            verdict(
                "ci-target",
                target,
                "",
                "outside code runs with your secrets (pull_request_target)",
                "Use pull_request, or never check out the PR's code there.",
            )
        )
    if own_runner:
        status = {True: "broken", False: "ok", None: "unknown"}[public]
        detail = {
            True: "public repo runs pull requests on your own machine, so a stranger's code can run there",
            False: "own runners, private repo: keep pull request jobs off the machine that deploys",
            None: "pull requests run on your own machine; unsafe if this repo is public",
        }[public]
        out.append(
            Check(
                "ci-runner", gate, status, detail, "Use GitHub's runners for pull requests." if status != "ok" else ""
            )
        )
    return out


# ---------------------------------------------------------------- dependencies


def check_deps(r: Repo) -> list[Check]:
    gate = "Dependencies"
    names = set(r.tracked)
    js, py = "package.json" in names, bool(names & {"pyproject.toml", "requirements.txt", "setup.py"})
    if not (js or py):
        return [Check("deps", gate, "na", "no Python or JS dependencies found")]
    out = []
    loose = []
    if js and not names & {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb"}:
        loose.append("package.json has no lockfile")
    if py and not names & {"uv.lock", "poetry.lock", "pdm.lock", "Pipfile.lock", "requirements.lock"}:
        reqs = [ln.strip() for ln in (r.read("requirements.txt") or "").splitlines()]
        reqs = [ln for ln in reqs if ln and not ln.startswith(("#", "-"))]
        if not reqs or any("==" not in ln and "@" not in ln for ln in reqs):
            loose.append("Python packages have no lockfile or exact versions")
    out.append(
        Check(
            "deps-lock",
            gate,
            "missing" if loose else "ok",
            "; ".join(loose) or "exact versions are locked",
            "Commit a lockfile. Scanners need one too." if loose else "",
        )
    )

    bot = next((n for n in (".github/dependabot.yml", ".github/dependabot.yaml") if n in names), None)
    renovate = any(n in names for n in ("renovate.json", ".github/renovate.json", ".renovaterc", ".renovaterc.json"))
    if bot:
        updates = [u for u in as_list(r.load_yaml(bot).get("updates")) if isinstance(u, dict)]
        waits = bool(updates) and all(u.get("cooldown") for u in updates)
        out.append(
            Check(
                "deps-updates",
                gate,
                "ok" if updates else "broken",
                "automatic updates with your own waiting period"
                if waits
                else "automatic updates, with GitHub's default 3-day wait"
                if updates
                else "Dependabot has a config file but nothing to update in it",
                "" if updates else "List your package manager under `updates`.",
            )
        )
    else:
        out.append(
            Check(
                "deps-updates",
                gate,
                "unknown" if renovate else "missing",
                "Renovate is set up; check it has a waiting period" if renovate else "no automatic dependency updates",
                "" if renovate else "Add .github/dependabot.yml with a cooldown.",
            )
        )

    age = {
        ".npmrc": r"^\s*min-release-age\s*=\s*[1-9]",
        "pnpm-workspace.yaml": r"^\s*minimumReleaseAge\s*:\s*[1-9]",
        "pyproject.toml": r"^\s*exclude-newer\s*=",
        "uv.toml": r"^\s*exclude-newer\s*=",
    }
    has = [n for n, rx in age.items() if re.search(rx, r.read(n) or "", re.MULTILINE)]
    out.append(
        Check(
            "deps-age",
            gate,
            "ok" if has else "missing",
            f"installs wait for new releases to age: {has[0]}"
            if has
            else "an agent can install a package published a minute ago",
            "" if has else "Set a minimum release age in npm, pnpm or uv.",
        )
    )
    return out


# ---------------------------------------------------------------- secrets


def check_secrets(r: Repo, scan: bool) -> list[Check]:
    gate = "Secrets"
    out = []
    quiet = [
        n
        for n in (".gitleaksignore", ".gitleaks.toml")
        if r.read(n) and (n != ".gitleaks.toml" or "allowlist" in (r.read(n) or ""))
    ]
    if r.is_git:
        # Built in two parts so this file doesn't match itself.
        for label, pattern in (("gitleaks:allow", "gitleaks:" + "allow"), ("nosec", "#[[:space:]]*no" + "sec")):
            hits = [ln for ln in r.git("grep", "-lE", "-e", pattern).stdout.splitlines() if ln]
            if hits:
                quiet.append(f"`{label}` in {len(hits)} file(s)")
    out.append(
        Check(
            "silenced",
            gate,
            "unknown" if quiet else "ok",
            f"scanners are told to look away: {listed(quiet)}" if quiet else "nothing silences the scanners",
            "Check each one still has a good reason." if quiet else "",
        )
    )
    if not scan:
        return out
    if not r.is_git:
        return [*out, Check("history", gate, "unknown", "not a git repo, history not scanned")]
    if not shutil.which("gitleaks"):
        return [
            *out,
            Check(
                "history",
                gate,
                "unknown",
                "gitleaks isn't installed here, so history wasn't scanned",
                "Install gitleaks and run this again.",
            ),
        ]
    return [*out, scan_history(r)]


def scan_history(r: Repo) -> Check:
    gate, fix = (
        "Secrets",
        "Replace the key at its provider first. Then clean it up. Deleting it from git is not enough.",
    )
    if r.git("rev-parse", "--is-shallow-repository").stdout.strip() != "false":
        return Check(
            "history",
            gate,
            "unknown",
            "this copy doesn't have the full history",
            "Run `git fetch --unshallow`, then audit again.",
        )
    with tempfile.TemporaryDirectory(prefix="ai-ready-") as tmp:
        t = Path(tmp)
        copy = t / "copy"
        made = run(
            [
                "git",
                *SAFE_GIT,
                "clone",
                "--quiet",
                "--no-local",
                "--no-checkout",
                "--template=",
                str(r.path),
                str(copy),
            ],
            timeout=600,
        )
        # A clone only brings local branches. Bring everything else this copy knows about too.
        rest = run(["git", *SAFE_GIT, "fetch", "--quiet", "origin", "+refs/*:refs/all/*"], cwd=copy, timeout=600)
        if made.returncode or rest.returncode:
            return Check("history", gate, "unknown", "couldn't make a clean copy to scan")
        (t / "rules.toml").write_text("[extend]\nuseDefault = true\n")
        (t / "no-ignores").mkdir()
        report = t / "report.json"
        done = run(
            [
                "gitleaks",
                "git",
                "--redact",
                "--no-banner",
                "--ignore-gitleaks-allow",
                "--log-opts=--all -m",
                "-c",
                str(t / "rules.toml"),
                "-i",
                str(t / "no-ignores"),
                "-f",
                "json",
                "-r",
                str(report),
                "--exit-code",
                "9",
                str(copy),
            ],
            timeout=900,
        )
        if done.returncode not in (0, 9) or not report.exists():
            return Check("history", gate, "unknown", "gitleaks didn't finish")
        found = json.loads(report.read_text() or "[]") or []
    if not found:
        return Check("history", gate, "ok", "no secrets found in the history of any branch here")
    places = sorted(
        {f"{f.get('File')}:{f.get('StartLine')} ({f.get('RuleID')}, {str(f.get('Commit'))[:8]})" for f in found}
    )
    return Check("history", gate, "broken", f"{len(places)} possible secret(s) in history: {listed(places)}", fix)


# ---------------------------------------------------------------- GitHub


def gh(path: str) -> tuple[bool, Any]:
    """(worked, parsed JSON or error text). Read calls only."""
    p = run(["gh", "api", "-X", "GET", path], timeout=30)
    if p.returncode:
        return False, p.stdout + p.stderr
    try:
        return True, json.loads(p.stdout) if p.stdout.strip() else None
    except ValueError:
        return False, "bad reply"


def github_name(r: Repo) -> str | None:
    url = r.git("config", "--get", "remote.origin.url").stdout.strip()
    m = re.search(r"github[^/:]*[:/]+([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", url)
    return f"{m[1]}/{m[2]}" if m else None


def check_github(r: Repo, name: str, info: dict) -> list[Check]:
    gate = "GitHub"
    branch = info.get("default_branch", "main")
    out = []
    worked, rules = gh(f"repos/{name}/rules/branches/{branch}")
    old_ok, old = gh(f"repos/{name}/branches/{branch}/protection")
    if not worked and "Upgrade to GitHub" in str(rules):
        out.append(
            Check(
                "main-protected",
                gate,
                "missing",
                "this plan can't protect main on a private repo, so hooks and CI are your only defense and nothing forces them",
                "Merge only on green by habit, upgrade the plan, or make the repo public.",
            )
        )
    elif not worked:
        out.append(Check("main-protected", gate, "unknown", "GitHub wouldn't show the rules for main"))
    else:
        kinds = {x.get("type"): x.get("parameters") or {} for x in rules or []}
        old = old if old_ok and isinstance(old, dict) else {}
        pr = "pull_request" in kinds or bool(old.get("required_pull_request_reviews"))
        need = [c.get("context") for c in kinds.get("required_status_checks", {}).get("required_status_checks", [])]
        need += (old.get("required_status_checks") or {}).get("contexts", [])
        gaps = [
            t
            for t, bad in (
                ("a pull request isn't required", not pr),
                ("no checks are required, so a red pull request can merge", not need),
            )
            if bad
        ]
        if not kinds and not old:
            out.append(
                Check(
                    "main-protected",
                    gate,
                    "missing",
                    "anyone with access can push straight to main",
                    "Require a pull request and every CI job.",
                )
            )
        elif gaps:
            out.append(
                Check("main-protected", gate, "broken", "; ".join(gaps), "Require a pull request and every CI job.")
            )
        else:
            out.append(
                Check(
                    "main-protected",
                    gate,
                    "ok",
                    f"pull request and {len(set(need))} check(s) required. Confirm it lists every CI job and who can bypass it",
                )
            )

    worked, reply = gh(f"repos/{name}/vulnerability-alerts")
    off = not worked and "disabled" in str(reply)
    out.append(
        Check(
            "alerts",
            gate,
            "ok" if worked else "missing" if off else "unknown",
            "vulnerability alerts are on"
            if worked
            else "vulnerability alerts are off"
            if off
            else "couldn't read the alert setting",
            "Turn on Dependabot alerts and security updates." if off else "",
        )
    )

    worked, runs = gh(f"repos/{name}/actions/runs?branch={branch}&event=push&per_page=30")
    runs = (
        [x for x in (runs or {}).get("workflow_runs", []) if x.get("path", "").startswith(".github/")] if worked else []
    )
    if runs:
        # Several workflows run on one push. The newest push is green only if all of them are.
        latest: dict = {}
        for x in runs:
            if x.get("head_sha") == runs[0].get("head_sha"):
                latest.setdefault(x.get("path"), x.get("conclusion"))
        bad = {k: v for k, v in latest.items() if v not in ("success", "skipped", "neutral")}
        unsure = all(v in (None, "cancelled") for v in bad.values())
        word = "broken" if not unsure else "unknown" if bad or "success" not in latest.values() else "ok"
        last = ", ".join(f"{Path(str(k)).name} {v or 'still running'}" for k, v in (bad or latest).items())
        out.append(
            Check(
                "main-green",
                gate,
                word,
                f"latest push to {branch}: {last}",
                "" if word == "ok" else "Find out why before letting agents build on it.",
            )
        )

    bot = r.load_yaml(".github/dependabot.yml") if ".github/dependabot.yml" in r.tracked else {}
    worked, prs = gh(f"repos/{name}/pulls?state=open&per_page=100")
    if bot and worked:
        open_by: dict[str, int] = {}
        odd = False
        for p in prs or []:
            if (p.get("user") or {}).get("login") == "dependabot[bot]":
                m = re.match(
                    r"dependabot[/_-](npm_and_yarn|github_actions|[a-z]+)[/_-]", str((p.get("head") or {}).get("ref"))
                )
                if m:
                    open_by[m[1]] = open_by.get(m[1], 0) + 1
                odd = odd or not m
        alias = {"npm": "npm_and_yarn", "github-actions": "github_actions"}
        stuck = []
        for u in as_list(bot.get("updates")):
            if isinstance(u, dict):
                eco = str(u.get("package-ecosystem"))
                n, limit = open_by.get(alias.get(eco, eco), 0), u.get("open-pull-requests-limit", 5)
                if isinstance(limit, int) and 0 < limit <= n:
                    stuck.append(f"{eco} ({n} open, limit {limit})")
        out.append(
            Check(
                "deps-stuck",
                gate,
                "unknown" if stuck or odd else "ok",
                f"Dependabot may have stopped, it is at its limit for version updates: {listed(stuck)}"
                if stuck
                else "couldn't match Dependabot's open pull requests to its limits"
                if odd
                else "Dependabot isn't blocked by old pull requests",
                "Security updates have their own limit, so count the others. Merge or close the old ones."
                if stuck
                else "",
            )
        )
    return out


# ---------------------------------------------------------------- main


def audit(path: Path, github: bool = True, scan: bool = True) -> list[Check]:
    r = Repo(path)
    checks: list[Check] = []
    name, info, public = None, None, None
    if github and shutil.which("gh"):
        name = github_name(r)
        worked, info = gh(f"repos/{name}") if name else (False, None)
        info = info if worked and isinstance(info, dict) else None
        public = None if info is None else not info.get("private")
    checks += check_instructions(r) + check_hooks(r) + check_ci(r, public) + check_deps(r) + check_secrets(r, scan)
    if info and name:
        checks += check_github(r, name, info)
    else:
        checks.append(
            Check(
                "github",
                "GitHub",
                "unknown",
                "GitHub settings not checked",
                "Needs a GitHub remote and a logged-in `gh`.",
            )
        )
    checks += [
        Check("yaml", "Files", "broken", f"{n} isn't valid YAML, so none of it runs", "Fix the file.")
        for n in dict.fromkeys(r.bad_yaml)
    ]
    return checks


LABEL = {"ok": "working", "broken": "NOT WORKING", "missing": "missing", "unknown": "check this", "na": "n/a"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", type=Path, nargs="?", default=Path("."))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-github", action="store_true", help="don't read settings from GitHub")
    ap.add_argument("--no-scan", action="store_true", help="don't scan history for secrets")
    a = ap.parse_args()
    if not a.path.is_dir():
        print(f"not a folder: {clean(str(a.path))}", file=sys.stderr)
        return 2
    checks = audit(a.path, github=not a.no_github, scan=not a.no_scan)
    if a.json:
        print(json.dumps([asdict(c) for c in checks], indent=2))
        return 0
    gate = None
    for c in checks:
        if c.gate != gate:
            gate = c.gate
            print(f"\n{gate}")
        print(f"  {LABEL[c.status]:<12} {clean(c.detail)}")
        if c.fix:
            print(f"  {'':<12} -> {clean(c.fix)}")
    count = {s: sum(c.status == s for c in checks) for s in LABEL}
    print(
        f"\n{count['ok']} working, {count['broken']} there but not working, {count['missing']} missing, {count['unknown']} to check yourself"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
