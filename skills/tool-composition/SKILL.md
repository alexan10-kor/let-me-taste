---
name: tool-composition
description: Run once the scope is agreed. Finds tools in the tool registry (TOOLS.md) by the output the task needs, chains backwards through their inputs until it reaches what is available, adds a verification step, announces the chain in one line, and fills any gap by first writing a small general tool with a declared input and output and a selftest. Registers a chain as a workflow when it recurs in three tasks. Triggers - which tools, how to do this, workflow, new script.
input: agreed scope, TOOLS.md
output: tool chain
rule-sources: exempt
---

# Tool composition

Work is done by combining small tools, each of which produces one kind of output on its own. Quality comes from how the problem was defined, not from the size of a tool.

## Steps

1. **Read the target.** From the agreed scope, name the output the task must produce and the sources already available.
2. **Pick the last step.** `python3 tool_registry.py --find "<output>"` lists tools whose declared output matches. The best match is the last step of the chain.
3. **Chain backwards.** A chain that builds a feature, a screen or stored data starts with `build_plan.py plan.json` and ends with `build_plan.py plan.json --verify`.
   - Before building: extract the agreed documents with `--skeleton` and give every row a verdict. Ask the person before changing or dropping an agreed step, and save the answer as a decision or as their words. The assistant cannot decide that alone.
   - After building: put in the report how many agreed steps are built as agreed, which are not checked, and every choice marked as the assistant's own. Read whether each check really covers its step; the tool cannot tell.

   For each input of that tool that is not already available, find a tool that outputs it and put it in front. Repeat until every input is available.
4. **Add a check.** End the chain with a tool or skill that verifies the output (a selftest, a checker, a close-out run).
5. **Announce, don't ask.** Tell the person the chain in one line: `chain: A -> B -> C`. Approval is not needed; the scope already was.
6. **Fill gaps with tools, before the work.** If no tool produces a needed output, write one now: a small, general script with `# input:` and `# output:` in its header and a `--selftest` that tests its core judgment on synthetic input. Take addresses, folders, accounts and thresholds as arguments or a config file, not as constants. Rebuild the registry, then use the tool. Do not do the work by hand and tidy it into a tool afterwards.
7. **Second time means a tool.** If you catch yourself doing the same manual step twice, or the person corrects the same thing twice, stop and make the tool first.
8. **Register what recurs.** When the same chain appears in three tasks, write it down as a named workflow so later tasks reuse it instead of composing again. When the same missing output appears in three tasks, propose a new skill.

The `tools_first.py` hook enforces steps 2 and 6: it refuses a new script when the registry was not opened in the session, or when the script does not declare its input and output. The `planning_gate.py` hook enforces step 3: it refuses the third product file edited for one request until a plan has passed, and does not let the turn end until the result was verified.
