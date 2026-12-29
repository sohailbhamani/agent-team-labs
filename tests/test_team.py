"""team.py, with a fake `claude` on the PATH. No model runs."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "plugins/agent-team/skills/agent-team/scripts/team.py"
FAKE = """#!{python}
import json, os, subprocess, sys, time
full = sys.stdin.read()
prompt = full.splitlines()[0]
with open(os.environ["SEEN"] + ".part", "w") as f:
    json.dump({{"args": sys.argv[1:], "prompt": full, "cwd": os.getcwd(), "pid": os.getpid()}}, f)
os.replace(os.environ["SEEN"] + ".part", os.environ["SEEN"])
if "slow" in prompt:
    time.sleep(60)
if "leave" in prompt:
    subprocess.Popen(["/bin/sleep", "60"])
if "wander" in prompt:
    subprocess.run(["git", "switch", "-qc", "elsewhere"], check=True)
if "build" in prompt:
    open("new.txt", "w").write("hi")
    if "forget" not in prompt:
        subprocess.run(["git", "add", "."], check=True)
        subprocess.run(["git", "commit", "-qm", "built"], check=True)
print(json.dumps({{"result": "my notes", "is_error": "break" in prompt, "total_cost_usd": 0.1}}))
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    fake = tmp_path / "bin/claude"
    fake.parent.mkdir()
    fake.write_text(FAKE.format(python=sys.executable))
    fake.chmod(0o755)
    # Only the fake, git and ps. If the fake can't run, the real one must not be found.
    # Started by its full path, because git can't find its own files through a link when a hook runs this.
    for tool in ("git", "ps"):
        (fake.parent / tool).write_text(f'#!/bin/sh\nexec "{shutil.which(tool)}" "$@"\n')
        (fake.parent / tool).chmod(0o755)
    monkeypatch.setenv("PATH", str(fake.parent))
    monkeypatch.setenv("SEEN", str(tmp_path / "seen.json"))
    d = tmp_path / "app"
    d.mkdir()
    for args in (["init", "-qb", "main"], ["config", "user.name", "t"], ["config", "user.email", "t@example.com"]):
        subprocess.run(["git", *args], cwd=d, check=True)
    (d / "a.txt").write_text("a\n")
    subprocess.run(["git", "add", "."], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "one"], cwd=d, check=True)
    assert team(d, "init", "--test", "npm test").returncode == 0
    return d


def team(d, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=d, check=False, capture_output=True, text=True, timeout=40
    )


def runs(d):
    return sorted((json.loads(p.read_text()) for p in (d / ".team/runs").glob("*.json")), key=lambda r: r["started"])


def seen(d):
    return json.loads((d.parent / "seen.json").read_text())


def test_works_in_its_own_folder_and_leaves_yours_alone(repo):
    assert team(repo, "run", "builder", "build it").returncode == 0
    (r,) = runs(repo)
    assert (r["status"], r["commits"], r["uncommitted"]) == ("done", 1, False)
    assert Path(seen(repo)["cwd"]).resolve() == Path(r["folder"]).resolve() != repo.resolve()
    assert not (repo / "new.txt").exists()
    branch = subprocess.run(["git", "branch", "--show-current"], cwd=repo, check=True, capture_output=True, text=True)
    assert branch.stdout.strip() == "main"


def test_roles_only_get_their_own_tools(repo):
    team(repo, "run", "tester", "look")
    args = seen(repo)["args"]
    allowed = args[args.index("--allowedTools") + 1 :]
    assert allowed == ["Read", "Grep", "Glob", "Bash(git diff *)", "Bash(npm test)", "Bash(npm test *)"]
    assert args[args.index("--disallowedTools") + 1 :][:4] == [
        "Bash(git push *)",
        "Bash(git merge *)",
        "Bash(git pull *)",
        "Bash(gh pr merge *)",
    ]
    assert args[args.index("--tools") + 1] == "Read,Grep,Glob,Bash"
    assert args[args.index("--permission-mode") + 1] == "dontAsk"
    assert all(json.loads(args[args.index("--settings") + 1])["permissions"].values())


def test_the_tester_gets_the_job_but_not_the_builders_notes(repo):
    team(repo, "run", "builder", "build it")
    (built,) = runs(repo)
    assert team(repo, "run", "tester", "find problems", "--from", built["id"]).returncode == 0
    assert "build it" in seen(repo)["prompt"]
    assert "my notes" not in seen(repo)["prompt"]
    assert (Path(seen(repo)["cwd"]) / "new.txt").exists()


def test_stop_blocks_new_runs(repo):
    team(repo, "stop", "too expensive")
    blocked = team(repo, "run", "builder", "build it")
    assert blocked.returncode != 0
    assert "too expensive" in blocked.stderr
    assert not (repo / ".team/runs").exists()
    team(repo, "start")
    assert team(repo, "run", "builder", "build it").returncode == 0


def start_slow(repo):
    """An agent that is busy, and the script watching it."""
    cmd = [sys.executable, str(SCRIPT), "run", "builder", "slow"]
    runner = subprocess.Popen(cmd, cwd=repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 15
    while time.time() < deadline and not ((repo.parent / "seen.json").exists() and runs(repo)[0].get("agent")):
        time.sleep(0.05)
    return runner, seen(repo)["pid"]


def gone(pid):
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


@pytest.mark.parametrize("how", [signal.SIGTERM, signal.SIGHUP])
def test_closing_the_script_ends_its_agent(repo, how):
    runner, agent = start_slow(repo)
    runner.send_signal(how)
    runner.wait(15)
    assert gone(agent)
    assert runs(repo)[0]["status"] == "stopped"


def test_stop_ends_an_agent_whose_script_was_killed(repo):
    runner, agent = start_slow(repo)
    runner.kill()
    runner.wait(15)
    assert "lost" in team(repo, "status").stdout
    assert team(repo, "stop").returncode == 0
    assert gone(agent)


def test_stop_works_from_inside_an_agents_folder(repo):
    runner, agent = start_slow(repo)
    assert team(Path(runs(repo)[0]["folder"]), "stop").returncode == 0
    assert gone(agent)
    assert (repo / ".team/STOP").exists()
    runner.wait(15)


def test_stop_then_start_right_away_still_stops(repo):
    runner, agent = start_slow(repo)
    team(repo, "stop")
    team(repo, "start")
    assert gone(agent)
    runner.wait(15)


def test_a_stop_during_startup_is_not_missed(repo):
    """Stop, then start, while git is still making the folder. The agent must never launch."""
    fake = repo.parent / "bin/git"
    fake.write_text(fake.read_text().replace("exec", 'case "$*" in *"worktree add"*) /bin/sleep 2;; esac\nexec', 1))
    runner = subprocess.Popen(
        [sys.executable, str(SCRIPT), "run", "builder", "build it"], cwd=repo, stdout=subprocess.DEVNULL
    )
    time.sleep(1)
    team(repo, "stop")
    team(repo, "start")
    assert runner.wait(20) != 0
    assert not (repo.parent / "seen.json").exists()
    assert runs(repo)[0]["status"] == "stopped"


def test_setup_runs_in_the_new_folder_first(repo):
    team(repo, "init", "--setup", "echo installed > packages.txt")
    team(repo, "run", "tester", "look")
    assert (Path(runs(repo)[0]["folder"]) / "packages.txt").exists()
    assert not (repo / "packages.txt").exists()


def test_a_failed_setup_never_starts_the_agent(repo):
    team(repo, "init", "--setup", "exit 3")
    assert team(repo, "run", "tester", "look").returncode != 0
    assert not (repo.parent / "seen.json").exists()


def test_nothing_the_agent_started_outlives_it(repo):
    assert team(repo, "run", "builder", "leave something running").returncode == 0
    group = str(runs(repo)[0]["agent"])
    left = subprocess.run(["ps", "-axo", "pgid=,stat="], check=True, capture_output=True, text=True).stdout
    assert not [x for x in left.splitlines() if x.split()[0] == group and "Z" not in x]


def test_commits_on_another_branch_are_not_reported_as_done(repo):
    assert team(repo, "run", "builder", "wander off and build it").returncode != 0
    assert (runs(repo)[0]["status"], runs(repo)[0]["commits"]) == ("failed", 0)


def test_stop_sees_the_same_agent_from_another_time_zone(repo, monkeypatch):
    runner, agent = start_slow(repo)
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    assert "running" in team(repo, "status").stdout
    assert team(repo, "stop").returncode == 0
    assert gone(agent)
    runner.wait(15)


def test_starts_from_a_remote_with_another_name(repo):
    there = repo.parent / "there.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(there)], check=True)
    here = repo.parent / "here"
    subprocess.run(["git", "clone", "-q", "-o", "upstream", str(there), str(here)], check=True)
    team(here, "init")
    assert team(here, "run", "tester", "look").returncode == 0


def test_starting_never_moves_your_own_main(repo):
    there = repo.parent / "there.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(there)], check=True)
    here = repo.parent / "here"
    subprocess.run(["git", "clone", "-q", str(there), str(here)], check=True)
    run = lambda *a: subprocess.run(["git", *a], cwd=here, check=True, capture_output=True, text=True).stdout.strip()
    run("switch", "-qc", "mine")
    run("config", "remote.origin.fetch", "+refs/heads/main:refs/heads/main")  # a mirror style setting
    before = run("rev-parse", "main")
    (repo / "a.txt").write_text("b\n")
    subprocess.run(["git", "commit", "-qam", "two"], cwd=repo, check=True)
    subprocess.run(["git", "push", "-q", str(there), "main"], cwd=repo, check=True)
    team(here, "init")
    assert team(here, "run", "tester", "look").returncode == 0
    assert run("rev-parse", "main") == before
    assert run("rev-parse", "origin/main") == runs(here)[0]["base"] != before


def test_stop_never_ends_a_process_that_only_shares_the_number(repo):
    team(repo, "run", "builder", "build it")
    (r,) = runs(repo)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
    r |= {"status": "running", "pid": other.pid, "pid_born": "x", "agent": other.pid, "agent_born": "x"}
    (repo / f".team/runs/{r['id']}.json").write_text(json.dumps(r))
    team(repo, "stop")
    assert other.poll() is None
    other.kill()
    other.wait()


def test_stop_ends_an_agent_that_is_already_running(repo):
    runner, agent = start_slow(repo)
    assert team(repo, "stop").returncode == 0
    assert gone(agent)
    assert runner.wait(15) != 0
    assert runs(repo)[0]["status"] == "stopped"


def test_an_error_is_not_reported_as_done(repo):
    assert team(repo, "run", "builder", "break").returncode != 0
    assert runs(repo)[0]["status"] == "failed"


def test_clean_keeps_work_nobody_committed(repo):
    team(repo, "run", "builder", "build it")
    team(repo, "run", "builder", "build but forget to commit")
    done, forgot = runs(repo) if runs(repo)[0]["commits"] else reversed(runs(repo))
    assert forgot["uncommitted"]
    team(repo, "clean")
    assert not Path(done["folder"]).exists()
    assert (Path(forgot["folder"]) / "new.txt").exists()
    kept = subprocess.run(["git", "rev-parse", "--verify", done["branch"]], cwd=repo, check=False, capture_output=True)
    assert kept.returncode == 0


def test_clean_keeps_ignored_files_unless_told(repo):
    (repo / ".git/info/exclude").write_text("local.db\n")
    team(repo, "run", "builder", "build it")
    folder = Path(runs(repo)[0]["folder"])
    (folder / "local.db").write_text("data")
    assert "local.db" in team(repo, "clean").stdout
    assert (folder / "local.db").exists()
    team(repo, "clean", "--ignored")
    assert not folder.exists()


def test_clean_sees_new_files_even_if_git_is_told_to_hide_them(repo):
    subprocess.run(["git", "config", "status.showUntrackedFiles", "no"], cwd=repo, check=True)
    team(repo, "run", "builder", "build but forget to commit")
    team(repo, "clean", "--ignored")
    assert (Path(runs(repo)[0]["folder"]) / "new.txt").exists()


def test_unfinished_work_cant_be_handed_over(repo):
    team(repo, "run", "builder", "build but forget to commit")
    handed = team(repo, "run", "tester", "check", "--from", runs(repo)[0]["id"])
    assert "nobody committed" in handed.stderr


@pytest.mark.parametrize("link", [False, True])
def test_clean_keeps_an_edit_git_was_told_to_ignore(repo, link):
    team(repo, "run", "builder", "build it")
    folder = Path(runs(repo)[0]["folder"])
    subprocess.run(["git", "update-index", "--assume-unchanged", "a.txt"], cwd=folder, check=True)
    (folder / "a.txt").unlink()
    if link:
        (folder / "a.txt").symlink_to("not-here")
    else:
        (folder / "a.txt").write_text("my local settings\n")
    assert "a.txt" in team(repo, "clean", "--ignored").stdout
    if link:
        assert os.readlink(folder / "a.txt") == "not-here"
    else:
        assert (folder / "a.txt").read_text() == "my local settings\n"


def test_clean_works_with_a_file_name_that_isnt_text(repo):
    # Put straight into git, because a Mac can't have a file with this name.
    entry = b"100644 blob " + subprocess.run(
        ["git", "hash-object", "-w", "a.txt"], cwd=repo, check=True, capture_output=True
    ).stdout.strip() + b"\todd\xff.txt\0"  # fmt: skip
    subprocess.run(["git", "update-index", "-z", "--index-info"], cwd=repo, check=True, input=entry)
    code = f"import importlib.util as u; s = u.spec_from_file_location('t', {str(SCRIPT)!r}); m = u.module_from_spec(s)"
    code += "; s.loader.exec_module(m); from pathlib import Path; print(m.hidden(Path('.')))"
    done = subprocess.run([sys.executable, "-c", code], cwd=repo, check=False, capture_output=True, text=True)
    assert done.stdout.strip() == "[]", done.stderr


@pytest.mark.parametrize("broken", ["*lstart*", "*"])
def test_an_agent_we_could_not_find_again_never_starts(repo, broken):
    ps = repo.parent / "bin/ps"
    ps.write_text(ps.read_text().replace("exec", f'case "$*" in {broken}) exit 1;; esac\nexec', 1))
    done = team(repo, "run", "builder", "build it")
    assert done.returncode == 1 and "didn't start" in done.stdout
    assert not (repo.parent / "seen.json").exists()
    assert runs(repo)[0]["status"] == "failed"


def test_starting_keeps_what_you_fetched_last(repo):
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(repo.parent / "remote.git")], check=True)
    subprocess.run(["git", "remote", "add", "origin", str(repo.parent / "remote.git")], cwd=repo, check=True)
    (repo / ".git/FETCH_HEAD").write_text("mine")
    assert team(repo, "run", "builder", "build it").returncode == 0
    assert (repo / ".git/FETCH_HEAD").read_text() == "mine"


def test_an_empty_task_is_refused(repo):
    assert team(repo, "run", "builder", " ").returncode != 0
    assert not (repo / ".team/runs").exists()


def test_init_keeps_ignore_rules_you_added(repo):
    ignore = repo / ".team/.gitignore"
    ignore.write_text("private/\n")
    team(repo, "init")
    assert ignore.read_text() == "private/\nruns/\nSTOP\nstops.log\n"


def test_init_keeps_roles_you_changed(repo):
    role = repo / ".team/roles/builder.md"
    role.write_text("---\ntools: Read\n---\nmine\n")
    team(repo, "init")
    assert role.read_text().endswith("mine\n")


def test_an_unknown_role_is_refused(repo):
    assert "No role called" in team(repo, "run", "../builder", "x").stderr


def test_stop_ends_a_setup_command_that_hangs(repo):
    team(repo, "init", "--setup", "echo $$ > setup.pid; /bin/sleep 60")
    runner = subprocess.Popen(
        [sys.executable, str(SCRIPT), "run", "builder", "build it"], cwd=repo, stdout=subprocess.DEVNULL
    )
    deadline = time.time() + 15
    while time.time() < deadline and not (runs(repo) and list(repo.parent.glob("app-team/*/setup.pid"))):
        time.sleep(0.05)
    time.sleep(0.2)
    setup = int(next(repo.parent.glob("app-team/*/setup.pid")).read_text())
    assert team(repo, "stop").returncode == 0
    assert gone(setup)
    assert runner.wait(15) != 0
    assert not (repo.parent / "seen.json").exists()


def test_stop_reports_something_a_dead_agent_left_running(repo):
    team(repo, "run", "builder", "build it")
    (r,) = runs(repo)
    leader = subprocess.Popen(
        ["/bin/sh", "-c", "/bin/sleep 30 & echo $!"], start_new_session=True, stdout=subprocess.PIPE
    )
    child = int(leader.stdout.readline())
    leader.wait(10)
    r |= {"status": "running", "pid": leader.pid, "pid_born": "x", "agent": leader.pid, "agent_born": "x"}
    (repo / f".team/runs/{r['id']}.json").write_text(json.dumps(r))
    try:
        stopped = team(repo, "stop")
        assert stopped.returncode != 0
        assert f"process group {leader.pid}" in stopped.stdout
        assert "STILL RUNNING" in stopped.stdout
    finally:
        os.kill(child, signal.SIGKILL)


def test_work_on_another_branch_is_kept_and_cant_be_handed_over(repo):
    team(repo, "run", "builder", "wander off and build it")
    (r,) = runs(repo)
    assert "left its branch" in team(repo, "clean").stdout
    assert (Path(r["folder"]) / "new.txt").exists()
    assert "finished its work" in team(repo, "run", "tester", "check", "--from", r["id"]).stderr


def test_your_git_name_and_login_settings_reach_the_agent(repo, monkeypatch):
    monkeypatch.setenv("GIT_AUTHOR_NAME", "someone")
    team(repo, "run", "builder", "build it")
    author = ["git", "log", "-1", "--format=%an", runs(repo)[0]["branch"]]
    assert subprocess.run(author, cwd=repo, check=True, capture_output=True, text=True).stdout.strip() == "someone"


def test_a_commit_can_only_be_written_one_way(repo):
    team(repo, "run", "builder", "build it")
    args = seen(repo)["args"]
    (group,) = json.loads(args[args.index("--settings") + 1])["hooks"]["PreToolUse"]
    assert group["matcher"] == "Bash"

    def refused(command):
        sent = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
        check = ["/bin/sh", "-c", group["hooks"][0]["command"]]
        done = subprocess.run(check, input=sent, check=False, capture_output=True, text=True)
        assert ("git commit -m" in done.stderr) == (done.returncode == 2)
        return done.returncode == 2

    for command in (
        "git commit -nm x",
        'git commit -m "x" -qn',
        'git commit -m "x" --no-veri',
        "git commit -m x ?qn",
        "echo -qn | xargs git commit -m x",
        'git commit -m "x" && git commit -m "x" -n',
    ):
        assert refused(command), command
    for command in ('git commit -m "fix - and follow-up"', 'git add -A && git commit -m "x"', "npm test"):
        assert not refused(command), command


def test_stop_never_says_gone_when_it_cant_look(repo):
    team(repo, "run", "builder", "build it")
    (r,) = runs(repo)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
    when = subprocess.run(
        ["ps", "-o", "lstart=", "-p", str(other.pid)],
        env={**os.environ, "TZ": "UTC", "LC_ALL": "C"}, check=True, capture_output=True, text=True,
    ).stdout.strip()  # fmt: skip
    r |= {"status": "running", "pid": other.pid, "pid_born": "x", "agent": other.pid, "agent_born": when}
    (repo / f".team/runs/{r['id']}.json").write_text(json.dumps(r))
    fake = repo.parent / "bin/ps"
    fake.write_text(fake.read_text().replace("exec", 'case "$*" in -axo*) exit 1;; esac\nexec', 1))
    stopped = team(repo, "stop")
    other.kill()
    other.wait()
    assert stopped.returncode != 0
    assert "STILL RUNNING" in stopped.stdout
