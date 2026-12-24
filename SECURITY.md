# Security

Found a problem? Please report it privately through [GitHub's security tab](https://github.com/sohailbhamani/agent-team-labs/security/advisories/new). Don't open a public issue.

Useful things to include: what you ran, what happened, and a small example that shows it.

These matter most:

- Auditing a repo runs its code, changes it, or reads files outside it
- A secret's value shows up anywhere in the output
- `prove.py` touches the original folder or a real remote
- `review.py` sends your code without asking, or sends something it didn't show you
- The audit says a gate is working when it does nothing

Fixes go into the latest version only.
