import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SKILL = ROOT / "plugins/ai-ready/skills/ai-ready"
SCRIPTS, CONFIGS = SKILL / "scripts", SKILL / "configs"
sys.path.insert(0, str(SCRIPTS))
import audit as A

GITLEAKS = "repos:\n- repo: https://github.com/gitleaks/gitleaks\n  rev: v8.30.1\n  hooks:\n  - id: gitleaks\n"


@pytest.fixture
def repo(tmp_path):
    """make(files) -> a committed git repo with those files."""

    def make(files: dict[str, str], name="r"):
        d = tmp_path / name
        d.mkdir()
        for f, text in files.items():
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            (d / f).write_text(text)
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null"]
        subprocess.run([*git, "init", "-q", "-b", "main"], cwd=d, check=True)
        subprocess.run([*git, "add", "-Af"], cwd=d, check=True)
        subprocess.run([*git, "commit", "-qm", "x", "--allow-empty"], cwd=d, check=True)
        return d

    return make


def result(path, scan=False):
    return {c.id: c for c in A.audit(path, github=False, scan=scan)}


def workflow(body):
    return {".github/workflows/ci.yml": body}


def test_empty_repo_is_missing_not_crashing(repo):
    r = result(repo({}))
    assert r["hooks"].status == r["ci"].status == r["instructions"].status == "missing"
    assert r["github"].status == "unknown"


def test_folder_without_git(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    r = result(tmp_path, scan=True)
    assert r["history"].status == "unknown"


# ---- things that looked fine


def test_stock_gitleaks_at_push_scans_nothing(repo):
    r = result(repo({".pre-commit-config.yaml": "default_install_hook_types: [pre-commit, pre-push]\n" + GITLEAKS}))
    assert r["commit-secrets"].status == "ok"
    assert r["push-secrets"].status == "broken"


def test_gitleaks_with_history_entry_at_push_is_ok(repo):
    cfg = (
        GITLEAKS
        + "  - id: gitleaks\n    alias: push\n    entry: gitleaks git --redact .\n    always_run: true\n    stages: [pre-push]\n"
    )
    assert result(repo({".pre-commit-config.yaml": cfg}))["push-secrets"].status == "ok"


def test_hooks_configured_but_not_installed(repo):
    d = repo({".pre-commit-config.yaml": GITLEAKS})
    assert result(d)["hooks"].status == "broken"
    hook = d / ".git/hooks/pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\n")
    hook.chmod(0o755)
    assert result(d)["hooks"].status == "ok"


def test_back_to_back_merges_cancel_main(repo):
    wf = "on: [push, pull_request]\nconcurrency: {group: x, cancel-in-progress: %s}\njobs: {}\n"
    assert result(repo(workflow(wf % "true")))["ci-cancel"].status == "broken"
    ok = "\"${{ github.ref != 'refs/heads/main' }}\""
    assert result(repo(workflow(wf % ok), "b"))["ci-cancel"].status == "ok"


def test_secret_scan_of_one_commit_only(repo):
    wf = "on: pull_request\njobs:\n  s:\n    steps:\n    - uses: actions/checkout@v7%s\n    - run: gitleaks git .\n"
    assert result(repo(workflow(wf % "")))["ci-secrets"].status == "broken"
    assert result(repo(workflow(wf % "\n      with: {fetch-depth: 0}"), "b"))["ci-secrets"].status == "ok"


def test_skipping_gitleaks_is_not_a_secret_scan(repo):
    wf = "on: pull_request\njobs:\n  s:\n    steps:\n    - run: SKIP=gitleaks pre-commit run --all-files\n"
    r = result(repo(workflow(wf)))
    assert r["ci-secrets"].status == "missing"
    assert r["ci-lint"].status == "ok"


@pytest.mark.parametrize("ignored", ["run: pip-audit || true", "run: pip-audit\n      continue-on-error: true"])
def test_audit_that_cannot_fail(repo, ignored):
    wf = f"on: pull_request\njobs:\n  s:\n    steps:\n    - {ignored}\n"
    assert result(repo(workflow(wf)))["ci-deps"].status == "broken"


def test_ci_that_never_runs_on_pull_requests(repo):
    assert result(repo(workflow("on: push\njobs: {}\n")))["ci"].status == "broken"


def test_build_that_does_not_wait(repo):
    wf = "on: pull_request\njobs:\n  t:\n    steps: [{run: pytest}]\n  b:\n    %ssteps: [{run: npm run build}]\n"
    assert result(repo(workflow(wf % "")))["ci-build"].status == "broken"
    assert result(repo(workflow(wf % "needs: [t]\n    "), "b"))["ci-build"].status == "ok"


@pytest.mark.parametrize("public,status", [(True, "broken"), (False, "ok"), (None, "unknown")])
def test_own_runner_depends_on_visibility(repo, public, status):
    d = repo(workflow("on: pull_request\njobs:\n  t:\n    runs-on: [self-hosted, Linux]\n    steps: []\n"))
    checks = {c.id: c for c in A.check_ci(A.Repo(d), public)}
    assert checks["ci-runner"].status == status


def test_pull_request_target_with_outside_code(repo):
    wf = (
        "on: pull_request_target\njobs:\n  t:\n    steps:\n    - uses: actions/checkout@v7\n"
        "      with: {ref: '${{ github.event.pull_request.head.sha }}'}\n"
    )
    assert result(repo(workflow(wf)))["ci-target"].status == "broken"


def test_env_files(repo):
    assert result(repo({".env": "A=1\n"}))["env"].status == "broken"
    assert result(repo({".env.example": "A=\n"}, "b"))["env"].status == "missing"
    assert "git add -f" in result(repo({".gitignore": ".env\n"}, "c"))["env"].detail


def test_dependabot_uses_githubs_default_wait(repo):
    files = {"package.json": "{}", ".github/dependabot.yml": "updates:\n- package-ecosystem: npm\n"}
    r = result(repo(files))
    assert "3-day" in r["deps-updates"].detail
    assert r["deps-lock"].status == "missing"


def test_stuck_dependabot(repo, monkeypatch):
    d = repo({".github/dependabot.yml": "updates:\n- package-ecosystem: npm\n  open-pull-requests-limit: 2\n"})
    pr = {"user": {"login": "dependabot[bot]"}, "head": {"ref": "dependabot/npm_and_yarn/x-1"}}

    def fake(path):
        return (True, [pr, pr]) if "/pulls" in path else (False, "Vulnerability alerts are disabled. (HTTP 404)")

    monkeypatch.setattr(A, "gh", fake)
    r = {c.id: c for c in A.check_github(A.Repo(d), "o/r", {"default_branch": "main"})}
    assert r["deps-stuck"].status == "unknown"
    assert r["alerts"].status == "missing"


def test_free_plan_is_explained_not_refused(repo, monkeypatch):
    monkeypatch.setattr(A, "gh", lambda p: (False, "Upgrade to GitHub Pro or make this repository public"))
    r = {c.id: c for c in A.check_github(A.Repo(repo({})), "o/r", {})}
    assert r["main-protected"].status == "missing"
    assert "only defense" in r["main-protected"].detail


def test_protected_main_without_required_checks(repo, monkeypatch):
    monkeypatch.setattr(A, "gh", lambda p: (True, [{"type": "pull_request"}]) if "/rules/" in p else (False, ""))
    r = {c.id: c for c in A.check_github(A.Repo(repo({})), "o/r", {})}
    assert r["main-protected"].status == "broken"


# ---- hostile or broken input


def test_bad_yaml_is_reported(repo):
    r = result(repo({".pre-commit-config.yaml": "a: [", ".github/workflows/x.yml": "- just\n- a list\n"}))
    assert r["yaml"].status == "broken"


def test_link_out_of_the_repo_is_never_read(repo, tmp_path):
    (tmp_path / "private.md").write_text("run pytest OUTSIDE\n")
    d = repo({})
    (d / "AGENTS.md").symlink_to(tmp_path / "private.md")
    assert A.Repo(d).read("AGENTS.md") is None
    assert result(d)["instructions"].status == "missing"


def test_control_characters_are_shown():
    assert A.clean("a\x1b[2Jb\u202e") == "a\\x1b[2Jb\\x202e"


def test_repo_git_settings_cannot_run_commands(repo, tmp_path):
    d = repo({"a.txt": "x\n"})
    flag = tmp_path / "ran"
    evil = tmp_path / "evil.sh"
    evil.write_text(f"#!/bin/sh\ntouch {flag}\n")
    evil.chmod(0o755)
    for key in ("core.fsmonitor", "diff.external", "core.pager", "core.sshCommand", "diff.x.textconv"):
        subprocess.run(["git", "config", key, str(evil)], cwd=d, check=True)
    (d / ".git/info/attributes").parent.mkdir(exist_ok=True)
    (d / ".git/info/attributes").write_text("* diff=x\n")
    result(d, scan=True)
    assert not flag.exists()


@pytest.mark.skipif(not shutil.which("gitleaks"), reason="needs gitleaks")
def test_history_scan_ignores_the_repos_own_silencing(repo):
    fake = "AKIA" + "Z7QX3NFT5LRW2KJD"  # made up
    files = {
        "app.py": f'key = "{fake}"  # gitleaks' + ":allow\n",
        ".gitleaks.toml": "[allowlist]\npaths = ['.*']\n",
    }
    d = repo(files)
    r = result(d, scan=True)
    assert r["history"].status == "broken"
    assert "app.py:1" in r["history"].detail
    assert r["silenced"].status == "unknown"
    assert fake not in json.dumps([vars(c) for c in r.values()])


# ---- the configs we hand out must pass our own audit


@pytest.mark.parametrize("kind", ["python", "typescript"])
def test_our_configs_pass(repo, kind):
    src = CONFIGS / kind
    files = {str(p.relative_to(src)): p.read_text() for p in src.rglob("*") if p.is_file()}
    files["AGENTS.md"] = (CONFIGS / "AGENTS.md").read_text().replace("<test command>", "pytest")
    if kind == "python":
        files |= {"uv.lock": "version = 1\n"}
    else:
        files |= {"package.json": "{}", "package-lock.json": "{}"}
    d = repo(files)
    for h in ("pre-commit", "pre-push"):
        (d / ".git/hooks").mkdir(exist_ok=True)
        (d / ".git/hooks" / h).write_text("#!/bin/sh\n")
        (d / ".git/hooks" / h).chmod(0o755)
    bad = {i: c.detail for i, c in result(d).items() if c.status in ("broken", "missing")}
    assert bad == {}
