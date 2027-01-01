---
name: task-retro
description: Run at the end of every task, before the completion report, and at once when the person corrects something a tool, a rule or a hook let through. Counts evidence in the session - corrections by the person, hook refusals, failed tool calls, repeated edits and commands - and the reversed decisions from collab_metrics.py; writes a cause for each item classified as a scoping, execution or communication failure; proposes at most three one-line rule fixes that do not grow the rule files; applies only the fixes the person approves and records each one. Triggers - task done, a correction, retro, self-check, what went wrong.
input: the session transcript, collab_metrics.py output
output: approved rule fixes
rule-sources: exempt
---

# Task retro

Scripts named here are in `${CLAUDE_SKILL_DIR}/../../tools/`. When `workflow.json` names `stage_notes`, read that file first: it holds what this project adds, such as its own script that counts the evidence and the place where fixes are recorded.

At the end of a task, find what went wrong in this session, trace each item to a cause, and change a rule, a hook or a tool so it does not happen again. Look at everything since the task began. When the person corrects something that was let through, do not wait for the end or for a second time: change the tool first (`develop`, 9), and when only a rule, a skill or a hook would catch it, take steps 2 to 7 for that one item.

## Steps

1. **Count.** Collect the evidence: lines where the person corrected the assistant, hook refusals, failed tool calls, the same file edited many times, the same lookup run by hand repeatedly. A run that a rule or a hook asks for does not count. Run `collab_metrics.py <transcript>`: it counts reversed decisions by reason and prints the person's lines that may correct or undo something. Read those lines, and record a real reversal as a replaced decision.
2. **Find the cause.** For each item, read the assistant turn just before it and write in one line which action caused it. Classify it:
   - **scoping** – the scope or structure was wrong or something that belonged in Define turned up after something was built (`discover`, `define`),
   - **execution** – a tool was not used, or the wrong tools were combined (`develop`),
   - **communication** – the structure was right but the form or the selection shown was wrong.
   For a hook refusal, say which it was: the check came too late in the work, or the hook fired on work it is not about.
   If the assistant followed a rule that caused the item, run `rule_sources.py --pairs` on that rule: when its quote does not say what the rule says, the fix is to delete the rule or mark it `assistant judgment`.
   Items caused by the person's own action, or wrongly caught by a pattern, are marked "not applicable".
3. **Decide how far it reaches, then propose the fix there.** At most three fixes, one line each: target file, the sentence that changes, the evidence row. When you cannot tell which row applies, take the upper one: a rule fitted to one case makes the rule set larger and worse.

   | The correction holds for | Fix |
   |---|---|
   | this result only | the result; nothing is written down |
   | this project from now on | a decision, or a setting or argument of the tool; the tool itself stays as it is |
   | another kind of task too; name one | the tool, skill or rule that let it through |

   A fix that can be seen in the file is a check with a `# feature:` line, not a sentence.

   How this kit's skills work is changed in the project's own `CLAUDE.md`, or in a copy of the skill in `.claude/skills/`; an update replaces the kit's files.
4. **Do not grow the rules.** A fix that adds a sentence names a sentence in the same file to delete or merge. A fix that adds a hook or a script deletes the rule sentence the mechanism now enforces.
5. **Ask.** Put the evidence table (`reply.py retro rows.json` prints what was corrected, its cause and where it is fixed), the fixes and every choice `build_plan.py` listed as the assistant's own in the report and ask about each fix with the `decision-request` format.
6. **Apply only what was approved.** Nothing in a rule file changes before approval. A session that another session started puts its fixes in its last report and changes no rule file.
7. **Record.** For each applied fix, write where it changed, the condition it applies to, and the approval. Add the person's approving words to `sources.md` and cite that id as the rule's source. Record rejected fixes in one line too, so the same proposal is not made again.

If there is no evidence, or every item is "not applicable", write "task retro: no fixes" in the completion report.

When the phrases miss a correction, add yours to `decisions.correction` in `workflow.json`. When a script of the project counted wrongly, that is a fix too, with the case added to its selftest.
