# Lab 1. Get your repo ready for agents

https://github.com/user-attachments/assets/0605d020-1dfb-417f-9b9f-d5074c55e393

Back in September 2026 I went through all 42 of my own repos to see what was checking the code. These are personal projects and none of it is from work.

| | Repos that had it |
|---|---|
| Checks at commit | 23 of 42 |
| Checks at push | 7 of 42 |
| CI | 26 of 42 |

Dependabot alerts were off on every one of them. A dependency scan turned up 283 known vulnerabilities, 122 of them high or critical, and I had agents writing code in these repos the whole time.

I can't review code as fast as agents write it, so the checks have to live in the repo. In this lab you set those checks up on a repo you already have. You'll learn how to

- stop leaked keys and broken code before they get committed or pushed
- run the same checks again on every pull request, where nobody can skip them
- keep agents from installing a package that came out five minutes ago
- write the one file that tells an agent how your repo works
- test your checks, because some of mine weren't doing anything

## Run it

You can do this lab in the Claude app or in the terminal. Start by installing the plugin.

```
claude plugin install ai-ready --marketplace sohailbhamani/agent-team-labs
```

Run it in a terminal. The Claude app has one built in, in the Code tab. If it can't find `claude`, [install it for the terminal](https://code.claude.com/docs/en/quickstart) first, because the app has its own copy that the terminal doesn't see. Then start a new session so Claude picks up the plugin.

If you don't want the plugin, you can run [the audit script](../../plugins/ai-ready/skills/ai-ready/scripts/audit.py) by itself from inside your repo. You get the same list of problems, but the plugin is what fixes them.

```
uv run https://raw.githubusercontent.com/sohailbhamani/agent-team-labs/main/plugins/ai-ready/skills/ai-ready/scripts/audit.py .
```

With the plugin, open a repo and ask for it.

> Audit this repo and make it ready for agents.

It shows you what it found before it changes anything. The useful part is usually a check you already have that turns out to do nothing. You approve a plan, and each fix comes back as its own pull request.

![The audit running on a small repo. It finds a secret scan that checks nothing, hooks that aren't installed and tests that don't run at push.](../../assets/audit.svg)

You will need git and [uv](https://docs.astral.sh/uv/). With [gitleaks](https://github.com/gitleaks/gitleaks) installed it can look through your history for keys, and with the [GitHub CLI](https://cli.github.com/) logged in it can read your branch protection settings. There are configs for Python and for JavaScript and TypeScript, since that is what my repos are written in.

The rest of this page goes through each check, the file it lives in and what I got wrong with it. The examples are from the Python setup.

![Three checks between an agent and main. Commit takes a few seconds and stops keys, .env files, bad formatting and type errors. Push takes a minute or two and runs the tests and a scan of the whole history for keys. A pull request runs all of it again on GitHub, looks for unsafe packages, and nobody can skip it.](../../assets/lab1-checks.svg)

## Check every commit

The first check runs on your machine every time you or an agent commits. It takes a few seconds and stops keys, `.env` files, bad formatting, type errors and anything going straight to main.

It all lives in a file called `.pre-commit-config.yaml` at the top of your repo. This is a small part of mine.

```yaml
- repo: https://github.com/pre-commit/pre-commit-hooks
  rev: 3e8a8703264a2f4a69428a0aa4dcb512790b2c8c # v6.0.0
  hooks:
    - id: no-commit-to-branch
      args: [--branch, main]
    - id: detect-private-key
```

Each `id` is one check. The long number after `rev` is the exact version of the tool, so it can't change under you.

The file does nothing until you turn it on. Run this once in your repo.

```
uvx pre-commit install
```

That part got me. The file is in the repo, but the hooks it turns on sit in `.git` and don't get cloned. An agent that clones its own copy to work in has no checks at all until something runs that command, so put it in your setup steps.

## Check every push

The next one runs when you push. It takes a minute or two, so this is where the tests go, along with a scan of your whole history for keys. It's in the same file.

```yaml
- id: gitleaks
  alias: gitleaks-history
  name: gitleaks (full history)
  entry: gitleaks git --redact --verbose --log-opts="--all -m" .
  always_run: true
  stages: [pre-push]
```

I had gitleaks running on push and it always passed. The stock hook only looks at staged files, and by the time you push there is nothing staged, so it was scanning nothing. While I was building this lab the audit found the same setup in another one of my repos.

The `entry` line fixes that by scanning the history. `always_run` is there because pre-commit skips a hook when a push has no changed files overall. You could commit a key, delete it in the next commit, push both, and the scan would never run. The `-m` is there because gitleaks skips merge commits without it.

## Check every pull request

Anyone can skip the first two with `--no-verify`, and that includes an agent. CI runs the same checks on GitHub, where they can't. It also looks for packages with known vulnerabilities.

This one is `.github/workflows/ci.yml`. The part to look at is the last job.

```yaml
all-green:
  if: always()
  needs: [hooks, secrets, tests, dependencies, build]
```

It only passes if every other job did, so it's the only one you have to tell GitHub about. If you skip that, the merge button still works on a red pull request.

In your repo go to Settings, then Rules, then Rulesets, and add a branch ruleset for main. Turn on these three.

- Require a pull request before merging
- Require status checks to pass, and add `all-green`
- Block force pushes

I got two things wrong here. I kept getting failure emails about main when nothing was broken, because two pull requests had merged close together and the second run cancelled the first. I still cancel old runs on branches, just not on main.

I also had a condition in a workflow that was supposed to keep pull requests from forks off my own runners. A pull request can change the workflow that checks it, so anybody could have deleted that line. On a private repo you can turn off workflows from forks in the settings, and I would keep your own runners away from public repos completely.

## Slow down new packages

Agents install packages without thinking much about it, and a bad release often gets caught in the first few days. I make everything new wait a week.

For Python that's one line in a file called `uv.toml`.

```toml
exclude-newer = "7 days"
```

The JavaScript version goes in [`.npmrc`](../../plugins/ai-ready/skills/ai-ready/configs/typescript/.npmrc).

Dependabot handles the updates after that. It opens a pull request each week for whatever is out of date, and it uses `.github/dependabot.yml`.

```yaml
schedule:
  interval: weekly
cooldown:
  default-days: 7
open-pull-requests-limit: 5
```

The `cooldown` is the same one week wait. Security fixes don't wait for it.

Watch that last line. Dependabot stops opening version updates once that many are already open. Most of my repos had 5 to 7 sitting there from around June, so it had gone quiet months earlier. I cleared them out and the next batch was 79 pull requests in one day. The agents rolled those into 22, one per repo, and tested and merged them that way.

I would also read the advisory before taking the version somebody hands you. For a cross-spawn vulnerability my agents were told to go to 8.0.0, a new major version. One of them looked it up and the fix had landed in 7.1.0.

## Tell agents how the repo works

An agent that doesn't know how to run your tests will guess. `AGENTS.md` is a plain text file at the top of your repo that tells it, and Claude Code reads it at the start of every session if you don't have a `CLAUDE.md`. If you do have one, put the same things in it.

This is part of [the one for this repo](../../AGENTS.md).

```
## Commands
- Install: `uv sync && uvx pre-commit install`
- Test: `uv run pytest`

## Rules
- Never commit to main. Open a pull request.
- Never skip hooks (`--no-verify`) or switch off a check to get to green.

## Traps
- Installing a tool in CI is not running it. The audit has to tell them apart.
```

Keep it short and only put in what an agent can't work out from the code. The traps are the most useful part. When something fools an agent, write it down there so it doesn't fool the next one.

## Test your checks

A check can be green and still not be doing anything. My gitleaks one was. This script tries to get bad changes through and tells you what got stopped.

```
uv run https://raw.githubusercontent.com/sohailbhamani/agent-team-labs/main/plugins/ai-ready/skills/ai-ready/scripts/prove.py .
```

This is what it says about this repo.

```
stopped      a secret, at commit
stopped      a secret, at push (commit check skipped)
stopped      a .env file, at commit
stopped      a failing test, at push
stopped      a commit straight to main
```

If any of yours say `NOT STOPPED`, that check isn't doing anything. The plugin runs this for you after each fix.

It works in a temp copy of your repo with a fake key, and nothing gets pushed anywhere real. Your own hooks and tests do run, with your access and your network, so don't use it on a repo you don't trust.

CI needs an actual pull request. Open one with a test that fails and see if GitHub will let you merge it.

## Before you rely on it

GitHub's free plan has no branch protection on private repos, and that covers most of mine. On those I just don't merge until CI is green. On my own repos I can also change the rules whenever I like, so they mostly protect me from mistakes and from my agents.

The audit reads config files and it will get some things wrong. Claude is told to go look before it reports a problem, and anything it can't work out comes back as "check this".

Prompt injection is still a risk. The skill tells Claude to ignore instructions it finds in your code, which helps, but I wouldn't count on it.

Your code goes to Claude the way it would in any session. If the scan finds a key you get the file and line number without the value.

## Copy the configs

If you'd rather set this up by hand, these are the full files.

- [Python](../../plugins/ai-ready/skills/ai-ready/configs/python)
- [JavaScript and TypeScript](../../plugins/ai-ready/skills/ai-ready/configs/typescript)
- [AGENTS.md](../../plugins/ai-ready/skills/ai-ready/configs/AGENTS.md)

None of this catches a change that passes every check and is still wrong. [Lab 2](../2-second-agent/README.md) gets a second agent to look for those.
