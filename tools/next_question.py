#!/usr/bin/env python3
# input: open questions JSON (per question: what its answer changes, how hard it is to undo, where it was looked up, the answers known so far with evidence)
# output: next question; which open question comes first and why, whether it can be answered yet or something has to be found first, and the question as the person gets it, every answer on the same example
"""Decide what to ask next, and whether there is enough to choose or something has to be found first.

Asking one question per message only helps when it is the right one. The order does not need past data; it follows from what waits
on each answer. A question that other questions wait on comes before them; among the rest, the one with the most waiting on it comes
first, then the one that is hard to undo.

The same idea says whether it is time to narrow or to widen. When the answers can be put in order for a reason somebody can check, narrow:
ask with that recommendation. When they cannot, widen: find other answers, or the fact that separates the ones you have. A single
known answer always looks like the first one, so it never counts as an order. Candidates of the Develop stage have no order at all:
which one is right is not known before it was tried, so a question about them carries no recommendation.

JSON: {"questions": [...]}, each
  id, question
  changes    ids of other questions, or pieces of work, that turn out differently depending on the answer. Empty: do not ask it
  undo       easy | hard
  looked     where you looked for the answer before asking the person (decisions, code, earlier sessions, the web)
  answers[]  {text, evidence ("measured: ...", "source: ...", "code: ...", "told: ...", "judgment: ..." or "unconfirmed: ..."), first (true on the one you would recommend),
              then (what the example looks like with this answer), gain, cost}
  situation  who is affected, where, how it works today, what is already decided about it
  example    one real case ("Friday, one saved recipe"). Every answer is shown on it, because answers with an example each cannot be compared
  no_answer  what you do meanwhile if the person does not answer
  candidates true when the answers are candidates of the Develop stage; none of them may then be "first"
  answer     set once it is settled; the question then leaves the order
  before     why this one goes before an equal one, when nothing else separates them

The first question with two or more answers needs situation, example, then, gain, cost and no_answer; the others wait. It is printed as a part of the reply (reply.py).

    python3 next_question.py questions.json          # exit code 1 while the list cannot be ordered
    python3 next_question.py --selftest
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from direction_compare import CHECKABLE, filled  # noqa: E402
from reply import flat, grid, heavy, line, part, words  # noqa: E402

UNDO = ("easy", "hard")


def waiting(q, by_id):
    """Everything that waits on this answer, directly or through another open question."""
    seen, todo = set(), list(q.get("changes") or [])
    while todo:
        item = todo.pop()
        if item not in seen:
            seen.add(item)
            todo += (by_id[item].get("changes") or []) if item in by_id else []
    return seen


def order(questions):
    """(open questions in the order to ask them, what is wrong with the list)."""
    left = [q for q in questions if not filled(q.get("answer"))]
    by_id, out = {q.get("id"): q for q in left}, []
    for q in left:
        name = q.get("id") or q.get("question") or "unnamed question"
        out += [f"{name} / {k}: empty" for k in ("id", "question") if not filled(q.get(k))]
        if not q.get("changes"):
            out.append(f"{name} / changes: nothing depends on the answer, so do not ask it")
        if q.get("undo") not in UNDO:
            out.append(f"{name} / undo: {' or '.join(UNDO)}")
        if not q.get("looked"):
            out.append(f"{name} / looked: search the record, the code and earlier sessions before asking the person")
        if q.get("id") in waiting(q, by_id):
            out.append(f"{name} / changes: it waits on itself; split it into the part that comes first and the part that follows")
    return sorted(left, key=lambda q: rank(q, by_id)), out


def rank(q, by_id):
    """Sort key: most waiting on it (so always before a question that waits on it), then hard to undo, then a stated reason."""
    return -len(waiting(q, by_id)), q.get("undo") != "hard", not filled(q.get("before"))


def step(q):
    """("widen" or "narrow", why)."""
    answers = q.get("answers") or []
    if q.get("candidates"):
        return "widen", "these are candidates; the person says which to build, and trying them shows which one is right"
    if len(answers) < 2:
        return "widen", f"{len(answers) or 'no'} answer{'' if len(answers) == 1 else 's'} known; a single one always looks first. Find clearly different ones"
    first = [a for a in answers if a.get("first")]
    if len(first) != 1:
        return "widen", "nothing puts one answer before the others. Find the fact that separates them, and ask the person for it only if it is theirs to know"
    if not CHECKABLE.match(str(first[0].get("evidence") or "")):
        return "widen", f"\"{first[0].get('text')}\" comes first on {str(first[0].get('evidence') or 'no evidence').split(':')[0]} alone. Find something that can be checked, or tell the person it is your guess"
    return "narrow", f"\"{first[0].get('text')}\" comes first ({first[0]['evidence']}). Ask with it as the recommendation"


def asked(q):
    """What the person needs to answer it, as far as the list does not say it."""
    name, answers = q.get("id") or "unnamed question", q.get("answers") or []
    if len(answers) < 2:
        return []
    out = [f"{name} / {k}: empty" for k in ("situation", "example", "no_answer") if not filled(q.get(k))]
    out += [f"{name} / {a.get('text')} / {k}: empty" for a in answers for k in ("then", "gain", "cost") if not filled(a.get(k))]
    out += [f"{name} / {a.get('text')} / first: candidates are not recommended; say what differs" for a in answers if q.get("candidates") and a.get("first")]
    return out + heavy(name, [[a.get(k) for k in ("text", "then", "gain", "cost")] for a in answers])


def for_person(q, say):
    """The question as the person gets it: the situation, every answer on the same example, one recommendation, the question."""
    answers, letters = q.get("answers") or [], say.get("letters") or "ABCDEFG"
    kind, why = step(q)
    named = [f"{letters[i]}. {flat(a.get('text'))}" for i, a in enumerate(answers[:len(letters)])]
    lines = line("Situation", q.get("situation"), say)
    if len(answers) > 1:
        best = next((i for i, a in enumerate(answers) if a.get("first")), None)
        lines += grid((flat(q.get("example")), "What happens", "You gain", "You pay"), [[n, a.get("then"), a.get("gain"), a.get("cost")] for n, a in zip(named, answers)], say)
        if kind == "narrow":
            lines += line("I recommend", f"{letters[best]}, {str(answers[best]['evidence']).split(':', 1)[1].strip()}", say)
        elif best is not None:
            lines += line("My guess", f"{letters[best]}, {(str(answers[best].get('evidence') or '') + ':').split(':')[1].strip() or '-'}", say)
        lines += line("If you do not answer", q.get("no_answer"), say) + [""]
    return part("question", lines + [flat(q.get("question"))])


def report(questions, say=None):
    ranked, problems = order(questions)
    if not ranked:
        return "No open question. Go on with the work.", problems
    by_id = {q.get("id"): q for q in ranked}
    if len(ranked) > 1 and rank(ranked[0], by_id) == rank(ranked[1], by_id):
        problems.append(f"{ranked[0].get('id')} and {ranked[1].get('id')} cannot be put in order: find out what waits on each and which is harder to undo, or say in \"before\" why one goes first")
    problems += asked(ranked[0])
    kind, why = step(ranked[0])
    top = waiting(ranked[0], by_id)
    lines = [f"Next: {ranked[0].get('id')} {ranked[0].get('question')}", f"First because {len(top)} thing{'s wait' if len(top) != 1 else ' waits'} on it ({', '.join(sorted(top))}); {ranked[0].get('undo')} to undo",
             f"{kind.capitalize()}: {why}"]
    if ranked[1:]:
        lines += ["", "After it: " + ", ".join(f"{q.get('id')} {q.get('question')}" for q in ranked[1:])]
    return "\n".join(lines + ([] if problems else [for_person(ranked[0], say or {})])), problems


def selftest():
    def q(name, *changes, **k):
        return {"id": name, "question": name.lower() + "?", "changes": list(changes), "undo": "easy", "looked": ["decisions"], **k}

    def first(*qs):
        return order(qs)[0][0]["id"]

    def wrong(*qs):
        return len(report(qs)[1])
    known = [{"text": "a", "evidence": "source: D-0001", "first": True}, {"text": "b", "evidence": "judgment: x"}]
    full = [{**a, "then": a["text"] + " happens", "gain": "g", "cost": "c"} for a in known]
    ready = {"situation": "today it is manual", "example": "Friday, one saved recipe", "no_answer": "I wait"}
    shown = report([q("A", "x", answers=full, **ready)])[0]
    cases = [
        ("a question others wait on comes first", first(q("COLOR", "page"), q("AUDIENCE", "COLOR")), "AUDIENCE"),
        ("even when more waits on the later one", first(q("LAYOUT", "p1", "p2", "p3"), q("AUDIENCE", "LAYOUT")), "AUDIENCE"),
        ("the most waiting on it", first(q("A", "x"), q("B", "x", "y")), "B"),
        ("hard to undo breaks a tie", first(q("A", "x"), q("B", "y", undo="hard")), "B"),
        ("a settled question leaves the order", first(q("A", "B", answer="yes"), q("B", "x")), "B"),
        ("equal questions cannot be ordered", wrong(q("A", "x"), q("B", "y")), 1),
        ("a stated reason orders them", (wrong(q("A", "x"), q("B", "y", before="z")), first(q("A", "x"), q("B", "y", before="z"))), (0, "B")),
        ("nothing waits on it", wrong(q("A")), 1),
        ("asked without looking", wrong(q("A", "x", looked=[])), 1),
        ("two questions that wait on each other", wrong(q("A", "B"), q("B", "A")) > 0, True),
        ("one known answer is not an order", step(q("A", "x", answers=known[:1]))[0], "widen"),
        ("no answer stands out", step(q("A", "x", answers=[{**known[0], "first": False}, known[1]]))[0], "widen"),
        ("first on judgment alone", step(q("A", "x", answers=[{**known[0], "evidence": "judgment: x"}, known[1]]))[0], "widen"),
        ("first for a reason that can be checked", step(q("A", "x", answers=known))[0], "narrow"),
        ("nothing left to ask", report([q("A", "x", answer="yes")])[0].startswith("No open question"), True),
        ("answers that cannot be compared yet", wrong(q("A", "x", answers=known)), 9),
        ("a question waiting for its turn needs no example yet", wrong(q("A", "B", answers=full, **ready), q("B", "x", answers=known)), 0),
        ("every answer on the same example", "| Friday, one saved recipe | What happens | You gain | You pay |" in shown and "| A. a | a happens | g | c |\n| B. b | b happens | g | c |" in shown, True),
        ("the recommendation, then the question last", shown.strip().splitlines()[-4:], ["I recommend: A, D-0001", "If you do not answer: I wait", "", "a?", "[end of part]"][-4:]),
        ("a guess is called a guess", "My guess: B, x" in report([q("A", "x", answers=[full[0] and {**full[0], "first": False}, {**full[1], "first": True}], **ready)])[0], True),
        ("candidates are asked about without a recommendation", [x in report([q("A", "x", candidates=True, answers=[{**a, "first": False} for a in full], **ready)])[0] for x in ("recommend", "guess", "| B. b |")], [False, False, True]),
        ("a candidate put first", wrong(q("A", "x", candidates=True, answers=full, **ready)), 1),
        ("letters and labels in the person's language", "| 가. a |" in report([q("A", "x", answers=full, **ready)], {"letters": "가나"})[0], True),
        ("an open question is shown as it is", report([q("A", "x")])[0].endswith("[for the person: question]\na?\n[end of part]"), True),
    ]
    failed = [f"{name}: got {got!r}, expected {want!r}" for name, got, want in cases if got != want]
    for line in failed:
        print("FAIL:", line)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main(argv):
    if "--selftest" in argv:
        return selftest()
    if len(argv) != 1:
        print(__doc__)
        return 2
    with open(argv[0], encoding="utf-8") as f:
        text, problems = report(json.load(f).get("questions") or [], words())
    print(text)
    print(f"\n{len(problems)} problems", *("- " + p for p in problems), sep="\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
