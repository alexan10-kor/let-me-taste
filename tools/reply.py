#!/usr/bin/env python3
# input: what one step of the work found (rows JSON), or the draft of a reply with the output of the tools that ran before it; workflow.json
# output: reply part; what the person needs to see at that step, ready to paste, and what the draft still leaves out
"""The step just done decides what the reply looks like, and the tool of that step prints that part of the reply.

A page of rules about how to write a reply is read at the start and forgotten twenty steps later, when the reply is written. So the
form does not live in a rule. The last thing a tool prints is a part of the reply, already in its form, and the planning gate looks
whether it arrived. Several steps in one turn give one reply: the parts follow each other from the widest question to the narrowest,
because a wrong problem found under a finished screen costs the screen.

  discover     real cases and the ways in which they differ                           direction_compare.py problem.json
  define       what each cut would leave; then the problem and the intended outcome   direction_compare.py problem.json
  develop      the candidates, where they differ, what was built                      direction_compare.py problem.json
     plan      the problem and how it is solved, today and after, what I chose        build_plan.py plan.json
     result    before and now, where to look, only what is not as agreed              build_plan.py plan.json --verify   (replaces "plan")
  deliver      what was seen of the outcome, what was cut, what became the final one  direction_compare.py problem.json
  retro        what was corrected, what caused it, where it is fixed                  python3 reply.py retro rows.json
  question     one question; every answer shown on the same example                   next_question.py

  retro JSON   {rows[]{correction, cause, fix}}

A question that shows the candidates as its answers takes the place of their table. The words of a part may change; its content may not.

Words in your language: workflow.json {"reply": {"words": {"Problem": "Problema", "letters": "ABCD"}}}. --words prints every label to translate.
When you rename "Situation", put the new word in decisions.question too: the decision hook knows a question by it.
Your own script can print a part too: put it between the lines "[for the person: <step>]" and "[end of part]".

    python3 reply.py --check draft.md outputs.txt      what the draft leaves out of the parts in outputs.txt; exit code 1 if anything
    python3 reply.py --words                           every label, as JSON for workflow.json
    python3 reply.py --selftest
"""
import json
import os
import re
import sys
import tempfile

STEPS = ("discover", "define", "develop", "plan", "result", "deliver", "retro", "question")          # widest first; the question closes the reply
REPLACES = {"result": "plan"}
COLUMNS, HEADS = ("correction", "cause", "fix"), ("You corrected", "Cause", "Fixed where")
LABELS = ("Question", "Case", "What happened", "Nothing is left out yet.", "from", "If you keep", "Stays", "Goes", "Which one do you keep first? What goes is set aside with its reason and can come back.", "I would set these aside already. Tell me if you see it differently.", "What stands there", "Fits nowhere", "What stands in the wrong place, and is there one of these ways to divide that does not help you?", "Problem", "Who", "Intended outcome", "What will show it", "Enough", "Set aside", "Because",
          "Two of these are alike and one is not. Which one, and what makes it different?", "Candidate", "Comes from", "Good to know", "conflicts", "Built", "Which one is right is yours to judge.",
          "Seen", "tried on", "Final", "Taken from", "What was taken", "I recommend", "Solution", "What changes", "Today", "After", "What changed", "Before", "Now", "Look here", "Not as agreed", "Missing", "Only you can judge", "Look at", "Built as agreed", "Nothing visible changes", "I chose", "I also chose", "Not included",
          "You corrected", "Cause", "Fixed where", "Situation", "What happens", "You gain", "You pay", "My guess", "If you do not answer", "letters")
PRINTED = re.compile(r'\bline\("([^"]+)"|say\.get\("([^"]+)"|grid\(\(([^()]*)\)')
PART = re.compile(r"^\[for the person: (\w+)\]\n(.*?)\n\[end of part\]$", re.M | re.S)
RULER = re.compile(r"^\|(?:\s*:?-+:?\s*\|)+$")
LABEL = re.compile(r"^[^\s:|][^:|]{0,30}:\s+")
EXTRA = 600                 # what a draft may hold beyond its parts before it stops showing what differs (assistant judgment)
ROWS, CELL = 7, 120          # a table with more rows or longer cells is not read at a glance (assistant judgment)
WORD = re.compile(r"\w+")
HALF = .5          # share of the words of a piece that a reply in other words still holds: 0.54 and more in the one that did, below 0.5 for most pieces in replies that did not
PASTE = ("Put this part into the reply. Its words may change, its content may not: write it for somebody who reads only this message, and explain any name, number or word the person has not used. "
         "Show what differs and leave out the rest: when a difference can be seen, put the two pictures or the two excerpts next to each other instead of describing them. "
         "If something wider than this step is open or turned out wrong, put it above the part and say what has to be done again.")


def project_root():
    """The project folder: as Claude Code gives it to hooks, or the nearest folder above this one that holds workflow.json, or this one."""
    here = os.path.abspath(os.getcwd())
    above = [here]
    while os.path.dirname(above[-1]) != above[-1]:
        above.append(os.path.dirname(above[-1]))
    return os.environ.get("CLAUDE_PROJECT_DIR") or next((d for d in above if os.path.isfile(os.path.join(d, "workflow.json"))), here)


def words():
    """The labels in the person's language."""
    path = os.environ.get("WORKFLOW_CONFIG") or os.path.join(project_root(), "workflow.json")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return (json.load(f).get("reply") or {}).get("words") or {}


def flat(value):
    return " ".join(str(value or "").replace("|", "/").split())


def grid(heads, rows, say):
    """A table, or nothing when it has no rows."""
    return [] if not rows else ["", "| " + " | ".join(say.get(h, h) for h in heads) + " |", "|" + "---|" * len(heads)] + ["| " + " | ".join(map(flat, r)) + " |" for r in rows] + [""]


def line(label, value, say):
    return [f"{say.get(label, label)}: {flat(value)}"] if flat(value) else []


def chosen(rows, say):
    """What the assistant chose on its own, given with what is hard to take back first: a table to check at a glance, the rest by name."""
    return grid(("I chose", "Because"), rows[:ROWS], say) + line("I also chose", "; ".join(flat(r[0]) for r in rows[ROWS:]), say)


def part(step, lines):
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return f"\n{PASTE}\n[for the person: {step}]\n{body}\n[end of part]"


def heavy(name, rows):
    """What makes a table too much to check at a glance."""
    out = [f"{name}: {len(rows)} rows; keep the {ROWS} that decide something and name the rest in a line"] if len(rows) > ROWS else []
    return out + [f"{name}: {len(flat(c))} characters in one cell, at most {CELL}: {flat(c)[:50]}..." for r in rows for c in r if len(flat(c)) > CELL]


def same_answers(candidates, question):
    """Does the question already show these candidates as its answers?"""
    names = [squash(r.strip("| ").split(":")[0]) for r in candidates.splitlines()[1:] if r.startswith("|") and ":" in r and not RULER.match(r)]
    return sum(n in squash(question) for n in names if n) > 1


def found(outputs):
    """{step: body} of the last part each step printed, widest step first. A result takes the place of its plan, a question that of the candidates it asks about."""
    last = {}
    for text in outputs:
        for step, body in PART.findall(text):
            last.pop(REPLACES.get(step), None)
            last[step] = body
    if same_answers(last.get("develop", ""), last.get("question", "")):
        del last["develop"]
    return {s: last[s] for s in sorted(last, key=lambda s: STEPS.index(s) if s in STEPS else len(STEPS) - 1.5)}


def squash(text):
    return re.sub(r"[\s*`_]+", "", text or "").lower()


def pieces(body):
    """The content of a part, without its labels and column heads: every cell of its tables and every other line."""
    out, lines = [], [x.strip() for x in body.splitlines() if x.strip()]
    for i, text in enumerate(lines):
        if not text.startswith("|"):
            out.append(LABEL.sub("", text))
        elif not RULER.match(text) and not (i + 1 < len(lines) and RULER.match(lines[i + 1])):
            out += [c.strip() for c in text.strip("|").split("|") if c.strip()]
    return out


def stems(text):
    """The words of a text without their endings, so that a word in another form still counts."""
    return {w[:2] if re.search(r"[\u3040-\u9fff\uac00-\ud7a3]", w) else w[:5] for w in WORD.findall(text.lower())}


def arrived(piece, reply):
    """Is the content of a piece in the reply, in the same words or in others?"""
    want = stems(piece)
    here = len(want & stems(reply))
    return squash(piece) in squash(reply) or bool(want) and (here / len(want) >= HALF if len(want) > 3 else here == len(want))


def lacks(parts, reply, skipped=()):
    """What a reply leaves out of the parts, and parts in the wrong order."""
    text, out, at = squash(reply), [], {}
    for step, body in parts.items():
        if step in skipped:
            continue
        want = pieces(body)
        gone = [p for p in want if not arrived(p, reply)]
        out += [f"{step}: \"{gone[0][:80]}\"" + (f" and {len(gone) - 1} more" if gone[1:] else "") + " did not reach the person"] if gone else []
        others = squash(" ".join(b for s, b in parts.items() if s != step))
        own = [p for p in want if squash(p) not in others]          # two steps may show the same problem sentence; it says nothing about their order
        if not gone and own:
            at[step] = text.rfind(squash(own[-1])) if step == "question" else text.find(squash(max(own, key=len)))
    order = [s for s in at if at[s] >= 0]          # a part in other words has no place to compare
    out += [f"{b} stands before {a}; the wider step comes first" + (" and the question last" if b == "question" else "") for a, b in zip(order, order[1:]) if at[a] > at[b]]
    return out


def longer(parts, reply):
    """A draft that says much more than its parts: the difference drowns in it. Only asked of a draft; a finished reply is not held for its length."""
    more = len(flat(reply)) - len(flat(" ".join(parts.values())))
    return [f"{more} characters more than its parts (at most {EXTRA}): leave out what does not differ, and what the person did not ask for"] if parts and more > EXTRA else []


def compose(data, say):
    """(the part for a retro, which has no tool of its own, problems)"""
    rows = [[r.get(c) for c in COLUMNS] for r in data.get("rows") or []]
    out = [] if rows else ["rows: list at least one"]
    out += [f"rows {i}: {c} is empty" for i, r in enumerate(rows, 1) for c, v in zip(COLUMNS, r) if not flat(v)] + heavy("rows", rows)
    return part("retro", grid(HEADS, rows, say)), out


def selftest():
    say = {"Problem": "Problema", "Cause": "Causa"}
    retro, wrong = compose({"rows": [{"correction": "too long", "cause": "no limit", "fix": "reply.py"}]}, say)
    text = part("define", [*line("Problem", "people | leave", say), *line("Who", "new users", say), *grid(("Set aside", "Because"), [["paid users", "none yet"]], say)])
    plan, result = part("plan", ["Problem: a", "Solution: old way"]), part("result", ["Problem: a", "Solution: new way"])
    ask = part("question", ["Situation: today it is manual", *grid(("", "On Friday"), [["A. app picks", "one recipe comes up"], ["B. person picks", "nothing happens"]], {}), "Which one?"])
    both = found([text, plan, ask, result])
    good = "First, *people / leave*, for new users.\n\n| paid users | none yet |\n\nSolution: a, new way\n\nSituation: today it is manual\n| **A. app picks** | one recipe comes up |\n| B. person picks | nothing happens |\n\nWhich one?"
    ask_at = good.index("Situation")
    cases = [
        ("a draft that buries its part", [len(longer({"define": "x" * 300}, "y" * n)) for n in (900, 901)] + longer({}, "y" * 5000), [0, 1]),
        ("a full retro", (wrong, "| You corrected | Causa | Fixed where |" in retro), ([], True)),
        ("labels in the person's language", "Problema: people / leave" in text, True),
        ("an empty retro says what is missing", len(compose({}, {})[1]), 1),
        ("a row without its cause", compose({"rows": [{"correction": "x", "fix": "y"}]}, {})[1], ["rows 1: cause is empty"]),
        ("many choices: a short table and the rest by name", [len(chosen([[f"c{i}", "x"] for i in range(n)], {})) for n in (0, ROWS, ROWS + 2)] + chosen([[f"c{i}", "x"] for i in range(ROWS + 2)], {})[-1:], [0, ROWS + 4, ROWS + 5, "I also chose: c7; c8"]),
        ("a cell nobody reads at a glance", len(heavy("t", [["x" * (CELL + 1)]])), 1),
        ("too many rows", len(heavy("t", [["x"]] * (ROWS + 1))), 1),
        ("widest step first, the question last, a result instead of its plan", list(both), ["define", "result", "question"]),
        ("the last output of a step counts", found([plan, part("plan", ["Solution: b"])])["plan"], "Solution: b"),
        ("a part of a script of your own goes before the question", list(found([ask, part("release", ["Version: 2"])])), ["release", "question"]),
        ("labels and column heads are free", pieces(both["question"]), ["today it is manual", "A. app picks", "one recipe comes up", "B. person picks", "nothing happens", "Which one?"]),
        ("a time of day is not a label", pieces("at 10:30 it starts"), ["at 10:30 it starts"]),
        ("a reply with every part", lacks(both, good), []),
        ("one cell missing", lacks(both, good.replace("nothing happens", "")), ['question: "nothing happens" did not reach the person']),
        ("said in other words", len(lacks(both, good.replace("none yet", "later"))), 1),
        ("the same content in other words", lacks({"question": "| A. The lead sets the target and the team approves it | The lead sees that 56 people are needed and sets the amount and the range together |"},
                                                  "**A (my pick).** The lead sets the target, the team approves: seeing the 56 people needed, the lead can set amount and range at once"), []),
        ("another matter in some of the same words", len(lacks({"question": "| A. The lead sets the target and the team approves it | The lead sees that 56 people are needed and sets the amount and the range together |"},
                                                               "The team compared the plan with the result, and the lead writes a reason only for what differs.")), 1),
        ("candidates that the question asks about", list(found([part("develop", ["Problem: a", *grid(("Candidate", "Good to know"), [["Call them: by phone", "slow"], ["Mail them: a letter", "ignored"]], {})]),
                                                               part("question", grid(("Ana", "What happens"), [["A. Call them", "x"], ["B. Mail them", "y"]], {}))])), ["question"]),
        ("candidates that the question does not ask about", list(found([part("develop", grid(("Candidate", "Good to know"), [["Call them: by phone", "slow"], ["Mail them: a letter", "ignored"]], {})), ask])), ["develop", "question"]),
        ("a part left out with a reason", lacks(both, good.replace("nothing happens", ""), {"question"}), []),
        ("the question before the result", lacks(both, good[ask_at:] + "\n\n" + good[:ask_at]), ["question stands before result; the wider step comes first and the question last"]),
        ("nothing to show", lacks({}, "Yes."), []),
        ("two steps that share their longest sentence", lacks({"define": "Problem: people leave after a week\nWho: new users", "develop": "Problem: people leave after a week\nBuilt: a call"}, "people leave after a week, new users. a call"), []),
    ]
    here, used = os.path.dirname(os.path.abspath(__file__)), set()
    for tool in ("reply.py", "build_plan.py", "direction_compare.py", "next_question.py"):
        with open(os.path.join(here, tool), encoding="utf-8") as f:
            for one, other, heads in PRINTED.findall(f.read().split("def selftest")[0]):
                used |= {one or other, *re.findall(r'"([^"]+)"', heads)} - {""}
    cases.append(("--words names every label the tools print", sorted(used - set(LABELS)), []))
    env, was = {k: os.environ.pop(k, None) for k in ("CLAUDE_PROJECT_DIR", "WORKFLOW_CONFIG")}, os.getcwd()
    with tempfile.TemporaryDirectory() as d:
        deep = os.path.join(os.path.realpath(d), "app", "ui")
        os.makedirs(deep)
        with open(os.path.join(d, "workflow.json"), "w", encoding="utf-8") as f:
            json.dump({"reply": {"words": say}}, f)
        os.chdir(deep)
        cases.append(("a tool started in a folder of the project finds its settings", (project_root(), words()), (os.path.realpath(d), say)))
        os.chdir(was)
    os.environ.update({k: v for k, v in env.items() if v is not None})
    failed = [f"{name}: got {got!r}, expected {want!r}" for name, got, want in cases if got != want]
    for text in failed:
        print("FAIL:", text)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main(argv):
    if "--selftest" in argv:
        return selftest()
    if argv == ["--words"]:
        print(json.dumps({"reply": {"words": {**{k: "ABCDEFG" if k == "letters" else k for k in LABELS}, **words()}}}, ensure_ascii=False, indent=2))
        return 0
    if len(argv) == 3 and argv[0] == "--check":
        texts = [open(p, encoding="utf-8").read() for p in argv[1:]]
        problems = lacks(found(texts[1:]), texts[0]) + longer(found(texts[1:]), texts[0])
    elif len(argv) == 2 and argv[0] == "retro":
        with open(argv[1], encoding="utf-8") as f:
            text, problems = compose(json.load(f), words())
        if not problems:
            print(text)
    else:
        print(__doc__)
        return 2
    print(f"\n{len(problems)} problems", *("- " + p for p in problems), sep="\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
