# Agent Team Labs

Hands-on labs for working with AI agents on real code. Lab 1 is a Claude Code plugin that audits a repo and makes it ready for agents. Lab 2 is one that gets a second agent to check a change.

## Commands
- Install: `uv sync && uvx pre-commit install`
- Test: `uv run pytest`
- Check everything before a pull request: `uvx pre-commit run --all-files`

## Where things are
- `plugins/ai-ready/skills/ai-ready/`: the skill, its two scripts and the configs people copy
- `plugins/second-agent/`: the Lab 2 skill, its reviewer agent and `review.py`, which sends a diff to other models
- `labs/`: the guides
- `tests/test_review_findings.py`: one test per bug a reviewer reproduced. Never delete one to get to green

## Rules
- Never commit to main. Open a pull request.
- Never skip hooks (`--no-verify`) or switch off a check to get to green.
- `audit.py` must not change the repo it audits, run its code, or print a secret.
- `review.py` must not send anything without a yes, or print the API key. Its tests use fake responses, because a real run costs credit.
- Ask before adding a dependency, or changing `.github/`, hooks or scanner settings.

## Traps
- Installing a tool in CI is not running it. The audit has to tell them apart.
- `prove.py` needs a new branch name for each check. Reuse one and git refuses the push, which looks like a gate working.
- Anything in `configs/` gets copied into other people's repos. Test it with the real tools, not only the audit.
