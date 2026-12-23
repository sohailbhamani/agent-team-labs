# Lab 0. Get your repo ready for agents

We run a team of AI agents that write code every day. In September we audited our own repos. These are personal projects, not an employer's, and there were 42 of them.

| | Repos that had it |
|---|---|
| Checks at commit | 23 of 42 |
| Checks at push | 7 of 42 |
| CI | 26 of 42 |

Vulnerability alerts were off on all of them. A scan found 283 known problems in our dependencies, and 122 were high or critical.

Agents were already working in those repos.

An agent writes code faster than you can read it. If the repo can't catch a bad change by itself, nobody will. Everything else in this series depends on this lab.

## Do it

In Claude Code:

```
/plugin install ai-ready --marketplace sohailbhamani/agent-team-labs
```

Then open your own repo and say:

> Audit this repo and make it ready for agents.

Claude checks every gate and tells you what's working, what only looks like it's working, and what's missing. Then it fixes them one pull request at a time. You review each one.

You need git and [uv](https://docs.astral.sh/uv/). [gitleaks](https://github.com/gitleaks/gitleaks) lets it scan your history, and a logged-in [GitHub CLI](https://cli.github.com/) lets it check your branch rules. The configs cover Python and JavaScript or TypeScript.

Only want the audit? It's [one script](../../plugins/ai-ready/skills/ai-ready/scripts/audit.py). It changes nothing and doesn't run your code.

## The gates

The earlier you catch something, the cheaper it is.

| Gate | What it stops |
|---|---|
| **Instructions** | An agent guessing. A short AGENTS.md says how to build and test, what's off limits, and what has fooled people before |
| **Commit**, seconds | Secrets, `.env` files, bad formatting, type errors, commits to main |
| **Push**, a minute or two | Secrets anywhere in the history, broken tests |
| **CI**, every pull request | The same checks again, plus a dependency audit. Build runs only if everything else passes |
| **Review** | A different model from the one that wrote the code, then a person |
| **Merge** | Red pull requests. Then keep watching main |
| **Every week** | Old dependencies. New releases wait 7 days. Dependabot's security fixes don't |

Hooks are for speed. CI is the real gate, because a hook can be skipped or never installed. But CI only counts if GitHub **requires** it. Otherwise a red pull request still merges.

## What looked fine and wasn't

Every one of these fooled us.

**The secret scan at push scanned nothing.** The standard gitleaks hook looks at staged files. When you push, nothing is staged. It passed every time. While testing this lab, we found it again in one of our own repos. [The fix](../../plugins/ai-ready/skills/ai-ready/configs/python/.pre-commit-config.yaml) is a second hook that scans the history.

**The fix had a hole too.** Our second hook was skipped when a push changed no files overall. Add a key, remove it in the next commit, push, and the key goes up with nothing scanned. It needs `always_run: true`. A reviewer caught this one while we were writing this page.

**The hooks were in the repo but not installed.** The config file is shared. The installed hooks are not. Every new copy of the repo needs `pre-commit install`, and that includes every copy an agent makes.

**Dependabot had quietly stopped.** It has a limit on open pull requests. Ours was 5, and we had 5 to 7 sitting there since June. It opened nothing new for months.

**Then it wasn't quiet.** When we cleared the way, 79 update pull requests landed in one day. We combined them into one tested pull request per repo, 22 in all.

**Main went red and nothing was broken.** Merging two pull requests in a row cancelled the first CI run on main. Cancel old runs on branches, never on main.

**The alert named the wrong version.** It told us to jump to a new major version. The real fix was a small update in the version we already had. Read the advisory first.

**A rule in the workflow didn't protect us from forks.** We had a line that skipped CI for pull requests from outside. But a fork runs its own copy of that file and can delete the line. The real control is in GitHub's settings.

## Prove it

A gate you haven't seen stop something is a guess. The skill makes a throwaway copy of your repo whose only remote is a folder on your machine. It plants a fake secret, a `.env` and a failing test, and shows you what got caught.

It runs your repo's own hooks and tests, with your access and your network. Only use it on code you trust.

For CI, open a small pull request with a failing test. If you can merge it, you don't have a gate.

## Know the limits

- **Private repo on GitHub's free plan?** You can't protect main. Hooks and CI are all you have, and nothing forces them. That's most of our repos. We merge only on green because we agreed to.
- **An admin can switch any of this off.** It protects you from mistakes and from agents, not from the owner.
- **Trick instructions can hide in code.** The skill is told to ignore them. That lowers the risk. It doesn't remove it.
- **The audit reads your config files.** It can be wrong, so Claude is told to confirm what it finds. When it can't tell, it says "check this".
- **Your code goes to Claude,** the same as any Claude Code session. The scan prints file names and line numbers, never the secret.

## Copy the configs

- [Python](../../plugins/ai-ready/skills/ai-ready/configs/python)
- [JavaScript and TypeScript](../../plugins/ai-ready/skills/ai-ready/configs/typescript)
- [AGENTS.md](../../plugins/ai-ready/skills/ai-ready/configs/AGENTS.md)

Next is Lab 1. Agents find a vulnerability, fix it, and a different agent reviews it.
