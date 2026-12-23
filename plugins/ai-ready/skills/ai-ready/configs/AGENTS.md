# <Project name>

<One sentence: what this does and who uses it.>

## Commands
- Install: `<install command>`
- Test: `<test command>`
- Check everything before a pull request: `uvx pre-commit run --all-files`

## Where things are
- `<path>`: <the real entry point>
- `<path>`: old, don't add to it

## Rules
- Never commit to main. Open a pull request.
- Never skip hooks (`--no-verify`) or switch off a check to get to green.
- Never read or commit `.env`. Use `.env.example` for names only.
- Ask before adding a new dependency.
- Ask before changing `.github/`, hooks or scanner settings.

## Traps
- <Something that has fooled people here, and what to do instead.>
