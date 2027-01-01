---
name: develop
description: Run once the problem and its outcome are settled and the way to get there is not, or when something agreed has to be built. Goes through every tool the project already has, then through how others solved a similar problem, puts different answers next to each other without judging them, builds what the person approves only as far as the difference shows, and turns what worked into a tool. Also holds how to build - plan first, extend the closest tool before writing one, save what is done twice. Hands off to deliver when the person calls something really good. The cost it avoids is settling for the first idea, and building what exists. Triggers - how to solve this, options, alternatives, other ways, prototype, draft, which tools, build, new script.
input: problem and intended outcome, TOOLS.md
output: candidates the person has seen
rule-sources: exempt
---

# Develop

Scripts named here are in `${CLAUDE_SKILL_DIR}/../../tools/`. When `workflow.json` names `stage_notes`, read that file first: it holds what this project adds to each stage.

**Do not judge which answer is right.** You do not know it, the person does not know it yet either, and a recommendation ends the search. Say what differs, what it takes, and which earlier decision it touches. They try, and they judge.

## Find

1. **What is here already.** Go through every tool in `TOOLS.md` and the references file, and write for each whether it does nothing, a part or the whole of this problem (`looked`). For a part, say what it lacks: that is what to add. `python3 tool_registry.py --find "<output>"` helps, but a tool made for something else is often the one. Search again for every message, not once a session, and tell the person which ones you use: "Tools: `<name>`, `<name>`".
2. **How others did it.** When no tool does the whole, look for people who solved a similar problem, in this field and in others. Look at the thing itself, not at what is said about it, and bring the address.
3. **Put them side by side.** At least three answers besides today's way, on axes that say how they differ (who acts, when, what changes). Two at the same place are one. `python3 direction_compare.py problem.json` with `"stage": "develop"` checks it and prints the table. Ask which ones to build.
   When only the eye or the ear can tell (a name, a look, a tone of voice), reasons do not help. Show about four at the same size, where they will be seen, one line on each, and check three things beforehand: whether it is free (how many others carry the same name, and in which field), what the word means first to those who will read it, and what a stranger who has today's way would say. "I can do that already" is a no. What the person says about the ones they turn down is the criterion: write it down in their words and look again along it. The criteria add up: hold every new one against all of those said so far, not only the last, and say which it misses. Keep a round to minutes. Turned down twice for the same reason, change the kind of thing you look for, not the words.

## Build

4. **Only what was approved, only as far as the difference shows.** Two drafts of the one part that differs say more than one finished version, and cost less. Put them next to each other: two pictures, two texts, two outputs of the same input.
5. **Plan what changes the product.** Start with `build_plan.py plan.json`: the problem, today and after, the files it needs, every choice with whose it is. `--skeleton` lists the steps of the documents you agreed on, and each gets a verdict. Before you build, tell the person how it solves the problem and what you chose yourself, one short sentence to a message: a long text between two tool calls reaches them cut down. The whole plan belongs in your last reply. Ask about the choices of yours that are hard to undo, and end with `build_plan.py plan.json --verify`. Read whether each check really covers its step; the tool cannot tell. Changing or dropping an agreed step takes the person's word.
6. **Work backwards from the output.** Say first what this step has to make, in the words of the work and not as a form ("sentences that do not follow", not "a table"); nobody keeps a list of kinds, so a new one is no problem. Then look for the feature that makes it: `python3 checks.py --for <file>` lists what takes the file. The tool that makes it comes last; for each input that is missing, put the tool that makes it in front; end with a check. A command the project already uses is a tool too, and the steps that take your own reading and writing are named in the chain. Tell the person the chain in one line: `chain: A -> B -> C`.
7. **Extend before you write.** When the missing part can be an option, a row or one more check in the closest tool, add it there and run what already uses that tool. Only when that would give it two jobs, write a small general one with `# input:`, `# output:`, `# closest: <tool>, <why it is not extended instead>` and a `--selftest`; addresses, folders and thresholds are arguments. Do it before the work, not after.
   Give it one `# feature:` line for each thing it can do (`checks.py` describes the line). `makes` says what the output holds, not its form. `takes` uses the words of the `makes` it comes from; that is how one tool leads to the next. A feature that checks a file says `"check": true`, and from then on it runs on every file it matches without anybody asking. When the code changes, the lines change with it: `python3 checks.py --faults <tool>` has to find nothing.
8. **The second time is a tool.** A command typed twice, a step done by hand twice.
9. **After using a tool, make it better.** When the person corrects what a tool let through, change that tool before the result: add the case to its selftest, change the tool until it catches the case, then redo the result. When no check takes that kind of file, the correction becomes one, with `"check": true`; written down as a sentence it has to be remembered again. What the tool could not do and you did by hand goes into the tool right there. A rule, a skill or a hook changes only after the person agrees (`task-retro`). When no tool could have caught it, say so: "Not the tool: <reason>".

## Go on

Show, listen, change, look elsewhere again. Keep what others did, and how it went here, with `direction_compare.py problem.json --keep`; the next problem starts from there. The tools and that file are what stays, not the drafts.

Go to `deliver` when the person says about something that it is really good. When nothing gets there, the problem may be cut wrong: back to `define`.

The `tools_first.py` hook enforces 6 to 8 and rebuilds `TOOLS.md` after every turn. The `planning_gate.py` hook enforces 5 for the files named in `workflow.json`, the search for every message (`tools_named`) and 9 (`fix_tool_first`).
