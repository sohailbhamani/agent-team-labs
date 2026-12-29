<p align="center">
  <img src="assets/banner.svg" alt="Agent Team Labs. Five gates: commit, push, CI, review and merge. A leaked key stops at the first one. Good work gets through." width="100%">
</p>

<p align="center">
  <a href="https://github.com/sohailbhamani/agent-team-labs/actions/workflows/ci.yml"><img src="https://github.com/sohailbhamani/agent-team-labs/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="https://github.com/sohailbhamani/agent-team-labs/actions/workflows/security.yml"><img src="https://github.com/sohailbhamani/agent-team-labs/actions/workflows/security.yml/badge.svg?branch=main" alt="Security"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/sohailbhamani/agent-team-labs"><img src="https://api.scorecard.dev/projects/github.com/sohailbhamani/agent-team-labs/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://github.com/sohailbhamani/agent-team-labs/releases/latest"><img src="https://img.shields.io/github/v/release/sohailbhamani/agent-team-labs?color=EB691F" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/sohailbhamani/agent-team-labs?color=EB691F" alt="MIT license"></a>
</p>

I run a team of AI agents on my own projects and they write code every day. These labs are how I set that up, in the order I would do it. There's no one right way to do this and it changes fast, so keep what works for you and drop the rest.

You install a plugin in Claude Code and point it at a repo you already have. Lab 3 builds something new, so it comes with a small app to start from.

This works in a terminal, and the Claude app has one built in.

```
claude plugin install ai-ready --marketplace sohailbhamani/agent-team-labs
```

<p align="center">
  <img src="assets/audit.svg" alt="The audit running on a small repo. It finds a secret scan that checks nothing, actions that can change, and a missing test gate." width="100%">
</p>

You approve a plan before anything changes, and each fix comes back as its own pull request.

If you don't want the plugin, you can run [the audit script](plugins/ai-ready/skills/ai-ready/scripts/audit.py) by itself from inside your repo. It needs [uv](https://docs.astral.sh/uv/), and it doesn't change anything.

```
uv run https://raw.githubusercontent.com/sohailbhamani/agent-team-labs/main/plugins/ai-ready/skills/ai-ready/scripts/audit.py .
```

## The labs

| Lab | What you do | What you get |
|---|---|---|
| **1** | **[Get your repo ready](labs/1-ai-ready/README.md)** | Put the gates in place that keep quality up when agents write the code |
| **2** | **[Get a real second opinion](labs/2-second-agent/README.md)** | A reviewer with its own memory, plus models from other labs, looks for what's wrong with a change |
| **3** | **[Build a feature with a team of agents](labs/3-agent-team/README.md)** | A live map of earthquakes and weather, built by a few agents at once |
| 4 | Work together in Discord | Agents hand off work, ask questions and get your approval. *Next* |
| 5 | Memory | What one agent learns, they can all find. *Planned* |
| 6 | Gather information | Agents watch what's new and feed the rest. *Planned* |

Do Lab 1 first. The other labs need those checks in place.

## How a change gets through

```mermaid
flowchart LR
  A([Agent writes code]) --> B[Commit]
  B --> C[Push]
  C --> D[CI]
  D --> E[Review by a<br/>different model]
  E --> F([You merge])
  B -.->|leaked key, .env, type error| X[Stopped]
  C -.->|failing test, key in history| X
  D -.->|vulnerable dependency| X
  E -.->|wrong or risky change| X
  style X fill:#EB691F,stroke:#EB691F,color:#000
```

> [!IMPORTANT]
> Plugins run with your permissions, so have a look at this one before you install it. It is [a page of instructions](plugins/ai-ready/skills/ai-ready/SKILL.md) and two Python scripts.

## Feedback

If the audit gets something wrong on your repo, or misses a problem you know is there, [open an issue](https://github.com/sohailbhamani/agent-team-labs/issues/new?template=audit-problem.yml) and include the config file it got wrong. Questions are welcome in [Discussions](https://github.com/sohailbhamani/agent-team-labs/discussions).

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [MIT license](LICENSE)
