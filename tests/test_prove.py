"""Uses small husky-style hooks so no network or tools are needed."""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "plugins/ai-ready/skills/ai-ready/scripts"))
import prove as P

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null"]
GOOD_COMMIT = """#!/bin/sh
[ "$(git branch --show-current)" = main ] && exit 1
git diff --cached --name-only | grep -qx '.env' && exit 1
git diff --cached | grep -q 'AKIA' && exit 1
exit 0
"""
GOOD_PUSH = """#!/bin/sh
git grep -q 'AKIA[A-Z2-7]' && exit 1
git ls-files | grep -q test_prove_gate && exit 1
exit 0
"""


def make(tmp_path, commit=None, push=None):
    d = tmp_path / "r"
    (d / ".husky").mkdir(parents=True)
    (d / "pyproject.toml").write_text("")
    for name, text in (("pre-commit", commit), ("pre-push", push)):
        if text:
            (d / ".husky" / name).write_text(text)
            (d / ".husky" / name).chmod(0o755)
    (d / "keep").write_text("")
    (d / ".husky/keep").write_text("")
    subprocess.run([*GIT, "init", "-q", "-b", "main"], cwd=d, check=True)
    subprocess.run([*GIT, "add", "-A"], cwd=d, check=True)
    subprocess.run([*GIT, "commit", "-qm", "x"], cwd=d, check=True)
    return d


def snapshot(d):
    return {str(p.relative_to(d)): (p.read_bytes(), p.stat().st_mtime_ns) for p in d.rglob("*") if p.is_file()}


def results(d):
    return [r["result"] for r in P.prove(d)]


def test_good_hooks_stop_everything(tmp_path):
    assert results(make(tmp_path, GOOD_COMMIT, GOOD_PUSH)) == [P.STOPPED] * 5


def test_hooks_that_do_nothing_are_caught(tmp_path):
    ok = "#!/bin/sh\nexit 0\n"
    assert results(make(tmp_path, ok, ok)) == [P.PASSED] * 5


def test_hooks_that_refuse_everything_prove_nothing(tmp_path):
    no = "#!/bin/sh\nexit 1\n"
    assert results(make(tmp_path, no, no)) == [P.UNSURE] * 5


def test_your_folder_is_untouched(tmp_path):
    d = make(tmp_path, GOOD_COMMIT, GOOD_PUSH)
    (d / ".env").write_text("REAL=1\n")
    before = snapshot(d)
    P.prove(d)
    assert snapshot(d) == before
