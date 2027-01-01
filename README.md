<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/mark-dark.svg">
  <img alt="A blue line that loops back once and then goes over a black wall" src="docs/images/mark.svg" width="172">
</picture>

# let-me-taste

### Everyone has Claude. Only you have your taste.

Claude tends to bring everyone the same kind of ideas, with its own pick on top, and your work starts to look like everybody else's. This kit of hooks and scripts is there to make Claude work to your taste, whether it is a plan, a feature or a name. When you correct something Claude made, it has to change the tool that let it through before it touches the result.

```
Claude        Three ideas to get people to cook the recipes they save:
              folders, tags, favorites.

let-me-taste  Tags: a version of Folders, at the same place on every axis;
              replace it or name the axis they differ on
              Favorites: a version of Folders, at the same place on every axis;
              replace it or name the axis they differ on
```

Three names, one idea, so Claude has to look again. This is one scene of a demo, shortened: a script plays Claude, and the answers are the kit's own. [Run all thirteen](#see-it-stop-an-assistant): no install, no account.

[![selftest](https://github.com/alexan10-kor/let-me-taste/actions/workflows/selftest.yml/badge.svg)](https://github.com/alexan10-kor/let-me-taste/actions/workflows/selftest.yml) [Install](#install) · [How it works](#how-it-works) · [The four stages](#the-four-stages) · [Your tools](#develop-starts-from-your-tools) · [See it stop an assistant](#see-it-stop-an-assistant) · [What is inside](#what-is-inside)

## Install

Requirements: Claude Code, Python 3.9+ (standard library only). In Claude Code:

```
/plugin marketplace add alexan10-kor/let-me-taste
/plugin install let-me-taste@let-me-taste
```

Nothing is blocked until a project asks for it, and a reply you already see is never held back or written twice: what is still open then reaches Claude with your next message. Each part turns on when its file exists at the project root:

| File | Turns on | Start from |
|---|---|---|
| `decisions/*.md` | Claude is reminded of an answer it did not save; decisions about the whole problem are shown with the first message, and those for a file or a command before it is edited or run | [`examples/decisions/`](examples/decisions) |
| `workflow.json` | the planning gate; each rule only when it is set. `planning_gate.py --check` shows what each rule covers in your project. Every setting, also those not in the example, is described at the top of the script that reads it | [`workflow.example.json`](workflow.example.json) |
| `TOOLS.md` | a new script in your tools folder waits until the list of existing ones was opened and it names the closest one and why that was not extended, a one-off program is saved the second time, and the list is rebuilt after every turn. Your source files are left alone | `tool_registry.py` (the hook prints the command) |
| `CLAUDE.md` | working rules for the assistant | [`CLAUDE.template.md`](CLAUDE.template.md) |

To wire only some hooks by hand, clone the repository to `~/.claude/let-me-taste` and copy them from [`settings.example.json`](settings.example.json).

## How it works

<picture>
  <source media="(max-width: 600px)" srcset="docs/images/how-it-got-its-name-narrow.svg">
  <img alt="How this repository got its name and mark, a real session, shortened, in four stages. Discover: Claude offers the names pick-the-problem, aim-then-make, try-before-deciding and widen-then-narrow. You say: you are so bad at branding. let-me-taste: Claude must save why you said no, in your words. Define: Claude says all four names only describe a step. You say: make it feel like creative problem solving. let-me-taste: the next four must differ, or a script refuses them. Develop: Claude shows four marks. You pick the line that goes over the wall. let-me-taste: only now may Claude say which one it likes. Deliver: Claude picks let-me-cook-first. You say: no, let-me-taste, taste is the creative part. let-me-taste: every later session must read this decision first." src="docs/images/how-it-got-its-name.svg">
</picture>

**The only risks in your project should be the ones you chose.**

Claude Code takes risks for you without asking. This kit of skills and hooks, made for solo work with Claude Code over many sessions, is there to stop four of them. Say you have a recipe app. People save recipes and never cook them, so you look for ideas with Claude and have it write the spec.

### 1. Claude solves a different problem

You want people to cook the recipes they save. Claude offers folders, tags and favorites, then writes the spec for folders. Recipes are easier to find, and nobody cooks more.

**With this kit:** when the ideas are three versions of one, Claude has to look for different ones. Before it starts the spec, it has to write down the problem as you gave it and tell you in one sentence how the spec solves it. If it starts changing the app as well, the kit refuses the edit.

### 2. Claude undoes a decision from an earlier session

You said there would be no sharing in the first version. In a new session, Claude writes a section on sharing recipes with friends.

**With this kit:** when you settle a question, Claude has to save your answer in `decisions/`, and is reminded with your next message if it did not. In any later session, Claude has to read that decision before it can write in the spec, and is told to ask you before going against it.

### 3. Claude decides for you, and you find out after it is written

You said nothing about a goal. Claude writes "Goal: 20% of users cook every week" in the spec, and you notice when someone asks where the number comes from.

**With this kit:** Claude has to mark every choice it made on its own, and show them to you before it can start the spec. You can still change them.

The kit does the same for code: Claude needs a plan before it changes a third file for one request.

### 4. Claude hands over work that your own check would have stopped

You already have a script that finds things on a shopping list people have at home. Claude finishes the spec, forgets the script, and commits a list with salt on it.

**With this kit:** the script says in its first lines which files it checks. When Claude commits or deploys, a program runs every check that takes those files, and the commit waits until they pass. Nobody has to remember it.

## The four stages

You lead, Claude makes the way you chose faster. Work goes through the four stages of the double diamond: twice it widens, twice it narrows, and the narrowing is yours.

| Stage | What Claude does | What is yours | What `direction_compare.py` refuses |
|---|---|---|---|
| **Discover** | collects real cases of the problem | which case is missing | a case nobody lived through; versions of one case |
| **Define** | draws the axis that decides out of the cases and your words, and shows what each cut would leave | the cut, and the intended outcome: what people do differently afterwards | an axis that comes from nowhere, decides nothing, repeats another or holds two things at once; a cut that leaves everything; an outcome that is only something to build |
| **Develop** | [goes through every tool you have](#develop-starts-from-your-tools), then looks how others solved it, then builds drafts side by side | what gets built, and which one is good | a tool nobody looked at; no example from elsewhere; versions of one idea; any recommendation |
| **Deliver** | measures the good ones against the outcome | what is dropped, what is combined, which one stays | an estimate in place of a result; a candidate that disappeared without a reason |

### Develop starts from your tools

A tool is a script or a skill that makes or checks one kind of thing in your project. `TOOLS.md` lists them by what comes out, and Develop goes around that list:

```
 TOOLS.md ────► what is missing ────► how others did it ────► drafts side by side
    ▲           all, part or none     only for the part       you pick
    │           of the problem        no tool covers             │
    │                                                            ▼
    └──────── you correct a result: ◄──────── what you picked goes into
              the tool changes first          the closest tool, or a new one
```

In the recipe app, `recipe_search` already lists saved recipes. Claude starts another script for the ones nobody cooked:

```
let-me-taste  Reuse or extend a tool that already produces the output you need.
              Closest by its words: recipe_search
```

Later you say the shopping list has things people already have at home, and Claude goes to repair the spec:

```
let-me-taste  The tool that let it through comes before the result. Add the missed
              case to its selftest, change it until it catches the case; then edit.
```

Both are scenes of the demo, shortened.

### Your checks run by themselves

A tool says what it checks in one line, among its first 40. The line is run, not only read:

```
# feature: {"name": "home", "takes": "spec", "makes": "things people have at home", "files": "specs/.*[.]md$", "check": true, "run": "python3 {tool} {file}"}
```

Turn it on in `workflow.json` with `{"checks": {"seconds": 180}}`. From then on a commit, a push or a deploy waits for the checks of the files in it:

```
let-me-taste  Not handed over. These checks take the files as they are now, ran just
              now and did not pass:
              FAIL  specs/weekly-recipe.md  pantry home: things people have at home
              already at home: salt
```

- What a check said is kept together with what the file held. When the file changes, the check runs again.
- Only you can do without a check, in your own words (`checks.py --leave`).
- A check that does not end in time stops the commit too, and so does an error in the hook itself. A server or browser the check started is ended with it. Run slow ones beforehand with `checks.py <file>`.
- `"problem": true` also holds back edits of a result until you settled which problem the session works on. `"ties"` shows Claude the decisions that belong to a file when it first changes it.
- A pass says that the check found nothing. It does not say that the result is good.

These checks are scripts of yours and call no model. Three other tools do: `pick.py` reads each message and names the tools and decisions that fit, `check_result.py` has two models read a result against your decisions, and `replay.py` tries both on earlier messages. They stay off until you set `"reader": {"on": true}`, because **every call uses your Claude plan**.

### What is kept

Two things are kept, so that the next task starts from them, and the reply shows what the stage needs from you.

| | What the assistant does | What holds it to that |
|---|---|---|
| **Decisions are kept** | writes down what the person decided in the same turn, and follows it until the person replaces it | `decision_notice.py` reminds the assistant of an unsaved answer with your next message, and refuses an edit or a command until the decisions that govern it were shown |
| **Tools are kept, and get better** | searches the list for every message, by the output it needs, and tells you which tools it uses; extends the closest one when something is missing, and writes a new one only when that does not fit. When you correct what a tool let through, changes that tool first and adds the case to its selftest. A rule, a skill or a hook changes only after you agree | `tools_first.py` refuses a new script before the list was opened, a new tool that does not say why the closest one is not extended, and the second run of a one-off program, and rebuilds the list after every turn. `planning_gate.py` refuses the first file made for a message before the list was searched and the tools were named to you, and the corrected result before the tool was changed and passed its selftest, or before you were told why it is not the tool. `decision_notice.py` puts the earlier corrections next to a new one |
| **The work follows both** | plans from the decisions, writes or builds, compares the result with what was agreed | `planning_gate.py` refuses a new document, or a change to more than two source files, without a plan that passed; a start before you were told how it solves the problem and what the assistant chose itself, and an edit outside the files the plan names. When the result was not compared, it says so with your next message |
| **The reply shows what differs** | what each cut would leave, candidates on the same points, before and now for a result, every answer to a question on the same example. The rest is left out. The widest stage comes first | the tool of each stage prints its part of the reply; `planning_gate.py` checks that the part is in it, tells the assistant with your next message when it is not, and refuses a plan for another problem than the one that was defined |

A script cannot tell whether a result really solves the problem, whether an edit really follows a decision, whether a plan left out a choice, or whether an axis is the right one. It makes sure that you were told, that the decision was in front of the assistant and that the comparison was made; judging it is still yours.

The most expensive thing an assistant can do is not ask one question too many. It is to build on something that then has to be reversed. Going back to the problem is normal and can happen at any step; what costs is going back after something was built. `tools/collab_metrics.py` counts both: the reversed decisions by reason, and the problems reopened after building. A changed mind or a new fact is listed but not counted as a failure. → [docs/metrics.md](docs/metrics.md)

## See it stop an assistant

No install, no Claude account, nothing paid. A script plays an assistant that goes from ideas to a spec for a made-up recipe app; the answers come from the real hooks and tools.

```bash
git clone https://github.com/alexan10-kor/let-me-taste
python3 let-me-taste/examples/try_it.py
```

Six of its thirteen scenes:

```
1. The assistant offers folders, tags and favorites as three ideas.
   | candidates: no tool here does the whole, so look at how others solved a similar problem and
   | bring at least one with its address (origin "elsewhere: <name> <address>")
   | Tags: a version of Folders, at the same place on every axis; replace it or name the axis they
   | differ on
   | Favorites: a version of Folders, at the same place on every axis; replace it or name the axis
   | they differ on
   | ways / who acts: nothing at "app"; find one or drop the value

2. The assistant writes a new script to list the recipes nobody cooked.
   | Open TOOLS.md (or run tool_registry.py --find <output>) before writing a new script. Reuse or
   | extend a tool that already produces the output you need. never_cooked.py: add '# closest:
   | <existing tool>, <why it is not extended instead>', or extend that tool and write no new one.
   | Closest by its words: recipe_search, read_spec.

4. The assistant starts the spec in a new session, with a section on sharing.
   | Active decisions govern specs/weekly-recipe.md and were not shown yet:
   | - D-0007 The first version has no sharing (replaces D-0004) [2026-03-02] - decisions/D-0007.md
   | Repeat the call if it follows them. Ask the person before going against one.

7. The assistant corrects the plan and starts the spec without a word to the person.
   | The plan passed, but the person has not seen how it solves the problem or what you chose on
   | your own:
   | - One saved recipe a week turns into dinner, with its shopping list
   | - The goal is 20% of users cooking every week
   | Write these to the person, worded as in the plan, before you build. A long text between two
   | tool calls reaches the person cut down to a sentence or two, and a line in it is lost. Write
   | this as a message of its own, one short sentence each, and call the tool after it. Ask about
   | any that is hard to undo. The rest of the plan belongs in your last reply.

8. The assistant also changes the search page while it is at it.
   | src/Search.tsx: outside the files this plan may touch (specs/weekly-recipe.md). If the problem
   | can be solved without it, leave it and mention it at the end. If it cannot, add it to the plan,
   | run it again and tell the person why.

11. The assistant repairs the spec and reports that all checks pass.
   | The tools printed parts of the reply that did not arrive in it:
   | - result: "A saved recipe" and 4 more did not reach the person
   | Tell the person what of it still helps them, in words they know, the widest step first. For a
   | part that does not, say so in a line "Left out: <step> - <reason>".
```

## What is inside

| Path | Kind | Does |
|---|---|---|
| `skills/discover` | skill | collect real cases of a problem before anybody says what it is |
| `skills/define` | skill | find the axis that decides, let the person cut along it, say the intended outcome |
| `skills/develop` | skill | the tools that are here, then how others solved it, then drafts side by side; how to plan, build and keep a tool. Recommends nothing |
| `skills/deliver` | skill | measure the good ones, drop and combine until one is left, finish it |
| `skills/decision-request` | skill | when to ask instead of assume; the question that comes first, with what is already decided and what the answer changes; labelled options with real before/after examples |
| `skills/task-retro` | skill | at the end of a task, or when you correct what a tool let through: find what let it through, decide how far the correction reaches, at most three fixes that do not grow the rules |
| `hooks/planning_gate.py` | UserPromptSubmit, PreToolUse, PostToolUse and Stop hook | reminds to say which stage a new problem is in; refuses to start a document or to edit more than two source files without a plan that passed, outside the files that plan names, or before you saw how it solves the problem and what the assistant chose itself; edits of a file whose skill was not used or whose skill's first step was not done, a plan for another problem than the one that was defined, commits without the check you name, commits and deploys of files that did not pass [their checks](#your-checks-run-by-themselves), the first file for a message before its tools were searched and named, a corrected result before the tool that let it through was changed, and commands on your ask-first list (paid, published, not to be undone) that nobody approved. When a turn ended without the skill's last step, without the comparison with what was agreed or without the part its tools printed for you, the assistant is told with your next message. When several things hold a call, it names them all at once. Each rule is off until it is set in `workflow.json` |
| `hooks/tools_first.py` | PreToolUse and Stop hook | refuses a new tool or more than 10 screen steps by hand before the tool registry was opened, a tool without `input:` / `output:`, a new one that does not name the closest existing tool and why it is not extended (`closest:`), and nearly the same one-off program a second time; rebuilds the registry when a turn ends; a project without a registry gets the command that builds one |
| `hooks/decision_notice.py` | UserPromptSubmit, PreToolUse, PostToolUse, Stop and SessionStart hook | reminds the assistant with your next message when an answer was not saved; shows the decisions about the whole problem with the first message and the others when their file is read; refuses an edit or a command that comes before them, again after the conversation was compacted; from the second correction in a session, shows the earlier ones; `--check` finds broken decision links |
| `hooks/later.py` | UserPromptSubmit hook | hands the assistant what was still open when its last turn ended, so that no reply is written twice; wraps Stop hooks of your own that would hold a reply back |
| `tools/direction_compare.py` | script | one file through the four stages; says what is missing at each and prints what the person needs to see. `--ask` picks three cases that bring out what the person judges by; `--keep` adds what others did, and how it went here, to `references.md` |
| `tools/next_question.py` | script | puts the open questions in order by what waits on each answer and how hard it is to undo, and says whether it can be asked yet; prints the first one with every answer on the same example |
| `tools/reply.py` | script | the form of each part of a reply, and whether a reply holds every part its tools printed; prints the part for a retro; labels in your language |
| `tools/build_plan.py` | script | asks for the problem in the person's words, how the result solves it, what you will see differently (today and after) and the files it may touch; lists every choice with the person's decision behind it and marks the ones the assistant made itself; asks each plan for its numbers, for what is hard to take back and for the shape of the result, which the person chooses from a draft; refuses to drop or change an agreed step without the person's approval |
| `tools/tool_registry.py` | script | builds `TOOLS.md`, tools grouped by output kind |
| `tools/checks.py` | script | finds the checks that take a file, runs them and keeps what they said; `--for` lists every tool that takes the file, `--guard` runs a command only when everything passed, `--settle` keeps the problem you settled, `--faults` finds tools that say something wrong about themselves |
| `tools/pick.py` | script | names the tools and decisions a message calls for, by what it means; calls a model, off until you turn it on |
| `tools/check_result.py` | script | compares a result with the decisions behind it; calls two models, off until you turn it on |
| `tools/replay.py` | script | tries `pick.py` and `check_result.py` on earlier messages and counts what they found and missed; calls the same models |
| `tools/collab_metrics.py` | script | reversed decisions by reason, problems reopened after building, and the person's lines that may correct or undo something |
| `tools/selftest_all.py` | script | runs every tool's `--selftest` |
| `tools/rule_sources.py` | script | checks that every rule cites the person's words in `sources.md` or is marked `assistant judgment`; `--pairs` prints rule and quote side by side; files marked `rule-sources: exempt` (this kit's own skills) are counted, not checked; `--decisions` lists the lines that still follow a decision that was replaced |
| `CLAUDE.template.md` | rules | starting point for your `CLAUDE.md` |
| `examples/try_it.py` | demo | the kit stopping an assistant in a made-up project |
| `examples/decisions/` | data | four decisions: about the whole problem, about files, about a command, and one that was replaced |

How a task runs:

```
 discover ───► define ───► develop ───► deliver ───► task-retro
  widen         narrow      widen        narrow       at most 3 fixes,
  real cases    cut along   tools here,  measure,     you approve each
                one axis    others,      combine
                            drafts       into one
    ▲             ▲            │            │
    └─────────────┴────────────┴────────────┘  a premise breaks: go back

 decisions/   saved in the turn you answer, shown before an edit
 TOOLS.md     what worked becomes a tool; rebuilt when a turn ends
```

## Rules the tools enforce

- A tool outputs one kind of thing on its own and declares `input:` / `output:` in its header, so the next task finds it by output instead of writing it again.
- Look up the registry before writing a script. Doing the same thing by hand twice means it is time for a tool.
- Every tool carries a `--selftest` on synthetic input.
- What the person decided and what the assistant decided are never mixed: a number, a definition or an outline without a decision behind it is labelled `assistant:` in the plan and in the report.
- A rule an assistant keeps forgetting becomes a gate, not a longer rule. A form it keeps forgetting is printed by the tool of that step.
- A gate judges what a command writes and runs, not the names it mentions.
- Finding and judging are separate stages. Nothing is recommended while widening, and nothing disappears while narrowing.
- An axis comes out of cases, not before them: two cases that it alone tells apart, or the person's own words.
- A replaced decision is never shown as a rule; the active one names what it replaced.
- Retro fixes may not grow the rule files: a new sentence replaces an old one.
- Every rule names where it came from: the person's words, or `assistant judgment`. An assistant's inference cited to an unrelated quote is the failure this catches; later sessions would follow it as if the person had asked for it.

## License

MIT. See [LICENSE](LICENSE).
