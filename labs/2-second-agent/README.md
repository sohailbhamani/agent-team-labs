# Lab 2. Get a real second opinion

https://github.com/user-attachments/assets/df54d5b6-bb1d-4c99-8b0d-d79af7519a75

After one of my agents fixed a security problem by updating a package, every check passed and it looked done. It turned out the update had broken something else in the project, and none of my checks noticed.

A second agent caught it, but that only started working for me once I stopped running multiple agents off one shared memory. They all knew the same things, so they all missed the same things.

In this lab you set up a reviewer whose only job is to find what's wrong with a change before you merge it. You'll learn how to

- give it its own memory, so it doesn't start out agreeing with the agent that wrote the code
- hand it a change without telling it what to think
- run a cross-model review, where a model from a different lab checks the work
- pick which changes are worth the extra review

Do [Lab 1](../1-ai-ready/README.md) first. This one is for the mistakes those checks let through.

## Run it

You can do this lab in the Claude app or in the terminal. Start by installing the plugin.

```
claude plugin install second-agent --marketplace sohailbhamani/agent-team-labs
```

Run it in a terminal. The Claude app has one built in, in the Code tab. If it can't find `claude`, [install it for the terminal](https://code.claude.com/docs/en/quickstart) first, because the app has its own copy that the terminal doesn't see. Then start a new session so Claude picks up the plugin.

If you don't want the plugin, you can run [the review script](../../plugins/second-agent/skills/second-agent/scripts/review.py) by itself from the branch you want checked. It needs [uv](https://docs.astral.sh/uv/) and an [OpenRouter](https://openrouter.ai) key in `OPENROUTER_API_KEY`.

```
uv run https://raw.githubusercontent.com/sohailbhamani/agent-team-labs/main/plugins/second-agent/skills/second-agent/scripts/review.py --problem "What the change is meant to fix"
```

With the plugin, open a repo and ask for it.

> Find a vulnerability in this repo, fix it, and get a second agent to check the fix.

The plugin lists what it found and you pick one. It asks before it pushes, opens a pull request or merges. If you already have a branch you want checked, you can skip the first part.

> Get a second agent to review this branch.

## Give it its own memory

The reviewer is a separate agent that Claude Code starts for you. It doesn't see the conversation you've been having, which is what you want, but it still loads your CLAUDE.md and everything Claude has saved to memory about the project. If one of those notes says the change is fine, your reviewer has already read it.

If you installed the plugin, this is already handled. If you're making your own, every agent in Claude Code is a text file in your repo's `.claude/agents/` folder. The reviewer's would be `.claude/agents/reviewer.md`. Settings go at the top between the two `---` lines, and what you want the agent to do goes below them.

```
---
name: reviewer
description: Reviews a change it did not write
tools: Read, Grep, Glob, Bash
omitClaudeMd: true
memory: user
---

Your instructions for the reviewer go here.
```

The last two settings are the ones that matter here. `omitClaudeMd: true` leaves out your CLAUDE.md and Claude's saved notes. `memory: user` gives the reviewer a memory of its own, where it keeps what it learns from one review to the next.

[My reviewer file](../../plugins/second-agent/agents/reviewer.md) is about a page long, and you can copy it into that folder as is.

## Don't tell it what to think

My reviewer gets the branch, the branch it's merging into, and one sentence on what was supposed to be fixed. I leave out how it was fixed and what was tested, because a reviewer that hears why something is safe tends to go along with it. If the change doesn't make sense without an explanation, that belongs in the code or the pull request anyway.

![What the reviewer gets: the branch, the branch it is merging into, one sentence on what was meant to be fixed, and its own memory. What it doesn't get: your conversation, your CLAUDE.md, Claude's saved notes, how it was fixed and what was tested.](../../assets/lab2-reviewer.svg)

## Ask it to break something

If all you say is "review this", you mostly get your own change described back to you. I ask it to find what the change broke, and I tell it where to look.

- Run the new test against the old code. It should fail there.
- Look for the same bug in the rest of the repo.
- Find whatever else uses the code that changed and try it the way they use it.
- See if any tests were deleted or loosened to get a pass.
- Use the versions CI uses, since a newer one on your machine can hide a problem.

Trying the other code is how my second agent found the broken package. My build never touched that part, so it had nothing to fail on.

I also ask for the command and the output with every finding. That way I can run it myself.

## Run a cross-model review

A cross-model review is when a model from a different lab checks the work. You'll also hear it called an adversarial review, because the reviewer is there to poke holes in it. I do this all the time. Claude writes something and GPT reviews it, or the other way around, and they catch different things. On one update, GPT found an outdated lockfile and Claude found a conflict with another package.

I use a script for this. It sends the same change to a few models at once through OpenRouter, and each one comes back with its own list of problems. One key gets you all of them.

![One change goes to three models from different labs, GPT, Gemini and DeepSeek. Each comes back with its own list of problems. Two of them found the same problem, so look at that one first.](../../assets/lab2-cross-model.svg)

Run this from the branch you want checked. Put what the change is meant to fix in the quotes, and change the model names if you want different ones.

```
uv run https://raw.githubusercontent.com/sohailbhamani/agent-team-labs/main/plugins/second-agent/skills/second-agent/scripts/review.py \
  --problem "What the change is meant to fix" \
  --models openai/gpt-6.2-sol,google/gemini-4-hydrogen,deepseek/deepseek-v4-pro-0813
```

If two of them find the same problem, look at that one first. They only read the diff and can't run anything, so some of what they send back will be wrong. The separate agent is the one that runs the code.

Your code goes to OpenRouter and to whoever hosts each model, and every run uses your credit. The script lists the files it's about to send and asks first, and `--show` prints all of it so you can check for secrets. It also tells OpenRouter to only use hosts that don't keep your code.

If you already pay for ChatGPT, the Codex CLI can do reviews too.

## Pick what gets reviewed

I don't do this for every change.

| The change | Who checks it |
|---|---|
| Docs and small updates that pass | The checks from Lab 1 |
| Normal code | A separate agent |
| Security fixes, login, payments, major versions | A separate agent and a cross-model review, then you |
| Leaving a known vulnerability unfixed for now | You |

That last one comes up when a scan finds something and there's no fix yet, or the fix would break too much. Don't let an agent decide that it's fine to leave it. That's your call.

## When they disagree

Reviewers get things wrong too. Read the command it gave you and run it in a copy before you change anything.

If the problem is real, fix it and send it back one more time. If that round turns up something serious again, stop there and read the change yourself.

## Before you rely on it

The reviewer is told to work in a copy and leave your code alone, but nothing stops it from changing something. Check your branch when it's done. It also runs your code to test it, so don't use it on a repo you don't trust.

[Lab 3](../3-agent-team/README.md) lets a group of agents build a whole feature, and those agents don't get the memory of the one running them either.
