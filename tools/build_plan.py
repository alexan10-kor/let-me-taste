#!/usr/bin/env python3
# input: plan JSON (requests, choices, a verdict for each agreed step, excluded, done_when), the agreed Markdown documents, workflow.json
# output: build plan; every choice with the person's decision behind it or marked as the assistant's own, and every agreed step that would be dropped or changed
"""Before building, look both ways: does each thing you will build have a decision behind it, and does each decision have a thing that builds it?

An assistant that stores a new field, picks a threshold or adds a screen without saying so has made a product decision
silently. This tool lists every such choice and refuses the plan until each has the person's words, a decision id, or
the label "assistant: <reason>". The assistant's own choices are printed first and go into the report.

The other direction matters as much. An assistant once built a screen after a 17-step flow had been agreed, never put the
flow in its plan, and 4 steps came out as agreed. So the tool looks for numbered "step" tables in the planning folder by
itself, asks for a verdict on every row, and refuses a change to an agreed step that the person has not approved.

JSON fields
  requests[]   {quote (the person's words), source}
  choices[]    {kind: screen | stored data | threshold | behavior | copy, what,
                basis: a decision id, the person's words in "quotes", or "assistant: <reason>"}
  no_stored_data, no_threshold   a reason, when the plan really adds none of that kind
  excluded[]   what will not be built
  done_when[]  how to tell it is finished
  docs_folder  folder with the planning documents, relative to the project root
  agreed[]     {file, steps{heading{number{text, verdict, builds, check, basis}}}, unused_headings{heading: reason}}; --skeleton writes it
               verdict  same (give builds and check) | outside (a person does it outside the product; quote that row in basis)
                        changed | dropped (needs a decision id, or the person's "words" saved in docs_folder; "assistant: ..." is refused)
  unused_docs{file: reason}, no_agreed_docs   when they apply
  tests[]      commands to run after building; "check" is text from a passing line of their output

A cited decision id is looked up the same way as in direction_compare.py. Exit code 1 while anything is missing.

    python3 build_plan.py --skeleton flow.md      every agreed row of a document, ready for "agreed"
    python3 build_plan.py plan.json               before building
    python3 build_plan.py plan.json --verify      after building: run the tests and look for each step's check
    python3 build_plan.py --selftest
"""
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from direction_compare import RECORD_ID, filled, load_config, project_root, record_finder  # noqa: E402

KINDS = ("screen", "stored data", "threshold", "behavior", "copy")
OWN = re.compile(r"^assistant:\s*\S", re.I)
QUOTE = re.compile(r"[\"“][^\"”]{2,}[\"”]")
VERDICTS = ("same", "outside", "changed", "dropped")
STEP_COLUMNS = ("step", "no.", "#")
MIN_ROWS = 5          # a shorter step table is treated as explanation when looking for agreed documents
TEST_SECONDS = 300    # time limit for one test command
BAD_LINE = re.compile(r"\bfail|\berror", re.I)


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


def squash(s):
    return unicodedata.normalize("NFC", re.sub(r"\s+", "", str(s or ""))).lower()


def numbered(text):
    """Tables with a step column and lists numbered 1..n: [{heading, kind, rows{number: text}}]. A repeated heading gets " (2)"."""
    out, heading, lines, code, i = [], "top", text.split("\n"), False, 0

    def add(kind, rows):
        if len(rows) > 1 and sorted(rows) == list(range(1, len(rows) + 1)):
            n = sum(x["heading"].split(" (")[0] == heading for x in out) + 1
            out.append({"heading": heading + (f" ({n})" if n > 1 else ""), "kind": kind, "rows": {str(k): v for k, v in rows.items()}})

    while i < len(lines):
        line = lines[i]
        if line.lstrip().startswith("```"):
            code = not code
        elif not code and re.match(r"#+ ", line):
            heading = line.lstrip("# ").strip()
        elif not code and line.startswith("|") and i + 1 < len(lines) and re.match(r"\|[-| :]+\|\s*$", lines[i + 1]):
            head, rows, i = [c.strip() for c in line.strip().strip("|").split("|")], {}, i + 2
            at = next((k for k, h in enumerate(head) if h.lower() in STEP_COLUMNS), None)
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if at is not None and len(cells) == len(head) and cells[at].isdigit():
                    n = int(cells[at])
                    rows[n] = " | ".join(filter(None, [rows.get(n), *(c for k, c in enumerate(cells) if k != at)]))
                i += 1
            add("table", rows)
            continue
        elif not code and re.match(r"1\. ", line):
            rows = {}
            while i < len(lines) and (m := re.match(r"(\d+)\. (.*)", lines[i])):
                rows[int(m.group(1))] = m.group(2).strip()
                i += 1
            add("list", rows)
            continue
        i += 1
    return out


def documents(folder, root):
    return {unicodedata.normalize("NFC", str(p.relative_to(root))): p.read_text(encoding="utf-8", errors="ignore")
            for p in sorted(folder.rglob("*.md")) if ".git" not in p.parts}


def skeleton(name, text):
    return {"file": name, "unused_headings": {}, "steps": {x["heading"]: {n: {"text": row, "verdict": "", "builds": "", "check": "", "basis": ""}
                                                                          for n, row in x["rows"].items()} for x in numbered(text)}}


def agreed_rows(plan):
    return [(h, n, r) for x in plan.get("agreed") or [] for h, rows in (x.get("steps") or {}).items() for n, r in rows.items()]


def check_agreed(plan, root, find=None):
    """Agreed documents missing from the plan, and agreed steps that would be changed without the person's approval."""
    folder = Path(root) / str(plan.get("docs_folder") or "")
    if not filled(plan.get("docs_folder")) or not folder.is_dir():
        return ["docs_folder: name the folder with the planning documents, relative to the project root"]
    docs, out = documents(folder, Path(root)), []
    used = {unicodedata.normalize("NFC", str(x.get("file"))): x for x in plan.get("agreed") or []}
    unused = {unicodedata.normalize("NFC", k): v for k, v in (plan.get("unused_docs") or {}).items()}
    for name, text in docs.items():
        big = [f"'{x['heading']}' {len(x['rows'])} rows" for x in numbered(text) if x["kind"] == "table" and len(x["rows"]) >= MIN_ROWS]
        if big and name not in used and not filled(unused.get(name)):
            out.append(f"{name}: it sets out steps but is not in the plan ({', '.join(big)}). Put it in agreed, or give a reason in unused_docs")
    if not used and not filled(plan.get("no_agreed_docs")):
        out.append("agreed: list the documents to follow, or give a reason in no_agreed_docs")
    if used and not plan.get("tests"):
        out.append("tests: list the commands that will check the agreed steps after building")
    said = squash("".join(docs.values()))

    def approved(basis):
        return not OWN.match(basis) and (any(not find or find(i) for i in RECORD_ID.findall(basis))
                                         or any(squash(m[1:-1]) in said for m in QUOTE.findall(basis)))
    for name, x in used.items():
        if name not in docs:
            out.append(f"{name}: not in docs_folder")
            continue
        have, given = {y["heading"]: y["rows"] for y in numbered(docs[name])}, x.get("steps") or {}
        out += [f"{name} '{h}': {len(have[h])} agreed rows are not in the plan. Add them to steps, or give a reason in unused_headings"
                for h in have if h not in given and not filled((x.get("unused_headings") or {}).get(h))]
        out += [f"{name} '{h}': no such heading in the document" for h in given if h not in have]
        for h in (h for h in given if h in have):
            out += [f"'{h}' {n}: not in the plan. {have[h][n][:60]}" for n in have[h] if n not in given[h]]
            for n, r in given[h].items():
                where, verdict, basis = f"'{h}' {n}", r.get("verdict"), str(r.get("basis") or "").strip()
                if n not in have[h] or squash(r.get("text")) != squash(have[h][n]):
                    out.append(f"{where}: differs from the document. If the document changed, run --skeleton again")
                elif verdict not in VERDICTS:
                    out.append(f"{where}: give a verdict ({', '.join(VERDICTS)})")
                elif verdict == "same" and not (filled(r.get("builds")) and filled(r.get("check"))):
                    out.append(f"{where}: give builds and check")
                elif verdict == "outside" and not any(squash(m[1:-1]) in squash(have[h][n]) for m in QUOTE.findall(basis)):
                    out.append(f"{where}: quote the words of that row that put it outside the product")
                elif verdict in ("changed", "dropped") and not approved(basis):
                    out.append(f"{where}: an agreed step would be {verdict} without a decision or the person's saved words. Ask before building")
    return out


def verify(plan, root):
    """Run the tests; a "same" step passes when its check appears in a passing line. ([(heading, number, row, ok)], problems)"""
    lines, out = [], []
    for command in plan.get("tests") or []:
        try:
            r = subprocess.run(shlex.split(command), cwd=root, capture_output=True, text=True, timeout=TEST_SECONDS, stdin=subprocess.DEVNULL)
            lines += r.stdout.splitlines()
            out += [f"test failed (exit {r.returncode}): {command}"] if r.returncode else []
        except (OSError, subprocess.TimeoutExpired) as e:
            out.append(f"test could not run: {command} ({type(e).__name__})")
    rows = []
    for h, n, r in agreed_rows(plan):
        want = str(r.get("check") or "")
        ok = r.get("verdict") != "same" or bool(want) and any(want in line and not BAD_LINE.search(line.replace(want, "")) for line in lines)
        rows.append((h, n, r, ok))
        if not ok:
            out.append(f"'{h}' {n}: '{want}' is not in any passing line. {str(r.get('text'))[:60]}")
    return rows, out


def agreed_table(rows):
    """Steps that are not built as agreed come first. Whether a check covers the whole step is for a reader to judge."""
    def cell(s):
        return str(s or "").replace("|", "/")
    state = {True: ", checked", False: ", NOT checked", None: ""}
    out = ["| Step | Agreed | Verdict | Builds / basis |", "|---|---|---|---|"]
    for h, n, r, ok in sorted(rows, key=lambda x: x[2].get("verdict") == "same" and x[3] is not False):
        same = r.get("verdict") == "same"
        test = f" (test: {cell(r.get('check'))})" if same and ok is not None else ""
        out.append(f"| {cell(h)} {n} | {cell(r.get('text'))[:80]} | {cell(r.get('verdict'))}{state[ok] if same else ''} | {cell(r.get('builds') or r.get('basis'))}{test} |")
    return "\n".join(out)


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
    text = "# Flow\n\n## Steps\n\n| Step | Who | What |\n|---|---|---|\n" + "".join(
        f"| {n} | {'lead' if n < 5 else 'staff on site'} | job {n} |\n" for n in range(1, 6)) + "\n### First run\n\n1. extract\n2. review\n"
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "plan").mkdir()
        (d / "plan/flow.md").write_text(text, encoding="utf-8")
        (d / "plan/chat.md").write_text("> leave the third for later\n", encoding="utf-8")
        (d / "t.py").write_text("print('ok | one')\nprint('FAIL | two')\n", encoding="utf-8")

        def plan(row=None, **change):
            x = skeleton("plan/flow.md", text)
            for rows in x["steps"].values():
                for r in rows.values():
                    r.update(verdict="same", builds="screen", check="one")
            if row:
                x["steps"]["Steps"][row].update(change)
            return {"docs_folder": "plan", "agreed": [x], "tests": [f"{shlex.quote(sys.executable)} t.py"]}

        def bad(p):
            return len(check_agreed(p, d, lambda rid: rid == "D-0001"))
        no_row, no_list = plan(), plan()
        del no_row["agreed"][0]["steps"]["Steps"]["3"], no_list["agreed"][0]["steps"]["First run"]
        cases += [
            ("tables and lists are both read", [(x["heading"], len(x["rows"])) for x in numbered(text)], [("Steps", 5), ("First run", 2)]),
            ("every agreed row in the plan", bad(plan()), 0),
            ("agreed document left out", bad({"docs_folder": "plan"}), 2),
            ("document set aside with a reason", bad({"docs_folder": "plan", "unused_docs": {"plan/flow.md": "other product"}, "no_agreed_docs": "first build"}), 0),
            ("no docs_folder", bad({}), 1),
            ("one row left out", bad(no_row), 1),
            ("a whole list left out", bad(no_list), 1),
            ("changed on the assistant's own say", bad(plan("3", verdict="changed", basis="assistant: faster")), 1),
            ("words the person never said", bad(plan("3", verdict="dropped", basis='"drop the third"')), 1),
            ("dropped with the person's saved words", bad(plan("3", verdict="dropped", basis='"leave the third for later"')), 0),
            ("changed with a decision id", bad(plan("3", verdict="changed", basis="D-0001")), 0),
            ("outside, quoting the row", bad(plan("5", verdict="outside", basis='"staff on site"')), 0),
            ("outside without the row's words", bad(plan("5", verdict="outside", basis='"by hand"')), 1),
            ("document changed since", bad(plan("2", text="old")), 1),
            ("no check", bad(plan("2", check="")), 1),
            ("checked by a passing line", len(verify(plan(), d)[1]), 0),
            ("a failing line does not count", len(verify(plan("2", check="two"), d)[1]), 1),
            ("test command missing", len(verify({**plan(), "tests": ["no-such-command"]}, d)[1]), 8),
        ]
    failed = [f"{name}: got {got!r}, expected {want!r}" for name, got, want in cases if got != want]
    for line in failed:
        print("FAIL:", line)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main(argv):
    if "--selftest" in argv:
        return selftest()
    after, argv = "--verify" in argv, [a for a in argv if a != "--verify"]
    root = Path(project_root()).resolve()
    if len(argv) == 2 and argv[0] == "--skeleton":
        path = Path(argv[1]).resolve()
        print(json.dumps(skeleton(unicodedata.normalize("NFC", str(path.relative_to(root))), path.read_text(encoding="utf-8")), ensure_ascii=False, indent=1))
        return 0
    if len(argv) != 1:
        print(__doc__)
        return 2
    with open(argv[0], encoding="utf-8") as f:
        plan = json.load(f)
    find = record_finder(load_config())
    problems = check(plan, find) + check_agreed(plan, root, find)
    rows = [(*r, None) for r in agreed_rows(plan)]
    if after:
        rows, missed = verify(plan, root)
        problems += missed
    print(table(plan), *(["", agreed_table(rows)] if rows else []), sep="\n")
    choices = plan.get("choices") or []
    counts = ", ".join(f"{sum(r[2].get('verdict') == v for r in rows)} {v}" for v in VERDICTS)
    print(f"\n{len(choices)} choices, {sum(map(own, choices))} made by the assistant; {len(rows)} agreed steps ({counts}); {len(problems)} problems",
          *("- " + p for p in problems), sep="\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
