# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Run a small team of Claude Code agents, each in its own copy of the repo.

Agents commit to their own branch. This never pushes and never merges.
Each run uses your Claude plan or API credit. Needs macOS, Linux or WSL.

    uv run team.py init [--setup "npm ci"] [--test "npm test"]
    uv run team.py run ROLE "TASK" [--from RUN] [--budget 5]
    uv run team.py status
    uv run team.py stop "why"  |  start
    uv run team.py clean [--ignored]            remove the folders of finished runs
"""

from __future__ import annotations

import argparse
import contextlib
import inspect
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

# Git sets GIT_DIR and friends inside hooks, which would point every command at the wrong folder.
# Your login and name settings, such as GIT_SSH_COMMAND, stay.
LOCAL = subprocess.run(["git", "rev-parse", "--local-env-vars"], check=False, capture_output=True, text=True).stdout
ENV = {k: v for k, v in os.environ.items() if k not in LOCAL.split() or k.startswith("GIT_CONFIG")}
STAY_INSIDE = {
    "permissions": {"blockWritesOutsideWorkingDirectories": True, "blockReadsOutsideWorkingDirectories": True}
}

SETUP_FAILED = 97

ROLES = {
    "planner": (
        "Read, Grep, Glob",
        """You split one feature into pieces that different agents can build at the same time.

For each piece give the files it owns, what it has to do, and how to tell it works. No two pieces
may own the same file. If two pieces need to agree on something, such as a function name or the shape
of some data, write that down exactly and put it in both. If the work doesn't split, say so and
give one piece. Don't write any code.""",
    ),
    "builder": (
        "Read, Grep, Glob, Edit, Write, Bash(git add *), Bash(git commit -m *){test}",
        """You build one piece of a feature. Other agents are building the rest and you can't see their work.

Only change the files your task gives you. If you need a change somewhere else, stop and say what you
need. Write a test for what you build, run the tests, and commit. Finish with what you built, what you
tested, and anything you weren't sure about. Never skip a hook or a check to get a commit through.""",
    ),
    "tester": (
        "Read, Grep, Glob, Bash(git diff *){test}",
        """You check a change you did not write. Find what's wrong with it.

Use git diff to see what changed between the starting commit and this branch. Run the tests. Then look for what
they don't cover: other code that uses what changed, missing cases, and tests that were loosened. For
each problem give the file, what breaks and how to see it. Don't fix anything.""",
    ),
}


def fine(command: str) -> bool:
    """False for any git commit that isn't written the one plain way.

    There are too many ways to write git commit -n to list them, and some don't look like one.
    """
    words = r"""(?:"[^"$`\\]*"|'[^']*')"""
    if re.fullmatch(rf"\s*(?:git add [\w./ -]+&& *)?git commit(?: -m {words})+\s*", command):
        return True
    unquoted = re.sub(r"\\\n|[\"'\\]", "", command)
    return not re.search(r"\bgit\b.*(?<![\w./=-])commit(?![\w./-])", unquoted, re.DOTALL)


def settings() -> str:
    """Claude runs fine() before every command, and doesn't run the command if it says no or breaks."""
    say = 'Commit with git commit -m "message" and nothing after it. No $, ` or \\ in the message.'
    code = f"import json, re, sys\n{inspect.getsource(fine)}\n"
    code += f'sys.exit(None if fine(json.load(sys.stdin)["tool_input"]["command"]) else {say!r})'
    hook = {"type": "command", "command": shlex.join([sys.executable, "-I", "-c", code]) + " || exit 2"}
    return json.dumps(STAY_INSIDE | {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [hook]}]}})


def git(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, env=ENV, check=False, capture_output=True, text=True)
    if check and done.returncode:
        sys.exit(f"git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip()


class Team:
    def __init__(self) -> None:
        # Always the main checkout. Run from an agent's folder, `stop` must still stop the real team.
        shared = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir"))
        if shared.name != ".git":
            sys.exit("Run this from a normal clone, not a bare repo or a submodule.")
        self.repo = shared.parent
        self.dir = self.repo / ".team"
        self.runs, self.stop_file, self.stops = self.dir / "runs", self.dir / "STOP", self.dir / "stops.log"
        self.folders = self.repo.parent / f"{self.repo.name}-team"

    def stop_count(self) -> int:
        """Goes up with every stop, so a stop and a quick start can't slip past an agent."""
        return self.stops.stat().st_size if self.stops.exists() else 0

    def save(self, run: dict[str, Any]) -> None:
        """One file per run, and only that run writes it, so two agents never overwrite each other."""
        self.runs.mkdir(parents=True, exist_ok=True)
        part = self.runs / f"{run['id']}.part"
        part.write_text(json.dumps(run, indent=2))
        part.replace(self.runs / f"{run['id']}.json")

    def load(self) -> list[dict[str, Any]]:
        runs = [json.loads(p.read_text()) for p in self.runs.glob("*.json")]
        return sorted(runs, key=lambda r: r["started"])

    def role(self, name: str) -> tuple[list[str], str]:
        path = self.dir / "roles" / f"{name}.md"
        if not re.fullmatch(r"[\w-]+", name) or not path.is_file():
            sys.exit(f"No role called {name}. Run init first, or add .team/roles/{name}.md.")
        found = re.fullmatch(r"---\ntools: *(.*?)\n---\n(.*)", path.read_text(), re.DOTALL)
        if not found:
            sys.exit(f"{path} needs to start with ---, a tools: line, and ---.")
        return [t.strip() for t in re.split(r",(?![^(]*\))", found[1]) if t.strip()], found[2].strip()

    def start_point(self) -> str:
        """The latest main from the remote, or the current commit if there is no remote."""
        remotes = git("remote").splitlines()
        if remotes:
            name = "origin" if "origin" in remotes else remotes[0]
            if len(remotes) > 1 and name != "origin":
                sys.exit("There's more than one remote and none is called origin, so I can't tell which has main.")
            # Ask each time, because main may have been renamed since the clone.
            found = re.match(r"ref: refs/heads/(\S+)\tHEAD", git("ls-remote", "--symref", "--", name, "HEAD"))
            if not found:
                sys.exit("The remote doesn't say which branch is its main one.")
            copy = f"refs/remotes/{name}/{found[1]}"
            # Only this one. The repo's own fetch settings could write over a local branch.
            only = ["--refmap=", "--no-tags", "--no-prune", "--no-write-fetch-head", "--recurse-submodules=no"]
            git("fetch", "-q", *only, "--", name, f"+refs/heads/{found[1]}:{copy}")
            return git("rev-parse", "--verify", f"{copy}^{{commit}}")
        return git("rev-parse", "HEAD")


def init(team: Team, setup: str | None, test: str | None) -> None:
    (team.dir / "roles").mkdir(parents=True, exist_ok=True)
    ignore = team.dir / ".gitignore"
    rules = ignore.read_text().splitlines() if ignore.exists() else []
    ignore.write_text("\n".join([*rules, *(x for x in ("runs/", "STOP", "stops.log") if x not in rules)]) + "\n")
    if setup:
        (team.dir / "setup").write_text(setup + "\n")
        print("saved   .team/setup, which runs in every new folder before the agent starts")
    allowed = f", Bash({test}), Bash({test} *)" if test else ""
    for name, (tools, text) in ROLES.items():
        path = team.dir / "roles" / f"{name}.md"
        if path.exists():
            print(f"kept    {path.relative_to(team.repo)}")
            continue
        path.write_text(f"---\ntools: {tools.format(test=allowed)}\n---\n\n{text}\n")
        print(f"created {path.relative_to(team.repo)}")
    if not test:
        print("\nAgents can't run your tests yet. Add the command to the tools line in builder.md and tester.md.")


def build_prompt(team: Team, role: str, task: str, before: dict[str, Any] | None, base: str) -> str:
    parts = [task]
    if before:  # the job and the starting point, not the builder's opinion of its own work
        parts.append(f"This is about work already on this branch. It was asked to: {before['task']}\nStart: {base}")
    last = [r for r in team.load() if r["role"] == role and r["status"] == "done" and r["notes"]]
    if last:
        newest = max(last, key=lambda r: (r["finished"], r["id"]))
        when = newest["finished"]
        parts.append(
            f"Your notes from your last run, written {when}. Check anything that may have changed:\n{newest['notes']}"
        )
    return "\n\n".join(parts)


def born(pid: int) -> str:
    """When a process started, or nothing if it's gone. A reused number has a different time."""
    env = {**ENV, "TZ": "UTC", "LC_ALL": "C"}  # the same text no matter which terminal asks
    done = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], env=env, check=False, capture_output=True, text=True)
    return done.stdout.strip()


def group_alive(group: int) -> bool:
    done = subprocess.run(["ps", "-axo", "pgid=,stat="], check=False, capture_output=True, text=True)
    if done.returncode:
        return True  # couldn't look, so don't say it's gone
    rows = [line.split() for line in done.stdout.splitlines()]
    return any(row[0] == str(group) and not row[1].startswith("Z") for row in rows if len(row) == 2)


def end(group: int) -> bool:
    """End an agent and everything it started. True only once they're really gone."""
    if not group_alive(group):
        return True
    for how, seconds in ((signal.SIGTERM, 5), (signal.SIGKILL, 3)):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(group, how)
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if not group_alive(group):
                return True
            time.sleep(0.1)
    return False


def work(team: Team, cmd: list[str], prompt: str, record: dict[str, Any], stops: int) -> tuple[str, dict[str, Any]]:
    """Run the agent, and end it if someone stops the team or closes this script."""

    def closed(*_: Any) -> None:
        raise KeyboardInterrupt

    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, closed)
    if not shutil.which(cmd[0]):
        return "failed", {"result": f"{cmd[0]} isn't installed"}
    if team.stop_file.exists() or team.stop_count() != stops:
        return "stopped", {}
    # The agent waits for a word from us, sent once its number is on disk. If we die first, it never starts.
    # A new folder has no installed packages, so your setup command goes first. A stop ends that too.
    path = team.dir / "setup"
    setup = path.read_text().strip() if path.exists() else ""
    if setup:
        print(f"Setting up: {setup}", flush=True)
    first = f'/bin/sh -c "$1" </dev/null >/dev/null || exit {SETUP_FAILED}'
    gate = ["/bin/sh", "-c", f'read -r go <&"$0" || exit 1; {first}; shift; exec "$@"']
    status, agent, started = "", None, False
    with tempfile.TemporaryFile("w+") as sent, tempfile.TemporaryFile("w+") as out:
        sent.write(prompt)
        sent.seek(0)
        ready, go = os.pipe()
        try:
            agent = subprocess.Popen(
                [*gate, str(ready), setup, *cmd],
                cwd=record["folder"],
                env=ENV,
                stdin=sent,
                stdout=out,
                start_new_session=True,
                pass_fds=(ready,),
            )
            record |= {"agent": agent.pid, "agent_born": born(agent.pid)}
            team.save(record)
            if team.stop_file.exists() or team.stop_count() != stops:
                status = "stopped"  # it came in while we were getting ready, so the agent never gets the word
            elif not record["agent_born"]:
                status = "failed"  # without that, a later stop couldn't tell this agent from another process
            else:
                started = True
                os.write(go, b"go\n")
            while agent.poll() is None and not status:
                status = "stopped" if team.stop_file.exists() or team.stop_count() != stops else ""
                time.sleep(0.2)
        except KeyboardInterrupt:
            status = "stopped"
        finally:
            os.close(ready)
            os.close(go)
        if agent:
            # Even after a normal finish, it may have left something running. One that never got the word ends itself.
            if started and not end(agent.pid):
                return "running", {"result": f"Couldn't end it. Its process group is {agent.pid}."}
            agent.wait()
        out.seek(0)
        try:
            answer = json.loads(out.read())
        except ValueError:
            answer = {}
    if not isinstance(answer, dict):
        answer = {}
    if agent and agent.returncode == SETUP_FAILED and not status:
        return "failed", {"result": "The setup command failed, so the agent didn't start."}
    if status == "failed":
        return status, {"result": "Couldn't look up the agent's process with ps, so it didn't start."}
    ok = agent and agent.returncode == 0 and answer.get("result") and not answer.get("is_error")
    return status or ("done" if ok else "failed"), answer


def changes(folder: Path, *extra: str) -> str:
    return git("status", "--porcelain", "--untracked-files=normal", *extra, cwd=folder)


def missing(path: Path) -> bool:
    """Only when it's really not there. If the disk can't say, it isn't missing."""
    try:
        path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False
    return False


def hidden(folder: Path) -> list[str]:
    """Files git was told not to check for changes. Status never mentions them, even when they have some."""
    # As bytes, because a file name doesn't have to be text.
    done = subprocess.run(["git", "ls-files", "-v", "-z"], cwd=folder, env=ENV, check=True, capture_output=True)
    rows = [os.fsdecode(row) for row in done.stdout.split(b"\0") if row]
    return [row[2:] for row in rows if (row[0].islower() or row[0] == "S") and not missing(folder / row[2:])]


def run(team: Team, role: str, task: str, source: str | None, budget: float) -> int:
    stops = team.stop_count()
    if team.stop_file.exists():
        sys.exit(f"The team is stopped: {team.stop_file.read_text().strip()}\nUse start to run agents again.")
    if not task.strip():
        sys.exit("Say what you want it to do.")
    tools, text = team.role(role)
    before = next((r for r in team.load() if r["id"] == source), None)
    if source and (not before or before["status"] != "done"):
        sys.exit(f"No run called {source} that finished its work. See status.")
    if before and Path(before["folder"]).exists() and changes(Path(before["folder"])):
        sys.exit(f"{source} left changes nobody committed in {before['folder']}. Commit them or throw them out first.")
    base = before["base"] if before else team.start_point()
    start = git("rev-parse", "--verify", f"{before['branch']}^{{commit}}") if before else base
    name = f"{role}-{time.strftime('%m%d-%H%M%S')}-{os.getpid()}"
    folder, branch = team.folders / name, f"team/{name}"
    prompt = build_prompt(team, role, task, before, base)
    git("worktree", "add", "-q", "-b", branch, str(folder), start)
    record: dict[str, Any] = {
        "id": name, "role": role, "task": task, "branch": branch, "base": base, "folder": str(folder), "pid": os.getpid(), "pid_born": born(os.getpid()),
        "status": "running", "started": time.strftime("%Y-%m-%d %H:%M:%S"), "finished": "", "notes": "",
    }  # fmt: skip
    team.save(record)
    print(f"{name} is working in {folder}", flush=True)

    names = ",".join(dict.fromkeys(t.split("(")[0] for t in tools))
    cmd = ["claude", "-p", "--output-format", "json", "--append-system-prompt", text, "--max-budget-usd", str(budget)]
    cmd += ["--permission-mode", "dontAsk", "--settings", settings(), "--tools", names]
    refused = ["git push *", "git merge *", "git pull *", "gh pr merge *"]
    cmd += ["--disallowedTools", *(f"Bash({c})" for c in refused), "--allowedTools", *tools]
    status, answer = work(team, cmd, prompt, record, stops)
    if status == "done" and git("branch", "--show-current", cwd=folder) != branch:
        status = "failed"
        answer["result"] = (
            f"It left its branch, so its commits aren't on {branch}. Look in {folder}.\n\n{answer['result']}"
        )
    record |= {
        "status": status,
        "finished": time.strftime("%Y-%m-%d %H:%M:%S"),
        "notes": str(answer.get("result") or ""),
        "commits": int(git("rev-list", "--count", f"{start}..{branch}", cwd=folder)),
        "uncommitted": bool(changes(folder)),
        "cost": answer.get("total_cost_usd"),
    }
    team.save(record)
    print(f"\n{record['notes']}\n\n{name}: {status}, {record['commits']} new commits on {branch}")
    if record["uncommitted"]:
        print(f"It left changes it didn't commit in {folder}")
    return 0 if status == "done" else 1


def lost(run: dict[str, Any]) -> bool:
    """It says running, but the script that was watching it is gone."""
    return run["status"] == "running" and born(run["pid"]) != run["pid_born"]


def stop(team: Team, why: str) -> int:
    team.stop_file.write_text(why + "\n")
    with team.stops.open("a") as log:
        log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {why}\n")
    print("No new agents can start.", flush=True)
    for r in team.load():
        if lost(r):
            if r.get("agent") and born(r["agent"]) == r["agent_born"] and not end(r["agent"]):
                continue
            if r.get("agent") and not born(r["agent"]) and group_alive(r["agent"]):
                print(f"{r['id']} is gone but left something running. End it yourself: process group {r['agent']}.")
                continue
            team.save(r | {"status": "stopped", "finished": time.strftime("%Y-%m-%d %H:%M:%S")})
    for _ in range(100):  # wait for the rest to end, so "stopped" means stopped
        left = [r["id"] for r in team.load() if r["status"] == "running"]
        if not left:
            print("Nothing is running.")
            return 0
        time.sleep(0.2)
    print(f"STILL RUNNING: {', '.join(left)}")
    return 1


def status(team: Team) -> None:
    print(f"STOPPED: {team.stop_file.read_text().strip()}" if team.stop_file.exists() else "Agents can run.")
    for r in team.load():
        state = "lost" if lost(r) else r["status"]
        here = "" if Path(r["folder"]).exists() else "  (folder removed)"
        print(f"{state:<8} {r['id']:<34} {r['task'].splitlines()[0][:60]}{here}")


def clean(team: Team, ignored: bool) -> None:
    """Only folders of finished runs, by their exact path. The branches stay."""
    for r in team.load():
        folder = Path(r["folder"])
        if not folder.exists():
            continue
        if r["status"] == "running":
            print(f"kept    {r['id']}: not finished")
        elif changes(folder):
            print(f"kept    {r['id']}: it has changes nobody committed")
        elif names := hidden(folder):
            files = ", ".join(ascii(name) for name in names[:5])
            print(f"kept    {r['id']}: git was told not to check {files}, so look there yourself first")
        elif git("branch", "--show-current", cwd=folder) != r["branch"]:
            print(f"kept    {r['id']}: it left its branch, so its commits may only be in {folder}")
        elif not ignored and (extra := changes(folder, "--ignored")):
            files = ", ".join(line[3:] for line in extra.splitlines()[:5])
            print(f"kept    {r['id']}: it has files git ignores ({files}). To remove those too, use clean --ignored")
        else:
            git("worktree", "remove", str(folder))
            print(f"removed {r['id']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a small team of Claude Code agents.")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("init", help="make the role files")
    p.add_argument("--setup", help="a command each new folder needs first, such as installing packages")
    p.add_argument("--test", help="the command that runs your tests")
    p = commands.add_parser("run", help="give one role a task")
    p.add_argument("role")
    p.add_argument("task")
    p.add_argument("--from", dest="source", metavar="RUN", help="start from the branch of a finished run")
    p.add_argument("--budget", type=float, default=5, help="stop at about this many dollars (default: 5)")
    commands.add_parser("status", help="what ran and what's running")
    p = commands.add_parser("stop", help="end running agents and block new ones")
    p.add_argument("why", nargs="?", default="no reason given")
    commands.add_parser("start", help="allow agents again")
    p = commands.add_parser("clean", help="remove the folders of finished runs")
    p.add_argument("--ignored", action="store_true", help="even if they hold files git ignores")
    args = parser.parse_args()

    if os.name == "nt":
        sys.exit("This needs macOS, Linux or WSL.")
    team = Team()
    if args.command == "init":
        init(team, args.setup, args.test)
        return 0
    if not team.dir.is_dir():
        sys.exit("No team here yet. Run init first.")
    if args.command == "run":
        return run(team, args.role, args.task, args.source, args.budget)
    if args.command == "stop":
        return stop(team, args.why)
    if args.command == "start":
        team.stop_file.unlink(missing_ok=True)
        print("Agents can run again.")
    elif args.command == "status":
        status(team)
    else:
        clean(team, args.ignored)
    return 0


if __name__ == "__main__":
    sys.exit(main())
