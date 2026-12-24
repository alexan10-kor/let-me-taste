# assistant-workflow

[![selftest](https://github.com/alexan10-kor/assistant-workflow/actions/workflows/selftest.yml/badge.svg)](https://github.com/alexan10-kor/assistant-workflow/actions/workflows/selftest.yml)

Rules, skills, hooks and small tools for one person working with an AI assistant (Claude Code), built so that the assistant's work is **accepted, not redone**.

[Install](#install) · [What is inside](#what-is-inside) · [Metrics](docs/metrics.md) · [team-ledger](https://github.com/alexan10-kor/team-ledger) (the team side)

The most expensive thing an assistant can do is not ask one question too many. It is to produce work that was agreed on and then has to be thrown away. Everything here serves one of three purposes, each with a metric:

| Purpose | What the assistant does | Metric |
|---|---|---|
| Scoping | gathers context from what is recorded, narrows the problem, decides what not to do | rework: agreed scope reversed or output rebuilt |
| Execution | finds small tools by the output it needs and combines them; writes a missing tool before doing the work by hand | tools with no declared output; manual steps repeated |
| Communication | shows only what the person has to decide or know now, as text, a table or a diagram | re-ask rate; acceptance of offered options |

## Measure acceptance, not activity

```
contribution = acceptance rate × value per accepted item − failure rate × cost to undo a failure
```

`tools/collab_metrics.py` reads Claude Code session transcripts and reports how often the person took an offered option as it was, took it with additions, or answered outside the options, plus re-ask and rework rates. With `--history` it compares runs and flags what got worse. → [docs/metrics.md](docs/metrics.md)

```bash
python3 tools/collab_metrics.py ~/.claude/projects/<project> --days 14 --examples 10
```

## What is inside

| Path | Kind | Does |
|---|---|---|
| `skills/problem-scoping` | skill | one fixed loop per turn: questions that split the scope → search the record → narrow and structure → agree |
| `skills/tool-composition` | skill | find tools by output in `TOOLS.md`, chain backwards to what is available, fill gaps with a new tool first |
| `skills/decision-request` | skill | when to ask instead of assume; split what has to be decided; labelled options with real before/after examples |
| `skills/task-retro` | skill | at the end of a task: count corrections, classify the failure, at most three rule fixes that do not grow the rules |
| `hooks/planning_gate.py` | UserPromptSubmit, PreToolUse and Stop hook | reminds to scope a new problem first; refuses product edits without a plan that passed, a finished turn whose result was not compared with what was agreed, commits without the check you name, paid commands nobody approved, and hand-drawn diagrams. Each rule is off until it is set in `workflow.json` |
| `hooks/tools_first.py` | PreToolUse hook | refuses a new script or more than 10 screen steps by hand before the tool registry was opened, and a script without `input:` / `output:` |
| `hooks/decision_notice.py` | PostToolUse hook | shows the active decisions for the file being read or edited; `--check` finds broken decision links |
| `tools/direction_compare.py` | script | puts candidate directions side by side; refuses the table while a direction has no goal, evidence kind, cost or earlier decision |
| `tools/build_plan.py` | script | lists every screen, stored field and threshold with the person's decision behind it, marks the ones the assistant chose itself, and refuses to drop or change an agreed step without the person's approval |
| `tools/tool_registry.py` | script | builds `TOOLS.md`, tools grouped by output kind |
| `tools/collab_metrics.py` | script | acceptance, additions, off-list answers, re-ask and rework rates |
| `tools/selftest_all.py` | script | runs every tool's `--selftest` |
| `tools/rule_sources.py` | script | checks that every rule cites the person's words in `sources.md` or is marked `assistant judgment`; `--pairs` prints rule and quote side by side; files marked `rule-sources: exempt` (this kit's own skills) are counted, not checked |
| `CLAUDE.template.md` | rules | starting point for your `CLAUDE.md` |
| `examples/decisions/` | data | decision files with `applies_to`, `status` and replacement links |

How a task runs:

```
problem-scoping ──► tool-composition ──► work ──► selftest_all ──► task-retro
 agree on scope      find tools by          │       checks pass      ≤3 rule fixes,
 direction_compare   output; write a        │                        person approves
 (rework metric)     missing tool first;    │
                     build_plan             │
      ▲                    ▲                │
      └── planning_gate ───┴── refuses product edits, commits and paid runs that skipped a step
                                            │
                                            ▼
                        decision-request (labelled options → acceptance metric)
                        decision_notice  (active decisions for the file in hand)
```

## Install

Requirements: Python 3.9+ (standard library only), Claude Code.

```bash
git clone https://github.com/alexan10-kor/assistant-workflow ~/.claude/assistant-workflow
cp -r ~/.claude/assistant-workflow/skills/* ~/.claude/skills/
cp ~/.claude/assistant-workflow/CLAUDE.template.md ./CLAUDE.md    # then edit
```

Merge the hooks from [`settings.example.json`](settings.example.json) into `.claude/settings.json`, and copy [`workflow.example.json`](workflow.example.json) to `workflow.json` at your project root, keeping only the settings you have a file or a command for. Keep decisions in `decisions/` at your project root (`DECISIONS_DIR` changes it).

```bash
python3 ~/.claude/assistant-workflow/tools/selftest_all.py ~/.claude/assistant-workflow/tools ~/.claude/assistant-workflow/hooks
```

## Rules the tools enforce

- A tool outputs one kind of thing on its own and declares `input:` / `output:` in its header, so the next task finds it by output instead of writing it again.
- Look up the registry before writing a script. Doing the same thing by hand twice means it is time for a tool.
- Every tool carries a `--selftest` on synthetic input.
- What the person decided and what the assistant decided are never mixed: a stored field, a threshold or a screen without a decision behind it is labelled `assistant:` in the plan and in the report.
- A rule an assistant keeps forgetting becomes a gate, not a longer rule.
- A replaced decision is never shown as a rule; the active one names what it replaced.
- Retro fixes may not grow the rule files: a new sentence replaces an old one.
- Every rule names where it came from: the person's words, or `assistant judgment`. An assistant's inference cited to an unrelated quote is the failure this catches; later sessions would follow it as if the person had asked for it.

For a team where each person works with an assistant, see [team-ledger](https://github.com/alexan10-kor/team-ledger): delegation by reversibility, a computed "needs a look" list, close-out checks.

## License

MIT. See [LICENSE](LICENSE).
