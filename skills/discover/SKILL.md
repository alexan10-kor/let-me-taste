---
name: discover
description: Run when it is not clear yet what goes wrong, for whom, or how often - a vague complaint, an idea without a problem, a request that names a solution and nothing else. Collects real cases of the problem from the record, the data, other places and the person, each one moment somebody lived through, and lays them out so that their differences show. Nothing is judged or left out here. Hands off to define. The cost it avoids is a good answer to a problem nobody checked. Triggers - what is the problem, why does this happen, explore, not sure where to start.
input: a request or a complaint
output: real cases
rule-sources: exempt
---

# Discover

`direction_compare.py` is in `${CLAUDE_SKILL_DIR}/../../tools/`. When `workflow.json` names `stage_notes`, read that file first: it holds what this project adds to each stage.

The first of four stages: Discover widens on the problem, Define narrows it, Develop widens on the solution, Deliver narrows it. Say in one line which stage you are in; the person can move it at any time.

Skip this stage when the person already named the problem and who has it, and when a mistake would be small and easy to undo.

1. **Say what is open** in one question.
2. **Collect cases, not readings.** A case is one moment: who did what, what they saw, what went wrong. Look in the record (decisions, earlier sessions, support mail), in the work itself (data, code, drafts), in how the same thing goes elsewhere, and ask the person for one they remember. Ask only what the record cannot answer, and mark what you could not confirm at its source as **unconfirmed**. A case you made up because it sounds likely shows nothing; the check refuses it.
3. **Say how the cases differ.** Two or three ways, each with its values. A case at a place already taken is a version of another one. A value at which nothing stands is a place to look, or a value to drop.
4. **Check.** Write them to `problem.json` with `"stage": "discover"` and run `python3 direction_compare.py problem.json` until it prints `0 problems`.
5. **Show the part it prints and ask one thing:** which case is missing. Recommend nothing.

Go to `define` when new cases land on places already taken. Keep `problem.json`: every stage adds to it.
