---
name: define
description: Run when several cases, wishes or readings of a problem lie on the table and it has to be settled which one is solved, and what outcome is meant by it. Draws the axis that decides out of real cases and out of the person's own words, tests it, shows what each cut would leave, and lets the person cut, one axis at a time. Ends with a problem sentence, who has it, an intended outcome that can be seen, and the scope: what the work covers and what it leaves out. This is where an assistant is weakest, so it follows the steps closely. Hands off to develop. The cost it avoids is rework on the wrong problem. Triggers - priority, what first, how far, narrow, scope, framework, criteria, axis, goal, outcome.
input: real cases, recorded decisions, the person's words
output: problem and intended outcome
rule-sources: exempt
---

# Define

`direction_compare.py` is in `${CLAUDE_SKILL_DIR}/../../tools/`. `python3 ${CLAUDE_SKILL_DIR}/../../hooks/decision_notice.py --path <file>` lists what was decided before. When `workflow.json` names `stage_notes`, read that file first: it holds what this project adds to each stage.

Choose the problem that is worth solving, say what will be different for people once it is solved, and where the work on it ends. Which one that is, is theirs to say. Your part is to make the choice easy to see.

When their words or a decision settle the problem already, put them in `given` and go to step 4. Look up before you ask: decisions, the tool registry, the work itself, earlier sessions. Ask only what none of them answers.

## 1. Get the axis from cases, never from your head

An axis is the one thing about a case that changes what you do with it. Take it from, in this order:

1. **What the person already said** they judge by. Quote it.
2. **Their answer to three cases.** `python3 direction_compare.py problem.json --ask` prints three cases and asks which two are alike and what sets the third apart. What they answer is the axis, in their words. Ask again with other cases until nothing new comes.
3. **Two cases you put next to each other.** They look alike by the criterion in use and still have to be handled differently. Say what that is. This works when the person cannot put it into words: *both prices and order quantities are hard to decide, but a price can be changed tomorrow and an order cannot be sent back.*

## 2. Test each axis before you show it

| It looks like this | What is wrong | Do |
|---|---|---|
| A list of criteria: effort, value, risk, fit | nothing is decided by it | keep the one or two on which the next step depends |
| An axis nobody mentioned, in a table | it comes from nowhere; the person asks what it is | say which two cases showed it (`from`) |
| "Failure cost" with a cheap mistake and a slow job at the same end | two things in one | take the two cases it puts together that differ most, and split it if they may not be handled the same (`holds`) |
| Two axes on which every case moves together | the same thing twice | drop one, or find the pair that only one of them tells apart |
| Groups by what a thing does | things that do the same are used by different people for different ends | group by what somebody wants to get done |
| Four options, each with pros and cons | nothing got less | cut; see step 3 |
| One example that is very exact | it reads as the whole problem | name the axis first, then the case as one end of it |

**Then put everything on the table on it,** not the few cases it was made from: every wish, option and item the person named. What fits nowhere (`nowhere`) shows a value that is missing, what fits twice shows two axes in one. Say which ones those are.

Say the axis as a plain word the person uses, with low and high, or two values, and a case at each end. `python3 direction_compare.py problem.json` with `"stage": "define"` checks what can be checked: where the axis comes from, what it decides, whether it says anything the others do not. Whether it is the right one, only the person can say.

## 3. Cut one axis at a time

The tool prints the whole message: the cases on the axes, what stays and what goes for every cut, and the question. Send that and little else: no second table, no list of caveats, no plan for afterwards. `python3 ${CLAUDE_SKILL_DIR}/../../tools/reply.py --check draft.md printed.txt` says when a draft buries it. When a cut is already plain from what the person said or from a fact both of you have, propose it (`"by": "proposed: <the reason>"`): the tool says that you took it for granted, and asks only about what is left. Recommend a cut only for a reason they can check (a number, a line in the record), and say it. What is set aside keeps its reason, so that it can come back; when the reason rests on how the result will be used, say that too, because a wrong exclusion is the usual cause of rework.

**Read each answer against the problem, not by itself.** An answer about one case settles that case. When it would overturn something agreed, say what would change and ask. Then show what is left before the next cut.

When nothing is to be left out and things only have to be divided (what goes where, who does what), set `"sort": true`: the tool shows the places and asks what stands wrong.

Nothing decides between the cuts? Then one fact is missing. Find it out, or go back to `discover`; do not weigh points against each other.

## 4. Say who has it, and the intended outcome

`who` is a role in a situation, not "users": one person or several, how they get by today, and who else the result affects. For something that serves a system or the person themself, name who notices when it is wrong. When `who` changes, the problem sentence is written anew. Never show a problem without it.

The outcome is not what gets built: it is **what people do or have afterwards that they do not now.** Deliver measures by it and Develop is free in how to reach it, so it is worth the time.

- `change`: who does what differently. `seen_by`: what you would look at to know. `today`: how that stands now; if nobody knows, say so. `enough`: where it counts as reached.
- `other_way`: another way to reach the same. If you find none, you wrote down a solution. *"People have a reminder" has no other way; "people cook one saved recipe a week" has several.*

Propose the wording if they did not say it, and have them confirm it.

## 5. Say where it ends

The scope is what follows from the problem and nothing else, so there is less to do and less to redo. Three things, none of them shortened, because a wrong exclusion and an unchecked premise are the usual causes of rework:

- **In:** the parts, and how they depend on each other: what causes what, what has to come first. A question nobody could answer is in; finding it out is part of the work.
- **Out** (`outside`), each with its reason and what that reason takes for granted. Everything else the same decision touches (another screen, a later section, a service that calls it) stands on one side or the other.
- **Unconfirmed:** what you took for true without seeing it at its source.

## 6. Keep it

Write problem, outcome, where it ends and what was set aside as a decision in `decisions/` with `applies_to` `"**"`; what was only said in the chat does not reach the next task. Show the two sentences in the chat as they stand in `problem.json`, and when the person agrees run `python3 ${CLAUDE_SKILL_DIR}/../../tools/checks.py --settle problem.json --said "<their words>"`. With `checks.problem` set, a new problem holds every edit until then. Name in `checks.ties` the files a decision governs, and it is shown when one of them is about to change. When the problem is solved, narrow those decisions to the files they govern, or retire them. When one is reversed, mark it replaced and give the reason (`superseded_because`, see `docs/metrics.md`).

## Going back

When a premise breaks or the person turns down everything, come back here from any stage. Change the problem sentence first, then say which of the candidates and results still hold. Finding out late is what costs, not going back. When somebody else has the problem, or it is something else they cannot do, it is a different problem: offer a session of its own and write its first message.
