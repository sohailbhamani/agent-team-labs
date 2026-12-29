# Lab 3. Build a feature with a team of agents

https://github.com/user-attachments/assets/f2ab665a-c8d9-4ae4-9597-46373435fb20

I set up my first team of agents at the beginning of 2026, and until late September they all worked in the same copy of the repo. A copy can only have one branch open at a time. One agent would switch to a new branch while the others were still working, and the files would change on all of them in the middle of what they were doing.

The fix was to give each agent its own copy of the repo, using git worktrees. That stopped them from stepping on each other, and then I could work on everything else it takes to get one finished feature out of a group of agents.

In this lab you build a feature with a team of agents, from the first plan to the finished thing. You'll learn how to

- split a feature so no two agents touch the same files
- settle what the pieces have to agree on before anyone starts
- give each agent its own copy of the repo with git worktrees
- put the pieces back together and check the whole feature
- know when three agents are enough and where to look when they aren't

Do [Lab 1](../1-ai-ready/README.md) and [Lab 2](../2-second-agent/README.md) first if you're starting here. Lab 1 sets up the checks that run on every change, and Lab 2 adds a reviewer that didn't write the code. A team of agents turns out a lot more code at once, and you'll want both in place before you do this on a project you care about.

## What you're building

The first two labs ran on a repo you already have. This one builds something new, so I made a small app for everyone to start from. It's a web page with a map on it and nothing else.

You're going to turn it into a live map of what's happening around you. It will show recent earthquakes and weather alerts, and you'll be able to filter them and switch the map between light and dark. Mine is set to Seattle, and you can set yours to wherever you live. All of it comes from public data, and you don't need a key or an account for any of it. This is the one my agents built.

![The finished map around Seattle. Earthquakes are blue dots, weather alerts are shaded areas, and a panel has filters for type, how serious and how recent.](../../assets/lab3-finished-map.png)

I picked this because it breaks into real pieces. Earthquakes and weather alerts come from two different places, and an agent has to learn how each one works. The controls are a third piece, and they have to work with both.

I also love this kind of project. I've built a few finder apps for myself, and the one for houses puts crime, internet speeds and transit on the same map as the homes. They've helped me tremendously, and a lot of what's in them is public data that anybody can use. The same idea works at a company. Put your warehouses and deliveries on a map like this one and you can see which of them a storm is about to hit.

You'll keep using this map. By Lab 6 it grows into a small system that watches the sources you care about and tells you what's new.

## Run it

You can do this lab in the Claude app or in the terminal. I use the app for almost everything. You need git, Claude Code and [Node](https://nodejs.org) 22 or newer.

Run this in a terminal. It copies the map out of this repo, makes it a repo of its own and installs the plugin. If you're in the app, open the Code tab, start a session in the folder where you keep your projects and use the Terminal pane.

```
git clone --depth 1 https://github.com/sohailbhamani/agent-team-labs
cp -R agent-team-labs/labs/3-agent-team/live-map live-map
cd live-map
git init -b main
git add .
git commit -m "Start with an empty map"
claude plugin install agent-team --marketplace sohailbhamani/agent-team-labs
```

If it can't find `claude`, [install it for the terminal](https://code.claude.com/docs/en/quickstart) and run the last line again. The app has its own copy that the terminal doesn't see.

Now start a new session in the `live-map` folder. In the app, pick it as the project folder. In the terminal, type `claude` from inside it. Then tell it where you live.

> Set this map to Denver, commit it, then start the app so I can see it.

The app opens the map in its Browser pane. From the terminal, open http://localhost:8000 in your browser. There are no packages to install.

![A light map centered on Seattle with city names and nothing else on it.](../../assets/lab3-empty-map.png)

The weather alerts come from the National Weather Service, which only covers the US. If you live somewhere else, ask Claude to find a free source for your country that doesn't need a key.

If you don't want the plugin, copy [its `agents` and `skills` folders](../../plugins/agent-team) into a `.claude` folder inside `live-map` before you start that session. They're all plain text, so you can read what the agents are told.

Now ask for the feature.

> Use a team of agents to put live events on this map. I want recent earthquakes and weather alerts near me, with controls to filter them by type, how serious they are and how recent they are, and a switch for light and dark.

It shows you how it wants to split the work and how many agents it wants to start. Nothing gets built until you say yes, and it asks you again before it merges into main or pushes anything. Mine took about nine minutes after I said yes.

The rest of this page goes through what happens after that and why, so you can do it on your own projects.

## Meet the team

You'll see three kinds of agents here.

- The **planner** splits the feature into pieces. This is the Claude you're already talking to.
- A **builder** writes the code for one piece. You'll have three of them working at the same time.
- The **tester** looks for what's wrong with the finished feature, and it didn't write any of it.

![The planner builds the shared part and splits the feature. Three builders work at the same time, on earthquakes, weather alerts and controls. Their pieces are put together, and the tester looks for what's wrong with the finished map.](../../assets/lab3-team.svg)

Together they're an agent team. This one starts up for a single feature and it's gone when that's done. I based mine on [a Claude Code feature with the same name](https://code.claude.com/docs/en/agent-teams) that came out in February 2026. This lab doesn't use that feature, so you don't need to turn it on.

## Split the work

This is the part to spend the most time on. The builders can't see what the others are doing, and anything you leave out, each one will fill in on its own.

Here is a good split for the map. Yours may come out a little different.

| Piece | What it does | Files it owns |
|---|---|---|
| Earthquakes | Gets the last week of earthquakes within 300 miles from USGS | `src/earthquakes.js` and its test |
| Weather alerts | Gets current alerts for your state from the National Weather Service | `src/weather.js` and its test |
| Controls | The filters and the light and dark switch | `src/controls.js` and its test |

A file only ever goes to one agent. On another map of mine, two agents were each adding a layer and they both changed the main file, so I ended up with two versions of it to sort out. Here `src/map.js` and `src/location.js` aren't in the table because no builder gets to touch them.

Then write down what the pieces have to agree on. For this map it's what one event looks like.

```js
{
  id: "us7000u8rh",
  type: "earthquake",                  // or "weather"
  title: "M 2.8 - 46 km WNW of Queets, Washington",
  place: [-124.91, 47.70],             // longitude first, then latitude
  time: "2026-12-27T03:22:04Z",
  level: 1,                            // 1 is minor, 2 is serious, 3 is severe
  link: "https://earthquake.usgs.gov/earthquakes/eventpage/us7000u8rh",
  area: null                           // the shape an alert covers, empty for an earthquake
}
```

USGS and the weather service send back very different things. If both builders turn what they get into this, the third one can write a single filter that works on all of it. It also means you can add another source later without touching the filter.

Each builder gets a short note with its piece. This is the one for earthquakes.

```
Piece: earthquakes
Owns: src/earthquakes.js, test/earthquakes.test.js
Do: get the last week of earthquakes within 300 miles of myLocation from USGS and return them as events
Works when: the test turns a saved reply from USGS into events with the right place, time and level
Shared: getEarthquakes() returns a list of events in the shape above
```

The planner builds the shared part first. That's the event, the code that draws events on the map and an empty version of each function the builders will fill in. It commits that to a new branch, and all three builders start from there.

That's the only building the planner should do. I had one that kept doing the rest of the work itself, and I couldn't talk to it until it was finished.

Some features don't split like this, and those are better off with one agent. Most small changes shouldn't be split at all.

## Give each agent its own folder

This is the fix from the top of the page. Git can check out the same repo into more than one folder at a time, and it calls those folders worktrees. Each one has its own branch, and your builders can work side by side without seeing each other's half finished files.

![One repo checked out into four folders. Your folder has the live map. Each builder has a folder of its own on its own branch, one for earthquakes, one for weather and one for controls.](../../assets/lab3-worktrees.svg)

Every agent in Claude Code is a text file that says what the agent does and what it's allowed to use. It only takes one line in that file to give a builder its own folder. This is the top of the builder's file, and the line you want is the last one.

```
---
name: builder
description: Builds one piece of a feature in its own copy of the repo
tools: Read, Grep, Glob, Edit, Write, Bash
isolation: worktree
---
```

The builder you just used already has it. If you make your own, the file goes in your repo's `.claude/agents/` folder, same as the reviewer in Lab 2.

One thing to watch for is that the new folder starts from your main branch, even if you have a different one open. The shared part isn't on main yet, so each builder has to be told to start its own branch from the one that has it. The builder in the plugin does that before anything else.

The folders also pile up. After two weeks I had 29 of them taking up 6.6 GB. One cleanup matched on part of the name and took out a folder an agent was still working in, so remove them one at a time, by exact name, after the work is merged.

## Put it back together

When the builders finish, each one tells you its piece works. Bring the pieces in one at a time and run the tests after each one, so if something breaks you know which piece did it.

Then open the map and use it yourself. The builders only tested their own pieces, and nobody has tried them together yet.

- Click an earthquake and follow the link. The place and the time should match.
- Compare the weather alerts with the list for your state on [weather.gov](https://www.weather.gov/alerts).
- Turn each filter on and off, and make sure it works on both kinds of event.
- Set a filter, then switch to dark. Your events and your filter should still be there.

![The same map in dark mode with a coastal flood warning open. It names the areas, how serious it is and when it starts and ends.](../../assets/lab3-dark-map.png)

The weather alerts are where I would expect trouble. When I looked in late December 2026, Washington had 7 of them and not one came with a shape to put on a map. Each alert links to the areas it covers, and the shapes are in there. A builder that misses that gives you a map with no alerts on it, and nothing looks broken. I put it in the traps section of the map's `AGENTS.md`, so your builders know about it before they start.

After that the tester goes over it. It gets the branch and what you asked for, and it doesn't get the builders' notes. That's the same idea as [Lab 2](../2-second-agent/README.md), and if you have that plugin installed, its reviewer does this job. Mine found seven problems after every piece had passed its own tests. One was a magnitude 2.96 earthquake that showed up as a 3.0 but was still marked minor.

When you're happy with it, tell Claude to merge it into main. On your own projects this is where you would open a pull request, and the checks from Lab 1 run on it.

## Do it on your own repo

Get the repo through Lab 1 first, then ask for a feature the same way you did here. Before you say yes to the split, check three things.

- Every file belongs to one agent.
- What the pieces share is written down exactly, down to the names.
- No builder has to wait for another one to finish.

If you can't get all three, give the whole thing to one agent, or build the pieces one after another.

## Other ways to set up a team

The team you just used comes from the plugin. It starts for one feature and it's gone when that's done, and that's enough for most features. These are three other ways to do it. You don't need any of them for this lab.

### 12-factor agents

[12-factor agents](https://github.com/humanlayer/12-factor-agents) from HumanLayer is a list of 12 rules for building agents you can depend on. Without it I would have had nothing to build my own teams on. These are the ones I would read first.

- [Own your prompts](https://github.com/humanlayer/12-factor-agents/blob/main/content/factor-02-own-your-prompts.md). Keep each agent's instructions in a file you can read and change.
- [Own your context window](https://github.com/humanlayer/12-factor-agents/blob/main/content/factor-03-own-your-context-window.md). You decide what an agent knows before it starts.
- [Small, focused agents](https://github.com/humanlayer/12-factor-agents/blob/main/content/factor-10-small-focused-agents.md). Give each agent one job. They lose track on long ones.

The first team I built from it had eight agents, one each for product, legal, finance, marketing, planning, building, testing and security. Each one had its own file and its own notes. Product, legal, finance and marketing still work that way because those jobs go on for months, and I want them to remember what we already decided.

If you want to try a team like that one, the plugin also comes with [a script](../../plugins/agent-team/skills/agent-team/scripts/team.py) that sets it up. It starts you off with a planner, a builder and a tester. They do the same jobs as the ones in this lab, but their files and notes stay after the feature is done, so they can pick up where they left off.

### Claude Code's agent teams

This is the [Claude Code feature](https://code.claude.com/docs/en/agent-teams) I based the team in this lab on. The builders you just used only report back to the planner. With the feature turned on, the agents can message each other while they work and share one list of tasks. In March I moved the building over to a team based on this.

It's still experimental, and it's off until you turn it on. Chats in the Claude app don't have it. You would run `claude` in a terminal for this, and the Terminal pane in the app is one. It also doesn't give each agent its own folder, so splitting the work by file matters even more.

### Superpowers

[Superpowers](https://github.com/obra/superpowers) is a free plugin that puts a lot of these ideas in one place. It's a collection of skills, which are pages of instructions Claude picks up when it needs them. There are skills for working out what you want, writing the plan, using worktrees, testing and reviewing. This is the one I've been using lately.

The skill closest to this lab gives each task in the plan to a new agent, and a second agent checks it before the next task starts. It builds one task at a time, so it takes longer, but no two agents are ever changing the code at once.

### Which one to use

| The job | What I would use |
|---|---|
| A feature that splits into separate pieces | The team from this lab |
| Agents that need to talk as they work | Claude Code's agent teams |
| Pieces that each need the one before | Superpowers |
| Work that keeps coming back for months | Your own 12-factor agents |

Claude Code also has a page that compares [the ways it can run agents at the same time](https://code.claude.com/docs/en/agents).

## Before you rely on it

Running a few agents at once uses up your Claude plan a few times as fast as running one, and three builders is plenty to start with.

The agents run your code and your tests with your access. A separate folder keeps them out of each other's way, but a command they run can still reach outside it, or start something in the background that keeps going after you stop it. Don't use this on a repo you don't trust.

Asking you before a push is an instruction the plugin follows. Nothing forces it, so make sure your main branch is protected on GitHub.

This map is for learning. If there's a real emergency near you, go to the official source.

## Keep building on it

There's no one right way to do any of this, and it changes fast. I started 2026 with eight agents sharing one copy of the repo. In March I moved the building over to an agent team, in September every agent got its own copy, and lately I've been using Superpowers. Some of what's on this page will be out of date before long too.

The best way I know to find what works for you is to build something you'll use and notice where it gets in your way. I had eight agents because I had eight kinds of work, and you might only need two. Keep what helps you and drop the rest.

This lab planted a few seeds, and the next ones keep watering them. You now have a live map and a team that can build the next thing on it, but everything still goes through you. Lab 4 moves your agents into Discord, where they can hand work to each other and you can say yes to it from your phone.
