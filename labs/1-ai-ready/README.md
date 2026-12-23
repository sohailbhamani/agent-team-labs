# Lab 1. Get your repo ready for agents

https://github.com/user-attachments/assets/0605d020-1dfb-417f-9b9f-d5074c55e393

Back in September I went through all 42 of my own repos to see what was checking the code. These are personal projects and none of it is from work.

| | Repos that had it |
|---|---|
| Checks at commit | 23 of 42 |
| Checks at push | 7 of 42 |
| CI | 26 of 42 |

Dependabot alerts were off on every one of them. A dependency scan turned up 283 known vulnerabilities, 122 of them high or critical, and I had agents writing code in these repos the whole time.

I can't review code as fast as agents write it. The checks have to live in the repo, and in a lot of mine they didn't. This is the setup I landed on, packaged as a Claude Code plugin so you can run it on yours. I am still rolling it out to the rest of mine.

## Run it

Install the plugin in Claude Code.

```
/plugin install ai-ready --marketplace sohailbhamani/agent-team-labs
```

Then open a repo and ask for it.

> Audit this repo and make it ready for agents.

It audits first and shows you what it found. The useful part is usually a check you already have that turns out to do nothing. You approve a plan before it changes anything, and each fix comes back as its own pull request.

You will need git and [uv](https://docs.astral.sh/uv/). With [gitleaks](https://github.com/gitleaks/gitleaks) installed it can look through your history for keys, and with the [GitHub CLI](https://cli.github.com/) logged in it can read your branch protection settings. There are configs for Python and for JavaScript and TypeScript, since that is what my repos are written in.

### Without the plugin

The audit is [one Python script](../../plugins/ai-ready/skills/ai-ready/scripts/audit.py) and you can run it by itself from inside your repo. It reads files and doesn't run your code.

```
uv run https://raw.githubusercontent.com/sohailbhamani/agent-team-labs/main/plugins/ai-ready/skills/ai-ready/scripts/audit.py .
```

You get the same list of problems. The plugin is what fixes them.

## The gates

| Gate | What it stops |
|---|---|
| **Instructions** | An agent guessing. A short AGENTS.md says how to build and test, what's off limits, and what has fooled people before |
| **Commit**, seconds | Secrets, `.env` files, bad formatting, type errors, commits to main |
| **Push**, a minute or two | Secrets anywhere in the history, broken tests |
| **CI**, every pull request | The same checks again, plus a dependency audit. Build runs only if everything else passes |
| **Review** | Mistakes the author can't see. A different model reads it, then a person |
| **Merge** | Red pull requests |
| **Every week** | Old dependencies. New releases wait 7 days. Dependabot's security fixes don't |

The commit and push hooks are mostly there for speed. Anyone can skip them with `--no-verify`, and a fresh clone doesn't have them until somebody installs them, so CI runs the same checks again. You also have to tell GitHub that CI is required. If you don't, the merge button still works on a red pull request.

## What I got wrong

### Secret scanning

I had gitleaks running on push and it always passed. The stock hook only looks at staged files, and by the time you push there is nothing staged, so it was scanning nothing. While I was building this lab the audit found the same setup in another one of my repos.

The fix is a second hook that scans the whole history, and I got that wrong too. Pre-commit skips a hook when a push has no changed files overall, so you can commit a key, delete it in the next commit, push both, and the scan never runs. Setting `always_run: true` takes care of that. Then it turned out gitleaks skips merge commits unless you pass it `-m`. The [config](../../plugins/ai-ready/skills/ai-ready/configs/python/.pre-commit-config.yaml) has both.

### Hooks nobody installed

The pre-commit config is in the repo, but the hooks themselves sit in `.git` and don't get cloned. An agent that clones its own copy to work in has no hooks at all until something runs `pre-commit install`.

### Dependabot

Dependabot stops opening version updates once too many are already open. Security fixes have a separate limit. Mine was set to 5, and most of the repos had 5 to 7 sitting there from around June, so it had gone quiet months earlier. I cleared them out and the next batch was 79 pull requests in one day. The agents rolled those into 22, one per repo, and tested and merged them that way.

I would also read the advisory before taking the version somebody hands you. For a cross-spawn vulnerability my agents were told to go to 8.0.0, a new major version. One of them looked it up and the fix had landed in 7.1.0.

### CI

I kept getting failure emails about main when nothing was broken. Two pull requests had merged close together and the second run cancelled the first. I still cancel old runs on branches, just not on main.

I also had a condition in a workflow that was supposed to keep pull requests from forks off my own runners. A pull request can change the workflow that checks it, so anybody could have deleted that line. On a private repo you can turn off workflows from forks in the settings, and I would keep your own runners away from public repos completely.

## Test the gates

The plugin has a script that tries to get bad changes through. It clones your repo into a temp folder with a local remote, commits a fake key, a `.env` and a failing test, and tells you what got stopped. Your real hooks and tests run when it does this, with your access and your network, so don't use it on a repo you don't trust.

CI needs an actual pull request. Open one with a test that fails and see if GitHub will let you merge it.

## Before you rely on it

GitHub's free plan has no branch protection on private repos, and that covers most of mine. On those I just don't merge until CI is green. On my own repos I can also change the rules whenever I like, so they mostly protect me from mistakes and from my agents.

The audit reads config files and it will get some things wrong. Claude is told to go look before it reports a problem, and anything it can't work out comes back as "check this".

Prompt injection is still a risk. The skill tells Claude to ignore instructions it finds in your code, which helps, but I wouldn't count on it.

Your code goes to Claude the way it would in any session. If the scan finds a key you get the file and line number without the value.

## Copy the configs

- [Python](../../plugins/ai-ready/skills/ai-ready/configs/python)
- [JavaScript and TypeScript](../../plugins/ai-ready/skills/ai-ready/configs/typescript)
- [AGENTS.md](../../plugins/ai-ready/skills/ai-ready/configs/AGENTS.md)

Lab 2 is next. Agents find a vulnerability and fix it, and a different agent reviews the fix.
