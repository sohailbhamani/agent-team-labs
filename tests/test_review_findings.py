"""One test per problem the reviewers reproduced."""

import os
import shutil
import subprocess

import pytest
from test_audit import GITLEAKS, A, repo, result, workflow  # noqa: F401
from test_prove import GOOD_COMMIT, GOOD_PUSH, P, make, results

needs_gitleaks = pytest.mark.skipif(not shutil.which("gitleaks"), reason="needs gitleaks")
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null"]


def git(d, *args):
    return subprocess.run([*GIT, *args], cwd=d, check=True, capture_output=True, text=True).stdout


def ci(repo, body, name="r"):  # noqa: F811
    return result(repo(workflow("on: pull_request\njobs:\n  j:\n" + body), name))


# ---- safety


def test_hostile_git_folder_cannot_fetch_or_run(repo, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
    d = repo({"a.txt": "hello\n"})
    flag, evil = tmp_path / "ran", tmp_path / "evil.sh"
    evil.write_text(f"#!/bin/sh\ntouch {flag}\n")
    evil.chmod(0o755)
    blob = git(d, "rev-parse", "HEAD:a.txt").strip()
    for k, v in {
        "core.sshCommand": str(evil),
        "remote.origin.url": "ssh://x/y",
        "remote.origin.promisor": "true",
        "extensions.partialClone": "origin",
        "core.repositoryFormatVersion": "1",
    }.items():
        git(d, "config", k, v)
    git(d, "update-index", "--assume-unchanged", "a.txt")
    (d / ".git/objects" / blob[:2] / blob[2:]).unlink()
    result(d, scan=True)
    assert not flag.exists()


def test_prove_never_writes_through_a_link(tmp_path):
    outside = tmp_path / "real-settings"
    outside.write_text("REAL\n")
    d = make(tmp_path, GOOD_COMMIT, GOOD_PUSH)
    (d / ".env").symlink_to(outside)
    git(d, "add", "-f", ".env")
    git(d, "commit", "-qm", "link")
    r = P.prove(d)
    assert outside.read_text() == "REAL\n"
    assert r[2]["result"] == P.UNSURE


def test_prove_ignores_a_global_push_address(tmp_path, monkeypatch):
    real = tmp_path / "real.git"
    subprocess.run(["git", "init", "-q", "--bare", str(real)], check=True)
    cfg = tmp_path / "gitconfig"
    cfg.write_text(f'[remote "origin"]\n\tpushurl = {real}\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    P.prove(make(tmp_path, "#!/bin/sh\nexit 0\n", "#!/bin/sh\nexit 0\n"))
    assert git(real, "for-each-ref") == ""


def test_prove_does_not_share_node_modules(tmp_path):
    hook = "#!/bin/sh\necho x > node_modules/written\nexit 0\n"
    d = make(tmp_path, hook, hook)
    (d / "node_modules").mkdir()
    P.prove(d)
    assert not (d / "node_modules/written").exists()


def test_earlier_fake_does_not_block_the_test_check(tmp_path):
    """A push hook that only scans every branch for keys must not look like a test gate."""
    scan_all = "#!/bin/sh\ngit log --all -p | grep -q '^+aws_key' && exit 1\nexit 0\n"
    r = results(make(tmp_path, GOOD_COMMIT, scan_all))
    assert r[1] == P.STOPPED
    assert r[3] == P.PASSED


# ---- history


@needs_gitleaks
def test_shallow_copy_is_not_called_clean(repo, tmp_path):  # noqa: F811
    d = repo({"a": "1"})
    git(d, "commit", "-qm", "two", "--allow-empty")
    git(tmp_path, "clone", "-q", "--depth", "1", f"file://{d}", "shallow")
    assert result(tmp_path / "shallow", scan=True)["history"].status == "unknown"


@needs_gitleaks
def test_other_remote_branches_are_scanned(repo, tmp_path):  # noqa: F811
    d = repo({"a": "1"})
    git(d, "checkout", "-qb", "other")
    (d / "k.txt").write_text('aws_key = "AKIA' + 'Z7QX3NFT5LRW2KJD"\n')
    git(d, "add", "-A")
    git(d, "commit", "-qm", "k")
    git(d, "checkout", "-q", "main")
    git(tmp_path, "clone", "-q", f"file://{d}", "cloned")
    assert result(tmp_path / "cloned", scan=True)["history"].status == "broken"


@needs_gitleaks
def test_secret_added_inside_a_merge_is_found(repo):  # noqa: F811
    d = repo({"a": "1"})
    git(d, "checkout", "-qb", "side")
    git(d, "commit", "-qm", "side", "--allow-empty")
    git(d, "checkout", "-q", "main")
    git(d, "commit", "-qm", "main", "--allow-empty")
    git(d, "merge", "-q", "--no-commit", "--no-ff", "side")
    (d / "k.txt").write_text('aws_key = "AKIA' + 'Z7QX3NFT5LRW2KJD"\n')
    git(d, "add", "-A")
    git(d, "commit", "-qm", "merge")
    plain = subprocess.run(["gitleaks", "git", "--redact", "--no-banner", "."], cwd=d, check=False, capture_output=True)
    assert plain.returncode == 0  # the default scan misses it, which is why the configs pass -m
    assert result(d, scan=True)["history"].status == "broken"


# ---- CI that looks right


@pytest.mark.parametrize(
    "step,status",
    [
        ("run: pip install pytest", "missing"),
        ("run: pip install pytest && pytest", "ok"),
        ("run: pytest || echo failed", "broken"),
        ("run: pytest || exit 1", "ok"),
        ("run: pytest && coverage report || true", "broken"),
        ("run: git ls-files | xargs pytest", "ok"),
        ("{run: pytest, if: false}", "missing"),
        ("{run: pytest, if: \"github.event_name == 'push'\"}", "unknown"),
        ("run: make ci", "unknown"),
        ("run: pytest --version", "missing"),
        ("run: pytest --co -q", "missing"),
        ("run: pytest -k version", "ok"),
        ("run: pytest --cov", "ok"),
        ("{run: pytest | tee log, shell: sh}", "unknown"),
        ("{run: pytest | tee log, shell: 'bash {0}'}", "unknown"),
        ("run: |\n        pip install pytest\n        pytest | tee log", "unknown"),
        ("run: pytest --collect-only -q", "missing"),
        ("run: pytest | tee log", "unknown"),
        ("{run: pytest | tee log, shell: bash}", "ok"),
        ("run: make test", "ok"),
        ("run: uv run --frozen pytest -q", "ok"),
    ],
)
def test_what_counts_as_running_tests(repo, step, status):  # noqa: F811
    assert ci(repo, f"    steps:\n    - {step}\n")["ci-tests"].status == status


def test_job_that_never_runs(repo):  # noqa: F811
    assert ci(repo, "    if: false\n    steps: [{run: pytest}]\n")["ci-tests"].status == "missing"


def test_downloading_a_scanner_is_not_scanning(repo):  # noqa: F811
    body = (
        "    steps:\n    - run: |\n        curl -o gitleaks https://example.com/gitleaks\n        chmod +x gitleaks\n"
    )
    assert ci(repo, body)["ci-secrets"].status == "missing"


def test_checks_in_a_shared_workflow(repo):  # noqa: F811
    assert ci(repo, "    uses: ./.github/workflows/shared.yml\n")["ci-tests"].status == "unknown"


def test_build_before_tests_in_one_job(repo):  # noqa: F811
    assert ci(repo, "    steps: [{run: npm run build}, {run: npm test}]\n")["ci-build"].status == "broken"
    assert ci(repo, "    steps: [{run: npm test}, {run: npm run build}]\n", "b")["ci-build"].status == "ok"


def test_cancel_rules(repo):  # noqa: F811
    base = "on: {push: %s, pull_request: }\nconcurrency: {group: %s, cancel-in-progress: true}\njobs: {}\n"
    cases = [("{branches: [main]}", "x", "broken"), ("{tags: ['v*']}", "x", "ok"), ("", '"${{ github.sha }}"', "ok")]
    for i, (push, group, status) in enumerate(cases):
        assert result(repo(workflow(base % (push, group)), f"c{i}"))["ci-cancel"].status == status


# ---- hooks that look right


def test_history_hook_that_can_be_skipped(repo):  # noqa: F811
    cfg = GITLEAKS + "  - id: gitleaks\n    entry: gitleaks git --redact .\n    stages: [pre-push]\n"
    assert result(repo({".pre-commit-config.yaml": cfg}))["push-secrets"].status == "broken"


def test_hook_file_that_is_not_executable(repo):  # noqa: F811
    d = repo({".pre-commit-config.yaml": GITLEAKS})
    (d / ".git/hooks").mkdir(exist_ok=True)
    (d / ".git/hooks/pre-commit").write_text("#!/bin/sh\n")
    os.chmod(d / ".git/hooks/pre-commit", 0o644)
    assert result(d)["hooks"].status == "broken"


@pytest.mark.parametrize(
    "args,status", [("", "ok"), ("\n    args: [--branch, main]", "ok"), ("\n    args: [--branch, develop]", "missing")]
)
def test_which_branch_is_protected(repo, args, status):  # noqa: F811
    cfg = f"repos:\n- repo: x\n  hooks:\n  - id: no-commit-to-branch{args}\n"
    assert result(repo({".pre-commit-config.yaml": cfg}))["commit-main"].status == status


def test_env_ignored_only_on_this_machine(repo):  # noqa: F811
    d = repo({})
    (d / ".git/info").mkdir(exist_ok=True)
    (d / ".git/info/exclude").write_text(".env\n")
    assert result(d)["env"].detail == ".env is not ignored"


def test_zero_day_wait_is_no_wait(repo):  # noqa: F811
    assert result(repo({"package.json": "{}", ".npmrc": "min-release-age=0\n"}))["deps-age"].status == "missing"


# ---- odd shapes must not crash


@pytest.mark.parametrize("bad", ["foo", "[a]", "null", "3"])
def test_odd_with(repo, bad):  # noqa: F811
    body = f"    steps:\n    - {{uses: actions/checkout@v7, with: {bad}}}\n    - run: gitleaks git .\n"
    assert ci(repo, body)["ci-secrets"].status == "broken"


def test_odd_stages(repo):  # noqa: F811
    result(repo({".pre-commit-config.yaml": "repos:\n- hooks:\n  - {id: gitleaks, stages: [[a]]}\n"}))


def test_yaml_bomb(repo):  # noqa: F811
    lines = ["a0: &a0 [x, x]"] + [f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 9)}]" for i in range(1, 12)]
    d = repo(workflow("\n".join(lines) + "\non: pull_request\njobs: {j: {runs-on: *a11, steps: []}}\n"))
    assert result(d)["yaml"].status == "broken"


def test_dependabot_with_its_own_branch_names(repo, monkeypatch):  # noqa: F811
    d = repo({".github/dependabot.yml": "updates:\n- package-ecosystem: npm\n  open-pull-requests-limit: 1\n"})
    for ref, status in (("dependabot-npm_and_yarn-lodash-4", "at its limit"), ("renamed", "couldn't match")):
        pr = {"user": {"login": "dependabot[bot]"}, "head": {"ref": ref}}
        monkeypatch.setattr(A, "gh", lambda p, pr=pr: (True, [pr]) if "/pulls" in p else (False, "Not Found"))
        r = {c.id: c for c in A.check_github(A.Repo(d), "o/r", {})}
        assert status in r["deps-stuck"].detail
        assert r["alerts"].status == "unknown"


# ---- final cross-model review


@pytest.mark.parametrize(
    "cmd,status",
    [
        ("gitleaks dir .", "broken"),
        ("gitleaks git .", "ok"),
        ("gitleaks detect --no-git", "broken"),
        ("gitleaks --config x.toml git .", "ok"),
        ("gitleaks version", "missing"),
        ("gitleaks detect --no-git=true", "broken"),
        ('"$GITLEAKS" git .', "ok"),
    ],
)
def test_history_scan_must_read_history(repo, cmd, status):  # noqa: F811
    if status != "missing":
        assert result(repo({".husky/pre-push": cmd + "\n"}))["push-secrets"].status == status
    body = f"    steps:\n    - {{uses: actions/checkout@v7, with: {{fetch-depth: 0}}}}\n    - run: '{cmd}'\n"
    assert ci(repo, body, "ci")["ci-secrets"].status == status


def test_build_before_a_later_check_in_the_same_job(repo):  # noqa: F811
    steps = "    steps: [{run: npm test}, {run: npm run build}, {run: npm audit}]\n"
    assert ci(repo, steps)["ci-build"].status == "broken"


def test_one_green_workflow_does_not_hide_a_red_one(repo, monkeypatch):  # noqa: F811
    d = repo({})

    def runs(*pairs):
        return {
            "workflow_runs": [
                {"head_sha": "a", "path": f".github/workflows/{n}.yml", "conclusion": c} for n, c in pairs
            ]
        }

    for data, status in (
        (runs(("security", "success"), ("ci", "failure")), "broken"),
        (runs(("security", "skipped"), ("ci", "success")), "ok"),
        (runs(("security", "success"), ("ci", None)), "unknown"),
        (runs(("security", "skipped")), "unknown"),
    ):
        monkeypatch.setattr(A, "gh", lambda p, x=data: (True, x) if "/runs" in p else (False, ""))
        r = {c.id: c for c in A.check_github(A.Repo(d), "o/r", {})}
        assert r["main-green"].status == status


def test_a_hook_that_hangs_is_not_a_gate(tmp_path, monkeypatch):
    c = P.Copy(make(tmp_path, GOOD_COMMIT, GOOD_PUSH), tmp_path / "t" if (tmp_path / "t").mkdir() is None else tmp_path)
    monkeypatch.setattr(c, "run", lambda cmd, cwd: subprocess.CompletedProcess(cmd, 127, "", "TimeoutExpired"))
    with pytest.raises(P.CantTell):
        c.push()


def test_linked_package_outside_the_repo_is_not_reachable(tmp_path):
    outside = tmp_path / "shared"
    outside.mkdir()
    hook = "#!/bin/sh\necho x > node_modules/shared/written 2>/dev/null\nexit 0\n"
    d = make(tmp_path, hook, hook)
    (d / "node_modules").mkdir()
    (d / "node_modules/shared").symlink_to(outside)
    P.prove(d)
    assert not (outside / "written").exists()


def test_staged_scan_split_over_two_lines(repo):  # noqa: F811
    d = repo({".husky/pre-push": "gitleaks git \\\n  --pre-commit --staged\n"})
    assert result(d)["push-secrets"].status == "broken"


def test_history_scan_and_full_checkout_in_different_jobs(repo):  # noqa: F811
    body = (
        "    steps:\n    - {uses: actions/checkout@v7, with: {fetch-depth: 0}}\n    - run: gitleaks dir .\n"
        "  k:\n    steps:\n    - uses: actions/checkout@v7\n    - run: gitleaks git .\n"
    )
    assert ci(repo, body)["ci-secrets"].status == "broken"


def test_build_in_its_own_workflow(repo):  # noqa: F811
    d = repo(
        {
            ".github/workflows/t.yml": "on: pull_request\njobs: {t: {steps: [{run: pytest}]}}\n",
            ".github/workflows/b.yml": "on: pull_request\njobs: {b: {steps: [{run: npm run build}]}}\n",
        }
    )
    assert result(d)["ci-build"].status == "unknown"


def test_prove_needs_the_repos_tools(tmp_path):
    d = make(tmp_path, GOOD_COMMIT, GOOD_PUSH)
    (d / "package.json").write_text("{}")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "js")
    assert results(d) == [P.UNSURE]


def test_colon_in_a_workflow_file_name(repo):  # noqa: F811
    d = repo({".github/workflows/ci:tests.yml": "on: pull_request\njobs: {t: {steps: [{run: pytest}]}}\n"})
    assert result(d)["ci-tests"].status == "ok"
