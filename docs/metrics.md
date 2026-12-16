# Measuring contribution: acceptance, not activity

Counting what an AI did (messages, files, tasks) says nothing about whether it helped. This kit measures whether its work was **taken as offered**, and what it cost when it was not.

```
contribution = acceptance rate × value per accepted item − failure rate × cost to undo a failure
```

- **Acceptance rate** – of the decisions the AI asked for, how many the person settled by picking an offered option, with nothing added.
- **Value per accepted item** – what the accepted work is worth to the person (time saved, a decision made sooner). Estimate it per kind of work; it is not in the transcript.
- **Failure rate** – how often agreed work had to be redone.
- **Cost to undo** – how much it takes to find and reverse a failure. The [delegation matrix](https://github.com/alexan10-kor/team-ledger/blob/main/docs/delegation-matrix.md) exists to keep this low.

Two ways to raise contribution: make options a person can take as they are, and make wrong work cheap to notice and reverse.

## What `collab_metrics.py` counts

Source: Claude Code session transcripts (`~/.claude/projects/<project>/*.jsonl`). Rows repeated by resumed or forked sessions are counted once.

| Metric | Counted as | Reading it |
|---|---|---|
| Acceptance | assistant message with ≥2 labelled options (`A.` `B.` or `가.` `나.`) and a question → the reply picks a label or approves, with ≤6 extra characters | options fit the decision |
| With additions | picked an option but added conditions | options were close; what was added shows what the AI missed |
| Outside options | answered with something not offered | options missed the real choice |
| Re-ask | "what do you mean", "too long", … | the structure may be right but the form was not |
| Rework | "start over", "revert", "redo", … | agreed scope or output was wrong |

A reply that answers several numbered requests at once (`1. A 2. ok`) counts as accepted only if every item is.

**Limits.** These are wording proxies. Decision requests are only detected when options carry labels, which is one reason the `decision-request` skill asks for them. Before acting on a change, print a sample with `--examples 20` and check it against the conversation. Patterns are overridable with `--patterns file.json`.

## Using it as a loop

```bash
python3 tools/collab_metrics.py ~/.claude/projects/<project> --days 14 --history metrics_history.jsonl
```

With `--history`, each run is appended and compared with the previous one; the exit code is 1 when acceptance falls by 5 points or re-ask / rework rise by 1.5 points. The `task-retro` skill reads the result at the end of a task and turns each regression into at most three rule changes for the person to approve.

## Checking that the number moves for the right reason

1. **Who actually did it** – an accepted option counts for the AI only if the person did not already have the answer. "Outside options" replies show what the person brought.
2. **Before and after** – change one rule, then compare the same metric over the same length of period.
3. **Attribute to a link** – when acceptance drops, split it by kind of request (scope, method, approval) before changing anything; a drop in one kind usually has one cause.
