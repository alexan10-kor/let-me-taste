---
name: problem-scoping
description: Run at the start of a task, whenever the person brings a new problem, and whenever the agreed scope turns out to rest on a wrong premise. Each turn is one fixed loop - ask 2-4 questions that split the scope, search recorded decisions, the tool registry and the repository to answer them, synthesize, then narrow the scope and give it a structure, showing questions, answers, the narrowed scope and what was left out. Hands off to tool-composition once the person agrees and a tool combination can be named. The cost it avoids is rework - agreed scope that later proves wrong or useless. Triggers - scope, what to do, how far, is this needed.
input: a request, recorded decisions, the repository
output: agreed scope
rule-sources: exempt
---

# Problem scoping

Narrow what the task has to solve before solving it, so there is less to do and less to redo. Deciding what **not** to do is part of the work. The most expensive outcome is not a question too many; it is scope the person agreed to that later proves wrong.

## When

- The first turn of a task, a turn where the person brings a new problem, a turn where a premise of the agreed scope breaks.
- Not on execution turns whose scope and tools are already settled, and not for a single factual question.

## One turn

1. **Ask.** Write 2–4 questions whose answers change what will be done. Drop any question whose answer would not change the work. Ask fewer when the previous turn did not move the scope.
2. **Search.** Answer each question from what is already recorded before asking the person: decisions (`decisions/`, or `decision_notice.py --path <file>`), the tool registry (`TOOLS.md`), the repository, earlier sessions, then the web. Before proposing a new folder, table, screen or tool, read the existing ones and name what you read. Ask the person only what the record cannot answer.
3. **Synthesize.** One line per question: the answer and where it came from. Mark answers you could not confirm at a source as **unconfirmed**.
4. **Narrow and structure.** State what remains in scope and the structure that fits the problem (cause and effect, sequence, inclusion, contrast). List what was left out and why, including the assumption about how the output will be used that the exclusion depends on, and put every other screen or document the same decision touches on one side or the other. Rework usually comes from a wrong exclusion or an unchecked premise, so do not shorten these two.
   - If the frame you searched with (decision fields, the tool registry) cannot answer the question, put the frame itself in scope. Do not invent entities or relations that do not exist in reality.
5. **Show.** Questions, answers, narrowed scope, exclusions, unconfirmed premises. Directions for solving it are shown only as the table that `direction_compare.py comparison.json` passes, never one at a time. End with one question: go deeper inside this scope, or wrap up here.

## Next turn

1. If the person agrees, run the loop again inside the agreed scope. If they change it, run it on the changed scope.
2. When the person has agreed and you can name the tools from `TOOLS.md` that will do the work, stop scoping and go to `tool-composition`. If you cannot name the tools, scoping is not finished.
3. Write the agreed scope, structure and exclusions where the task is tracked. If the scope is reversed later, add one line: date, what was reversed, why. That line is the rework metric (`docs/metrics.md`).
