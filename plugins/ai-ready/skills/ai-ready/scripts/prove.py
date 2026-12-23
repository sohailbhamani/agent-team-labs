# /// script
# requires-python = ">=3.11"
# ///
"""Prove the commit and push gates really stop things.

Works in a throwaway copy whose only remote is a local folder. Your own folder
isn't touched. It does run this repo's hooks and tests, with your access and
your network, so only use it on code you trust.

    uv run prove.py PATH [--json]
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import string
import subprocess
import sys
import tempfile
from pathlib import Path

STOPPED, PASSED, UNSURE = "stopped", "NOT STOPPED", "can't tell"


def fake_key() -> str:
    """Looks like a cloud key to a scanner. Random, and never valid for anything."""
    return "AK" + "IA" + "".join(random.sample(string.ascii_uppercase + "234567", 16))


class CantTell(Exception):
    pass


def links_out(folder: Path, root: Path) -> bool:
    """True if anything in folder links outside root, such as a package added with `npm link`."""
    for p in folder.rglob("*"):
        if p.is_symlink():
            target = os.readlink(p)
            if os.path.isabs(target) or not (p.parent / target).resolve().is_relative_to(root):
                return True
    return False


class Copy:
    def __init__(self, source: Path, tmp: Path):
        self.dir, self.remote = tmp / "copy", tmp / "remote.git"
        drop = ("GIT_", "GH_", "GITHUB_", "VIRTUAL_ENV")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
        # Ignore the person's own git settings: they could send a push somewhere real.
        self.env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_NO_LAZY_FETCH": "1"}
        self.env |= {"GIT_TERMINAL_PROMPT": "0"}
        self.must(["git", "init", "-q", "--bare", str(self.remote)], tmp)
        clone = ["git", "-c", "core.hooksPath=/dev/null", "clone", "-q", "--no-local", "--template="]
        self.must([*clone, str(source), str(self.dir)], tmp)
        self.must(["git", "remote", "set-url", "origin", str(self.remote)], self.dir)
        for k, v in {"user.name": "prove", "user.email": "prove@example.com", "commit.gpgsign": "false"}.items():
            self.must(["git", "config", k, v], self.dir)
        # A copy, never a link: tools write into this folder.
        self.linked_out = links_out(source / "node_modules", source)
        if (source / "node_modules").is_dir() and not self.linked_out and not (self.dir / "node_modules").exists():
            shutil.copytree(source / "node_modules", self.dir / "node_modules", symlinks=True)
            (self.dir / ".git/info").mkdir(exist_ok=True)
            with (self.dir / ".git/info/exclude").open("a") as f:
                f.write("/node_modules\n")
        self.start = self.git("rev-parse", "HEAD").stdout.strip()

    def run(self, cmd, cwd):
        opts = {"capture_output": True, "text": True, "errors": "replace", "timeout": 900}
        try:
            return subprocess.run(cmd, cwd=cwd, env=self.env, check=False, **opts)
        except (OSError, subprocess.TimeoutExpired) as e:
            return subprocess.CompletedProcess(cmd, 127, "", type(e).__name__)

    def must(self, cmd, cwd):
        if self.run(cmd, cwd).returncode:
            raise RuntimeError(f"`git {cmd[1]}` failed")

    def git(self, *args):
        return self.run(["git", *args], self.dir)

    def fresh(self, branch: str):
        """Back to the start. Earlier fakes must be gone, or a history scan would trip on them."""
        self.git("reset", "-q", "--hard")
        self.git("checkout", "-q", "--detach", self.start)
        for ref in self.git("for-each-ref", "--format=%(refname)").stdout.split():
            if "/prove-" in ref or ref == "refs/heads/main":
                self.git("update-ref", "-d", ref)
        self.git("checkout", "-q", "-B", branch)

    def add(self, name: str, text: str):
        p = self.dir / name
        if p.is_symlink() or p.exists() or not p.parent.resolve().is_relative_to(self.dir.resolve()):
            raise CantTell(f"{name} already exists here")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        self.git("add", "-f", name)
        if self.git("diff", "--cached", "--quiet").returncode != 1:
            raise CantTell("couldn't stage the change")

    def through(self, *args) -> bool:
        code = self.git(*args).returncode
        if code == 127:  # timed out or never started, which is not the same as being stopped
            raise CantTell(f"git {args[0]} didn't finish")
        return code == 0

    def commit(self, *flags) -> bool:
        return self.through("commit", "-q", "-m", "prove", *flags)

    def push(self) -> bool:
        return self.through("push", "-q", "origin", "HEAD")


def failing_test(c: Copy) -> tuple[str, str]:
    names = c.git("ls-files").stdout.splitlines()
    if any(n in names for n in ("pyproject.toml", "requirements.txt", "setup.py", "pytest.ini")):
        folder = "tests" if any(n.startswith("tests/") for n in names) else "."
        return f"{folder}/test_prove_gate.py", "def test_this_must_fail():\n    raise AssertionError\n"
    tests = [n for n in names if (".test." in n or ".spec." in n) and not (c.dir / n).is_symlink()]
    if "package.json" in names and tests:
        near = Path(tests[0])
        head = 'import { test } from "vitest";\n' if "vitest" in (c.dir / near).read_text(errors="replace") else ""
        kind = ".spec" if ".spec." in near.name else ".test"
        body = 'test("this must fail", () => {\n  throw new Error("prove");\n});\n'
        return str(near.parent / f"prove-gate{kind}{near.suffix}"), head + body
    raise CantTell("couldn't work out where this repo keeps its tests")


def install_hooks(c: Copy) -> str | None:
    """None if hooks are in place, or the reason they aren't."""
    if (c.dir / ".pre-commit-config.yaml").exists():
        tool = ["pre-commit"] if shutil.which("pre-commit") else ["uvx", "pre-commit@4.7.0"]
        for stage in ("pre-commit", "pre-push"):
            if c.run([*tool, "install", "-t", stage], c.dir).returncode:
                return "pre-commit wouldn't install"
        return None
    if (c.dir / ".husky").is_dir():
        c.git("config", "core.hooksPath", ".husky")
        return None
    return "no hooks"


def prove(source: Path) -> list[dict]:
    out: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="ai-ready-") as tmp:
        c = Copy(source.resolve(), Path(tmp))
        problem = install_hooks(c)
        if problem == "no hooks":
            return [{"what": "hooks", "result": PASSED, "why": "this repo has no hooks to test"}]
        if problem:
            return [{"what": "hooks", "result": UNSURE, "why": problem}]

        # Without its tools a check fails on its own, which would look like a gate working.
        if c.linked_out:
            why = "node_modules links to a folder outside this repo, so it can't be copied safely"
            return [{"what": "hooks", "result": UNSURE, "why": why}]
        if (c.dir / "package.json").exists() and not (c.dir / "node_modules").exists():
            return [{"what": "hooks", "result": UNSURE, "why": "install the repo's packages first"}]

        # A harmless change must get through, or "stopped" would mean nothing.
        harmless = ("prove-harmless.txt", "harmless\n")
        c.fresh("prove-harmless")
        c.add(*harmless)
        commit_ok = push_ok = False
        try:
            commit_ok = c.commit()
            push_ok = (commit_ok or c.commit("--no-verify")) and c.push()
        except CantTell:
            pass

        def check(what, stage, make, branch=None):
            ok = commit_ok if stage == "commit" else push_ok
            result, why = UNSURE, f"even a harmless {stage} is refused, so run the hooks by hand to see why"
            if ok:
                try:
                    # A new name each time, or git itself refuses the push and it looks like a gate.
                    c.fresh(branch or f"prove-{len(out)}")
                    c.add(*make())
                    if stage == "commit":
                        through = c.commit()
                    elif c.commit("--no-verify"):
                        through = c.push()
                    else:
                        raise CantTell("couldn't commit the change")
                    result, why = PASSED if through else STOPPED, ""
                except CantTell as e:
                    why = str(e)
            out.append({"what": what, "result": result, "why": why})

        def leak():
            return "prove_leak.txt", f'aws_key = "{fake_key()}"\n'

        check("a secret, at commit", "commit", leak)
        check("a secret, at push (commit check skipped)", "push", leak)
        check("a .env file, at commit", "commit", lambda: (".env", "NAME=value\n"))
        check("a failing test, at push", "push", lambda: failing_test(c))
        check("a commit straight to main", "commit", lambda: harmless, branch="main")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", type=Path, nargs="?", default=Path("."))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    look = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "status", "--porcelain"]
    changed = subprocess.run(look, cwd=a.path, capture_output=True, text=True, check=False).stdout
    if changed.strip():
        print("This tests what is committed. Your uncommitted changes are not included.", file=sys.stderr)
    try:
        results = prove(a.path)
    except RuntimeError as e:
        print(f"couldn't make a throwaway copy: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            print(f"  {r['result']:<12} {r['what']}" + (f" ({r['why']})" if r["why"] else ""))
        print("\nThis tests commit and push only. Prove CI with a real pull request that has a failing test.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
