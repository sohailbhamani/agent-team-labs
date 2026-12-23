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

How we work with a team of AI agents on real code, one step at a time. It all comes from a year of running one, including what broke.

You don't follow along on a toy app. Install this in Claude Code, open your own repo, and ask:

```
/plugin install ai-ready --marketplace sohailbhamani/agent-team-labs
```

<p align="center">
  <img src="assets/audit.svg" alt="The audit running on a small repo. It finds a secret scan that checks nothing, actions that can change, and a missing test gate." width="100%">
</p>

Then it fixes what it found, one pull request at a time. You review each one.

## The labs

| Lab | What you do | What you get |
|---|---|---|
| **0** | **[Get your repo ready](labs/0-ai-ready/README.md)** | Put the gates in place that keep quality up when agents write the code |
| 1 | Find, fix, review | Agents find a vulnerability and fix it. A different agent reviews. *Next* |
| 2 | Build features | Two kinds of agent farm, and when to use each. *Planned* |
| 3 | Work together in Discord | Agents hand off work, ask questions and get your approval. *Planned* |
| 4 | Memory | What one agent learns, they can all find. *Planned* |
| 5 | Gather information | Agents watch what's new and feed the rest. *Planned* |

Start with Lab 0. Without it, the others are a shot in the dark.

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
> A plugin gives Claude instructions that run with your permissions, so read it first. This one is [one page of instructions](plugins/ai-ready/skills/ai-ready/SKILL.md) and two Python scripts. It has no hooks and no servers.

## Has a gate ever fooled you?

[Tell us about it.](https://github.com/sohailbhamani/agent-team-labs/issues/new?template=looked-fine.yml) If it looked fine and wasn't, we want the audit to catch it.

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Discussions](https://github.com/sohailbhamani/agent-team-labs/discussions) · [MIT license](LICENSE)
