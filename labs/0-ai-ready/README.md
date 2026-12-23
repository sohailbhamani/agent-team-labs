# Lab 0. Get your repo ready for agents

In September I audited every repo I own. These are my personal projects, not an employer's, and there are 42 of them.

| | Repos that had it |
|---|---|
| Checks at commit | 23 of 42 |
| Checks at push | 7 of 42 |
| CI | 26 of 42 |

GitHub's vulnerability alerts were switched off on all of them. When I scanned the dependencies I found 283 known problems, and 122 of those were rated high or critical. My agents had been writing code in those repos the whole time.

An agent writes code faster than I can read it, so the repo has to be able to catch a bad change without me. I had been building on top of repos that could not do that. This lab is how I fixed it, and every other lab depends on it.

## Run it on your repo

Install the plugin in Claude Code.

```
/plugin install ai-ready --marketplace sohailbhamani/agent-team-labs
```

Then open your repo and ask for what you want.

> Audit this repo and make it ready for agents.

Claude goes through every gate and tells you which ones work, which ones only look like they work, and which ones are missing. Once you agree to a plan, it fixes them one pull request at a time.

You need git and [uv](https://docs.astral.sh/uv/). If you also have [gitleaks](https://github.com/gitleaks/gitleaks) it can scan your history for leaked keys, and if the [GitHub CLI](https://cli.github.com/) is logged in it can check your branch rules. The configs cover Python, JavaScript and TypeScript.

If you only want the audit, it is [a single script](../../plugins/ai-ready/skills/ai-ready/scripts/audit.py) that changes nothing and never runs your code.

## The gates

A bad change is cheapest to stop at the first gate it reaches.

| Gate | What it stops |
|---|---|
| **Instructions** | An agent guessing. A short AGENTS.md says how to build and test, what's off limits, and what has fooled people before |
| **Commit**, seconds | Secrets, `.env` files, bad formatting, type errors, commits to main |
| **Push**, a minute or two | Secrets anywhere in the history, broken tests |
| **CI**, every pull request | The same checks again, plus a dependency audit. Build runs only if everything else passes |
| **Review** | Mistakes the author can't see. A different model reads it, then a person |
| **Merge** | Red pull requests |
| **Every week** | Old dependencies. New releases wait 7 days. Dependabot's security fixes don't |

The hooks at commit and push are there to give you a fast answer. CI is the gate that counts, because anyone can skip a hook or never install it. Even CI only counts when GitHub is set to require it, and without that setting a red pull request still merges.

## What looked fine and wasn't

Every one of these fooled me.

**The secret scan at push scanned nothing.** The standard gitleaks hook looks at staged files, and by the time you push nothing is staged. Mine passed every time. I was testing this lab when I found the same mistake again in another repo of mine. [The fix](../../plugins/ai-ready/skills/ai-ready/configs/python/.pre-commit-config.yaml) is a second hook that reads the history.

**The fix had a hole in it too.** That second hook gets skipped when a push changes no files overall. If you add a key, remove it in the next commit and then push, the key goes up and nothing looks at it. The hook needs `always_run: true`, and I only know that because a reviewer caught it while I was putting this page together.

**There was a second hole.** By default the scan skips merge commits, so a key added while resolving a merge is never read. A fresh Claude found that one when I pointed it at a test repo with nothing but this plugin. Both fixes are in the configs now.

**The hooks were in the repo and not installed.** Git shares the config file but not the hooks themselves. Every new copy needs `pre-commit install`, and that includes every copy an agent makes for itself.

**Dependabot had stopped and never said so.** It will only keep so many pull requests open at once. My limit was 5, and most of my repos had 5 to 7 old ones sitting there since June, so nothing new had been opened for months.

**Clearing the backlog made a bigger one.** Once those were out of the way, 79 update pull requests landed in a single day. I had them combined into one tested pull request per repo, which brought it down to 22.

**Main was red and nothing was broken.** When two pull requests merged back to back, the second CI run cancelled the first one. Cancelling old runs makes sense on a branch and never on main.

**The alert named the wrong version.** An alert went out telling my agents to jump a full major version. One of them read the advisory and found the real fix was a small update to the version I already had.

**A line in the workflow was not protecting me from forks.** I had a condition that skipped CI for outside pull requests. A fork runs its own copy of that file, so it can delete the condition. The control that works is in GitHub's settings.

## Prove it

I don't trust a gate until I have watched it stop something. The skill makes a throwaway copy of your repo whose only remote is a folder on your machine, plants a fake secret, a `.env` and a failing test in it, and shows you which ones got caught.

It runs your repo's own hooks and tests with your access and your network, so only use it on code you trust.

For CI, open a small pull request with a failing test in it. If GitHub lets you merge it, you don't have a gate yet.

## Know the limits

- **A private repo on GitHub's free plan can't protect main.** Most of mine are in that position. Hooks and CI still help, but nothing forces anyone to wait for them. I merge on green because I decided to, not because GitHub makes me.
- **An admin can switch all of this off.** It protects you from mistakes and from agents. It can't protect a repo from its owner.
- **Instructions can be hidden in code.** The skill is told to ignore them, which lowers the risk and does not remove it.
- **The audit can be wrong.** It reads your config files, so Claude is told to confirm what it finds. When it can't tell, it says "check this".
- **Your code goes to Claude,** the same as it does in any Claude Code session. The scan prints file names and line numbers and never the secret itself.

## Copy the configs

- [Python](../../plugins/ai-ready/skills/ai-ready/configs/python)
- [JavaScript and TypeScript](../../plugins/ai-ready/skills/ai-ready/configs/typescript)
- [AGENTS.md](../../plugins/ai-ready/skills/ai-ready/configs/AGENTS.md)

Lab 1 comes next. In that one, agents find a vulnerability and fix it, and a different agent reviews the work.
