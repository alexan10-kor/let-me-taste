#!/usr/bin/env python3
# input: plan JSON (requests, choices, excluded, done_when), workflow.json
# output: build plan; every choice with the person's decision behind it or marked as the assistant's own
"""Before building, separate what the person decided from what the assistant is deciding.

An assistant that stores a new field, picks a threshold or adds a screen without saying so has made a product decision
silently. This tool lists every such choice and refuses the plan until each has the person's words, a decision id, or
the label "assistant: <reason>". The assistant's own choices are printed first and go into the report.

JSON fields
  requests[]   {quote (the person's words), source}
  choices[]    {kind: screen | stored data | threshold | behavior | copy, what,
                basis: a decision id, the person's words in "quotes", or "assistant: <reason>"}
  no_stored_data, no_threshold   a reason, when the plan really adds none of that kind
  excluded[]   what will not be built
  done_when[]  how to tell it is finished

A cited decision id is looked up the same way as in direction_compare.py. Exit code 1 while anything is missing.

    python3 build_plan.py plan.json
    python3 build_plan.py --selftest
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from direction_compare import RECORD_ID, filled, load_config, record_finder  # noqa: E402

KINDS = ("screen", "stored data", "threshold", "behavior", "copy")
OWN = re.compile(r"^assistant:\s*\S", re.I)
QUOTE = re.compile(r"[\"“][^\"”]{2,}[\"”]")


def own(choice):
    return bool(OWN.match(str(choice.get("basis") or "")))


def check(plan, find=None):
    out = [f"{k}: list at least one" for k in ("requests", "choices", "excluded", "done_when") if not plan.get(k)]
    out += ["requests: give both quote and source" for r in plan.get("requests") or [] if not filled(r.get("quote")) or not filled(r.get("source"))]
    choices = plan.get("choices") or []
    for c in choices:
        name, basis = c.get("what") or "unnamed choice", str(c.get("basis") or "")
        if c.get("kind") not in KINDS or not filled(c.get("what")):
            out.append(f"{name}: give kind ({', '.join(KINDS)}) and what")
        ids = RECORD_ID.findall(basis)
        if not (own(c) or ids or QUOTE.search(basis)):
            out.append(f"{name}: no basis. Cite a decision id or the person's words, or write 'assistant: <reason>'")
        if find and not own(c):
            out += [f"{name}: {i} is not in the record" for i in ids if not find(i)]
    for kind, key in (("stored data", "no_stored_data"), ("threshold", "no_threshold")):
        if not any(c.get("kind") == kind for c in choices) and not filled(plan.get(key)):
            out.append(f"{kind}: list what is added, or give a reason in {key}")
    return out


def table(plan):
    def cell(s):
        return str(s or "").replace("|", "/").replace("\n", " ")
    rows = ["| Kind | What | Basis |", "|---|---|---|"]
    return "\n".join(rows + [f"| {cell(c.get('kind'))} | {cell(c.get('what'))} | {cell(c.get('basis'))} |"
                             for c in sorted(plan.get("choices") or [], key=lambda c: not own(c))])


def selftest():
    def count(basis, kind="behavior", **k):
        plan = {"requests": [{"quote": "build it", "source": "chat"}], "excluded": ["x"], "done_when": ["y"], "no_stored_data": "none",
                "no_threshold": "none", "choices": [{"kind": kind, "what": "undo button", "basis": basis}], **k}
        return len(check(plan, lambda rid: rid == "D-0001"))
    cases = [
        ("decision id", count("D-0001"), 0),
        ("decision id that does not exist", count("D-0042"), 1),
        ("the person's words", count('"an undo button or so"'), 0),
        ("the assistant's own choice with a reason", count("assistant: no design yet"), 0),
        ("the assistant's own choice without a reason", count("assistant:"), 1),
        ("no basis", count("obvious"), 1),
        ("stored data not mentioned", count("D-0001", no_stored_data=""), 1),
        ("stored data listed", count("D-0001", kind="stored data", no_stored_data=""), 0),
        ("unknown kind", count("D-0001", kind="magic"), 1),
        ("empty plan", len(check({})), 6),
        ("own choices come first", table({"choices": [{"basis": "D-0001"}, {"basis": "assistant: x"}]}).splitlines()[2].endswith("assistant: x |"), True),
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
        plan = json.load(f)
    problems = check(plan, record_finder(load_config()))
    print(table(plan))
    choices = plan.get("choices") or []
    print(f"\n{len(choices)} choices, {sum(map(own, choices))} made by the assistant, {len(problems)} problems", *("- " + p for p in problems), sep="\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
