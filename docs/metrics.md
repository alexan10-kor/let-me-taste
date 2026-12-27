# Measuring rework: decisions that had to be reversed

Counting what an AI did (messages, files, tasks) says nothing about whether it helped. Counting how often the person accepted its proposals says little more: people accept things that turn out wrong. What costs most is a decision that was made, built on, and then reversed. So this kit counts those.

A reversal is not bad in itself. People learn new things and change their minds, and a tool that punished that would be harmful. Each replaced decision therefore names its reason in `decisions/<id>.md`:

| `superseded_because` | Meaning | Counts |
|---|---|---|
| `missed context` | something already recorded would have changed the decision, and nobody brought it up | yes |
| `misunderstood` | the assistant built or decided something other than what was asked | yes |
| `new information` | a fact that was not available at the time | no |
| `changed mind` | the person now prefers something else | no |

Only the first two are failures an assistant can prevent. When you are not sure which one applies, ask the person; do not pick the flattering one.

## What `collab_metrics.py` prints

```bash
python3 tools/collab_metrics.py                                            # this project's decisions/
python3 tools/collab_metrics.py ~/.claude/projects/<project> --days 14     # and lines worth checking
```

1. Replaced decisions by reason, and how many of all decisions had a preventable one. Replaced decisions without a reason are listed so you can add it.
2. With transcripts: for everything `build_plan.py` planned, how many messages the person wrote from the first plan to the last comparison, and how often the problem sentence or the solution changed after something had been built. A change before building is not counted: that is what the earlier steps are for.
3. With transcripts: the lines in which the person seems to correct or undo something ("start over", "that's not what I asked", "we already decided"), word for word. Summaries, tool output, messages from other programs and rows repeated by resumed sessions are left out. There is no rate, because wording is too weak a signal to count. Read the lines and record the real reversals as decisions.

`task-retro` reads all of it at the end of a task and proposes at most three rule changes for the person to approve.

## Why the reply is part of this

A wrong problem costs a sentence while it is defined, and the whole result once it is built. Whether it shows early depends on what the person gets to see at each step. So each step's tool prints what that step needs from the person, and the counts above say whether wide changes move to earlier steps. Fewer messages alone is not the goal: a short task that solves the wrong problem is short too.

## Limits

- Problems reopened after building are only seen when both plans went through `build_plan.py` and name the same files or the same problem.
- It only sees decisions that were written down.
- One person makes few decisions, so a difference of two or three reversals between two periods is not evidence of anything. The tool prints the numbers next to the share for that reason.
- This kit has not been shown to lower the number. What the selftests show is narrower: each gate stops the case it was written for.
