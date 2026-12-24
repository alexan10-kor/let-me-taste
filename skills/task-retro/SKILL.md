---
name: task-retro
description: Run at the end of every task, before the completion report. Counts evidence in the session - corrections by the person, hook refusals, failed tool calls, repeated edits and commands - and the metrics from collab_metrics.py; writes a cause for each item classified as a scoping, execution or communication failure; proposes at most three one-line rule fixes that do not grow the rule files; applies only the fixes the person approves and records each one. Triggers - task done, retro, self-check, what went wrong.
input: the session transcript, collab_metrics.py output
output: approved rule fixes
rule-sources: exempt
---

# Task retro

At the end of a task, find what went wrong in this session, trace each item to a cause, and change a rule, a hook or a tool so it does not happen again. One task is one session, so the whole session is in scope.

## Steps

1. **Count.** Collect the evidence: lines where the person corrected the assistant, hook refusals, failed tool calls, the same file edited many times, the same lookup run by hand repeatedly. Run `collab_metrics.py --history` and note any metric that got worse.
2. **Find the cause.** For each item, read the assistant turn just before it and write in one line which action caused it. Classify it:
   - **scoping** – the scope or structure was wrong (problem-scoping),
   - **execution** – a tool was not used, or the wrong tools were combined (tool-composition),
   - **communication** – the structure was right but the form or the selection shown was wrong.
   If the assistant followed a rule that caused the item, run `rule_sources.py --pairs` on that rule: when its quote does not say what the rule says, the fix is to delete the rule or mark it `assistant judgment`.
   If agreed scope was reversed, record the reversal (date, what, why). Items caused by the person's own action, or wrongly caught by a pattern, are marked "not applicable".
3. **Propose fixes.** At most three. Each fix is one line: target file, the sentence that changes, the evidence row. Prefer a rule that serves the same purpose in many situations over one that fits only this session; rules fitted to one case make the rule set larger and worse.
4. **Do not grow the rules.** A fix that adds a sentence names a sentence in the same file to delete or merge. A fix that adds a hook or a script deletes the rule sentence the mechanism now enforces.
5. **Ask.** Put the evidence table, the fixes and every choice `build_plan.py` listed as the assistant's own in the report and ask about each fix with the `decision-request` format.
6. **Apply only what was approved.** Nothing in a rule file changes before approval.
7. **Record.** For each applied fix, write where it changed, the condition it applies to, and the approval. Add the person's approving words to `sources.md` and cite that id as the rule's source. Record rejected fixes in one line too, so the same proposal is not made again.

If there is no evidence, or every item is "not applicable", write "task retro: no fixes" in the completion report.

When the counting pattern misses a correction or flags a non-correction, that case is itself a fix: add it to the pattern and to the selftest.
