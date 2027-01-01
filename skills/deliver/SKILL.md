---
name: deliver
description: Run once the person calls at least one candidate really good. Measures those against the intended outcome with a small trial, shows them next to today's way, and lets the person drop, refine and combine until one is left. Finishes that one, checks it against what was agreed, and keeps what was cut and why. The cost it avoids is shipping something liked that changes nothing. Triggers - finish, final, does it work, impact, measure, polish, release, which one stays.
input: candidates the person called good, intended outcome
output: one final result
rule-sources: exempt
---

# Deliver

Scripts named here are in `${CLAUDE_SKILL_DIR}/../../tools/`. When `workflow.json` names `stage_notes`, read that file first: it holds what this project adds to each stage.

What is good was said in Develop. Here it is seen whether it does what it was for.

1. **Measure by the outcome,** by what `seen_by` says and nothing that is easier to count. Take the smallest trial that can still go wrong, on the people who have the problem; if you tried it on somebody else, say so. Count where you can. Something a person said is a result too; your own estimate is not. If it was not measured, write that.
2. **Show them on the same row:** today, each candidate, where it counts as enough. `python3 direction_compare.py problem.json` with `"stage": "deliver"` prints it. Say what the numbers do not show.
3. **The person drops, refines, combines.** Say which part of which one carried the result, so that parts can be combined; the final one is often none of them as it was. Measure again when a part changes that carried it.
4. **Finish the one that is left.** Everything that was rough on purpose in Develop is done now. `build_plan.py plan.json --verify` says what is not as agreed. `checks.py <file>` runs every check that takes the file; a deploy that is not typed in the chat (a script, CI) goes through `checks.py --guard <files> -- <command>`, because the hook sees only what is typed. Look at every page, screen or output yourself.
5. **Keep it.** A decision for the final one, with what was cut and why; the tools it needs in `TOOLS.md`; the references with `--keep`. Delete the drafts and `problem.json`. Then `task-retro`.

When none reaches the outcome, say so plainly. Go back to `develop` when the answer was wrong, to `define` when the outcome was.
