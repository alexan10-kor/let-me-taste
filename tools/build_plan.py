#!/usr/bin/env python3
# input: plan JSON (the problem, how it is solved, what will look different, the files it may touch, requests, choices, a verdict for each agreed step, excluded, done_when), the agreed Markdown documents, workflow.json
# output: build plan; the problem and how the result solves it, every choice with the person's decision behind it or marked as the assistant's own, and every agreed step that would be dropped or changed; then the part of it the person needs
"""Before building, look both ways: does each thing you will build have a decision behind it, and does each decision have a thing that builds it?

The commonest way to waste a build is to solve something other than the problem the person has. So a plan starts with that
problem, in the person's words or a decision, and one sentence on how the result solves it for them. The planning gate holds the
build until the person was shown that sentence, and holds edits outside the files the plan names.

An assistant that picks a limit, adds something others will build on, or settles the outline of a report without saying so
has made the person's decision silently. This tool lists every such choice and refuses the plan until each has the person's
words, a decision id, or the label "assistant: <reason>". The assistant's own choices are printed first and go into the report.

The other direction matters as much. A long procedure that was agreed in a document and never put in the plan comes out
different, and nobody chose that. So the tool looks for numbered "step" tables in the project's documents by itself, asks for
a verdict on every row, and refuses a change to an agreed step that the person has not approved.

And a result can follow every agreed step and still be the wrong kind of result: a form where the person expected a
conversation, a list of findings where they expected an answer. So its basic shape is shown to the person before it is filled in.

JSON fields
  problem      {text (who has it and what they cannot do), basis: a decision id or the person's words in "quotes"}; "assistant: ..." is refused
  solution     one sentence: what will be different for them once this is built
  changes[]    {what, before, after, where}: what the person will see or use differently, one line each: how it is today ("nothing" when it is new) and how it
               will be, for the one who uses it; for a document, what can be read, decided or done with it, not that the file exists. This is where a wrong
               problem shows while it is still cheap. After building, "after" says how it really is and "where" names the
               place to look at: a file or folder that exists, or an address. no_changes: a reason, when nothing anybody sees changes
  files[]      patterns of the files the plan may touch, relative to the project root: "src/signup/**"
  requests[]   {quote (the person's words), source}
  choices[]    {kind (a word of your own, or one of the three below), what,
                basis: a decision id, the person's words in "quotes", or "assistant: <reason>"}
               Three kinds are asked for in every plan, because they are the ones that get chosen without a word:
                 number   a limit, a period, an amount, a version
                 lasting  what others will build on or what is hard to take back: stored data, an interface, a definition, a promise
                 shape    the basic form of what people will see or use: the layout of a screen, the outline of a document, an example
                          call. "assistant: ..." is refused, and "shown" names the file with the draft the person saw
  no_number, no_lasting, no_shape   a reason, when the plan really has none of that kind
  excluded[]   what will not be built
  done_when[]  how to tell it is finished
  docs_folder  folder with the documents that were agreed, relative to the project root (default: the whole project)
  agreed[]     {file, steps{heading{number{text, verdict, builds, check, basis}}}, unused_headings{heading: reason}}; --skeleton writes it
               verdict  same (give builds and check) | outside (a person does it outside the product; quote that row in basis)
                        changed | dropped (needs a decision id, or the person's "words" saved in docs_folder; "assistant: ..." is refused)
  unused_docs{file: reason}, no_agreed_docs   when they apply
  tests[]      commands to run after building (a test run, a query, a search in the document); "check" is text from a passing line of their
               output. A step no command can check gets "read: <what to look at>"; it is listed for a person to read, never as checked

An agreed table is one with a column named step, no. or #, or whose first column counts 1, 2, 3, whatever its heading and language
(with "step_columns" in workflow.json: one that has such a column).

A plan or document that lies in another repository is checked against that repository.
A cited decision id is looked up the same way as in direction_compare.py. Exit code 1 while anything is missing.

A project that writes its plans in its own words names them in workflow.json, fields, kinds, verdicts and "assistant" alike:
  {"plan": {"names": {"<your word>": "problem", "<your word>": "same"}, "step_columns": ["<heading>"], "bad_line": "<regex of a failing line in your tests>"}}

    python3 build_plan.py --skeleton flow.md      every agreed row of a document, ready for "agreed"
    python3 build_plan.py plan.json               before building
    python3 build_plan.py plan.json --verify      after building: run the tests and look for each step's check
    python3 build_plan.py --selftest
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from direction_compare import alone, filled, load_config, project_root, record_finder, record_id  # noqa: E402
from reply import chosen, flat, grid, heavy, line, part, words  # noqa: E402

ASKED = {"number": "a limit, a period, an amount, a version", "lasting": "what others will build on or what is hard to take back",
         "shape": "the basic form of what people will see or use"}
OLDER = {"threshold": "number", "stored data": "lasting", "layout": "shape", "no_threshold": "no_number", "no_stored_data": "no_lasting", "no_layout": "no_shape", "mockup": "shown"}
OWN = re.compile(r"^assistant:\s*\S", re.I)
QUOTE = re.compile("[\"“„«「『][^\"“”»」』]{2,}[\"“”»」』]")
READ = re.compile(r"^read:\s*\S", re.I)
VERDICTS = ("same", "outside", "changed", "dropped")
STEP_COLUMNS = ("step", "no.", "#")
OWN_COLUMNS = []      # "step_columns" of the project; with them only a table that has such a column sets out steps
SKIP_DIRS = {"node_modules", "vendor", "venv", "site-packages"}
ADDRESS = re.compile(r"^[a-z][a-z0-9+.-]+:", re.I)
MOST_NAMED = 5        # documents outside the plan named one by one when it does not say where the agreed ones are
MIN_ROWS = 5          # a shorter step table is treated as explanation when looking for agreed documents
TEST_SECONDS = 300    # time limit for one test command
BAD_LINE = re.compile(r"\bfail|\berror", re.I)
NONE_BAD = re.compile(r"\b(?:0|no) (?:fail\w*|errors?)", re.I)     # "12 passed, 0 failed" is a passing line
LIST_ITEM = re.compile(r" {0,3}(\d+)[.)] +(.*)")
OF_THE_DOCUMENT = {"steps": 2, "unused_headings": 1, "unused_docs": 1}      # so many levels of keys below these are headings, numbers and files, not fields


def own_words(value, names, keep=0):
    """The plan with the project's words for fields, kinds, verdicts and "assistant" replaced by the ones used here."""
    if isinstance(value, list):
        return [own_words(v, names) for v in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for key, v in value.items():
        key = key if keep else names.get(key, key)
        if key in ("kind", "verdict"):
            v = names.get(v, v)
        elif key == "basis" and isinstance(v, str) and names.get(v.partition(":")[0].strip()):
            v = names[v.partition(":")[0].strip()] + ":" + v.partition(":")[2]
        out[key] = own_words(v, names, keep - 1 if keep else OF_THE_DOCUMENT.get(key, 0))
    return out


def modern(plan):
    """The plan with the names of earlier versions replaced."""
    def renamed(d):
        return {OLDER.get(k, k): v for k, v in d.items()}
    return {**renamed(plan), "choices": [{**renamed(c), "kind": OLDER.get(c.get("kind"), c.get("kind"))} for c in plan.get("choices") or []]}


def own(choice):
    return bool(OWN.match(str(choice.get("basis") or "")))


def check(plan, find=None):
    out = [f"{k}: list at least one" for k in ("files", "requests", "choices", "excluded", "done_when") if not plan.get(k)]
    problem = plan.get("problem") if isinstance(plan.get("problem"), dict) else {}
    basis = str(problem.get("basis") or "")
    ids = record_id().findall(basis)
    if not filled(problem.get("text")) or own(problem) or not (ids or QUOTE.search(basis)):
        out.append("problem: say who has it and what they cannot do, and cite the person's words or a decision. If they never said it, ask before you plan")
    out += [f"problem: {i} is not in the record" for i in ids if find and not find(i)]
    if not filled(plan.get("solution")):
        out.append("solution: say in one sentence what will be different for the people who have the problem")
    changes = plan.get("changes") or []
    if not changes and not filled(plan.get("no_changes")):
        out.append("changes: list what the person will see or use differently, each before and after, or give a reason in no_changes")
    out += [f"changes / {c.get('what') or 'unnamed'} / {k}: empty" for c in changes for k in ("what", "before", "after") if not filled(c.get(k))]
    out += [f"changes / {c.get('what')} / after: says where it is, not what is different for the one who uses it" for c in changes
            if any(os.path.basename(str(p)) in str(c.get("after")) for p in [c.get("where"), *(plan.get("files") or [])] if filled(p) and "." in os.path.basename(str(p)) and "*" not in str(p))]
    out += heavy("changes", [[c.get(k) for k in ("what", "before", "after")] for c in changes])
    out += ["requests: give both quote and source" for r in plan.get("requests") or [] if not filled(r.get("quote")) or not filled(r.get("source"))]
    choices = plan.get("choices") or []
    for c in choices:
        name, basis = c.get("what") or "unnamed choice", str(c.get("basis") or "")
        if not filled(c.get("kind")) or not filled(c.get("what")):
            out.append(f"{name}: give kind and what")
        ids = record_id().findall(basis)
        if not (own(c) or ids or QUOTE.search(basis)):
            out.append(f"{name}: no basis. Cite a decision id or the person's words, or write 'assistant: <reason>'")
        if find and not own(c):
            out += [f"{name}: {i} is not in the record" for i in ids if not find(i)]
    for kind, meaning in ASKED.items():
        if not any(c.get("kind") == kind for c in choices) and not filled(plan.get("no_" + kind)):
            out.append(f"{kind}: list {meaning}, or give a reason in no_{kind}")
    return out


def check_shape(plan, root):
    """The person chose the basic form of the result after seeing a draft of it."""
    shapes = [c for c in plan.get("choices") or [] if c.get("kind") == "shape"]
    out = [f"{c.get('what')}: the shape is not the assistant's choice. Show a draft (a mockup, an outline, an example) and ask" for c in shapes if own(c)]
    return out + [f"{c.get('what')}: name the file with the draft the person saw in shown" for c in shapes
                  if not c.get("shown") or not (Path(root) / str(c["shown"])).is_file()]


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
            at = next((k for k, h in enumerate(head) if h.lower() in (OWN_COLUMNS or STEP_COLUMNS)), len(head) if OWN_COLUMNS else 0)
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if len(cells) == len(head) > at and cells[at].isdigit():
                    n = int(cells[at])
                    rows[n] = " | ".join(filter(None, [rows.get(n), *(c for k, c in enumerate(cells) if k != at)]))
                i += 1
            add("table", rows)
            continue
        elif not code and (m := LIST_ITEM.match(line)) and m.group(1) == "1":
            rows, n = {}, 0
            while i < len(lines):
                m, rest = LIST_ITEM.match(lines[i]), lines[i].strip()
                if m and int(m.group(1)) == n + 1:
                    n += 1
                    rows[n] = m.group(2).strip()
                elif rest and lines[i][:1].isspace():          # a wrapped line or a detail of the item above
                    rows[n] += " " + rest
                elif rest:
                    break
                i += 1
            add("list", rows)
            continue
        i += 1
    return out


def documents(folder, root):
    return {unicodedata.normalize("NFC", str(p.relative_to(root))): p.read_text(encoding="utf-8", errors="ignore")
            for p in sorted(folder.rglob("*.md")) if not any(part in SKIP_DIRS or part.startswith(".") for part in p.relative_to(root).parts)}


def skeleton(name, text):
    return {"file": name, "unused_headings": {}, "steps": {x["heading"]: {n: {"text": row, "verdict": "", "builds": "", "check": "", "basis": ""}
                                                                          for n, row in x["rows"].items()} for x in numbered(text)}}


def agreed_rows(plan):
    return [(h, n, r) for x in plan.get("agreed") or [] for h, rows in (x.get("steps") or {}).items() for n, r in rows.items()]


def check_agreed(plan, root, find=None):
    """Agreed documents missing from the plan, and agreed steps that would be changed without the person's approval."""
    folder = Path(root) / str(plan.get("docs_folder") or "")
    if not folder.is_dir():
        return [f"docs_folder: {plan['docs_folder']} is not a folder of this project"]
    docs, out = documents(folder, Path(root)), []
    used = {unicodedata.normalize("NFC", str(x.get("file"))): x for x in plan.get("agreed") or []}
    unused = {unicodedata.normalize("NFC", k): v for k, v in (plan.get("unused_docs") or {}).items()}
    for name, text in docs.items():
        big = [f"'{x['heading']}' {len(x['rows'])} rows" for x in numbered(text) if x["kind"] == "table" and len(x["rows"]) >= MIN_ROWS]
        if big and name not in used and not filled(unused.get(name)):
            out.append(f"{name}: it sets out steps but is not in the plan ({', '.join(big)}). Put it in agreed, or give a reason in unused_docs")
    if len(out) > MOST_NAMED and not plan.get("docs_folder"):
        out = [f"docs_folder: {len(out)} documents of this project set out steps ({', '.join(line.split(':')[0] for line in out[:2])}, ...). Name the folder with the ones that were agreed for this work"]
    if not used and not filled(plan.get("no_agreed_docs")):
        out.append("agreed: list the documents to follow, or give a reason in no_agreed_docs")
    if any(r.get("verdict") == "same" and not READ.match(str(r.get("check"))) for _, _, r in agreed_rows(plan)) and not plan.get("tests"):
        out.append("tests: list the commands that will check the agreed steps after building")
    said = squash("".join(docs.values()))

    def approved(basis):
        return not OWN.match(basis) and (any(not find or find(i) for i in record_id().findall(basis))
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


def bad_line(text, more=""):
    return bool(BAD_LINE.search(NONE_BAD.sub("", text)) or more and re.search(more, text, re.I))


def verify(plan, root, more=""):
    """Run the tests; a "same" step passes when its check appears in a passing line. ([(heading, number, row, ok)], problems)"""
    lines, out = [], []
    for command in plan.get("tests") or []:
        try:
            r = subprocess.run(command, shell=True, cwd=root, capture_output=True, text=True, timeout=TEST_SECONDS, stdin=subprocess.DEVNULL)
            lines += (r.stdout + "\n" + r.stderr).splitlines()
            out += [f"test failed (exit {r.returncode}): {command}"] if r.returncode else []
        except (OSError, subprocess.TimeoutExpired) as e:
            out.append(f"test could not run: {command} ({type(e).__name__})")
    rows = []
    for h, n, r in agreed_rows(plan):
        want = str(r.get("check") or "")
        ok = r.get("verdict") != "same" or bool(READ.match(want)) or bool(want) and any(want in line and not bad_line(line.replace(want, ""), more) for line in lines)
        rows.append((h, n, r, ok))
        if not ok:
            out.append(f"'{h}' {n}: '{want}' is not in any passing line. {str(r.get('text'))[:60]}")
    return rows, out


def check_places(plan, root):
    """After building: is there a place where the person can look at each change?"""
    return [f"changes / {c.get('what')} / where: name the file, folder or address where the person can see it" + (f"; {c['where']} does not exist" if filled(c.get("where")) else "")
            for c in plan.get("changes") or [] if not filled(c.get("where")) or not (ADDRESS.match(str(c["where"])) or (Path(root) / re.sub(r":\d+$", "", str(c["where"]))).exists())]


def for_person(plan, rows, after, say):
    """The plan as the person gets it: is it the right problem, what will look different, what did the assistant choose. The result only says what differs:
    before and now, and what is not as agreed. The problem and the choices were shown with the plan, which the gate makes sure of."""
    problem = plan.get("problem") if isinstance(plan.get("problem"), dict) else {}
    changes, mine = plan.get("changes") or [], sorted((c for c in plan.get("choices") or [] if own(c)), key=lambda c: c.get("kind") not in ("lasting", "number"))
    lines = [] if after else line("Problem", problem.get("text"), say) + line("Solution", plan.get("solution"), say)
    if after:
        lines += grid(("What changed", "Before", "Now", "Look here"), [[c.get(k) for k in ("what", "before", "after", "where")] for c in changes], say)
        same = [(h, n, r, ok) for h, n, r, ok in rows if r.get("verdict") == "same"]
        lines += grid(("Not as agreed", "Missing"), [[f"{h} {n}: {r.get('text')}", r.get("check")] for h, n, r, ok in same if not ok], say)
        lines += grid(("Only you can judge", "Look at"), [[f"{h} {n}: {r.get('text')}", str(r.get("check"))[5:]] for h, n, r, ok in same if ok and READ.match(str(r.get("check")))], say)
        lines += line("Built as agreed", f"{sum(ok and not READ.match(str(r.get('check'))) for h, n, r, ok in same)}/{len(same)}", say) if same else []
    else:
        lines += grid(("What changes", "Today", "After"), [[c.get(k) for k in ("what", "before", "after")] for c in changes], say)
    lines += line("Nothing visible changes", plan.get("no_changes"), say) if not changes else []
    if after:
        return part("result", lines)
    lines += chosen([[c.get("what"), str(c.get("basis")).split(":", 1)[1].strip()] for c in mine], say)
    return part("plan", lines + line("Not included", ", ".join(map(flat, plan.get("excluded") or [])), say))


def repository(path):
    """The root for a plan or document: this project when the file is in it or in no repository, else the repository it lies in."""
    here, path = Path(project_root()).resolve(), Path(path).resolve()
    return here if here in path.parents else next((p for p in path.parents if (p / ".git").exists()), here)


def agreed_table(rows):
    """Steps that are not built as agreed come first. Whether a check covers the whole step is for a reader to judge."""
    def cell(s):
        return str(s or "").replace("|", "/")
    state = {True: ", checked", False: ", NOT checked", None: ""}
    out = ["| Step | Agreed | Verdict | Builds / basis |", "|---|---|---|---|"]
    for h, n, r, ok in sorted(rows, key=lambda x: x[2].get("verdict") == "same" and x[3] is not False):
        same = r.get("verdict") == "same"
        by_eye = same and bool(READ.match(str(r.get("check"))))
        test = f" (test: {cell(r.get('check'))})" if same and ok is not None and not by_eye else ""
        out.append(f"| {cell(h)} {n} | {cell(r.get('text'))[:80]} | {cell(r.get('verdict'))}{', to be read: ' + cell(r['check'])[5:].strip() if by_eye else state[ok] if same else ''} | {cell(r.get('builds') or r.get('basis'))}{test} |")
    return "\n".join(out)


def summary(plan):
    """The lines the planning gate reads; one line each."""
    def line(value):
        return " ".join(str(value or "").split())
    return "\n".join([f"Problem: {line((plan.get('problem') or {}).get('text') if isinstance(plan.get('problem'), dict) else '')}", f"Solution: {line(plan.get('solution'))}",
                      f"Files: {', '.join(map(line, plan.get('files') or []))}", f"Not included: {', '.join(map(line, plan.get('excluded') or []))}", ""])


def table(plan):
    def cell(s):
        return str(s or "").replace("|", "/").replace("\n", " ")
    rows = ["| Kind | What | Basis |", "|---|---|---|"]
    return "\n".join(rows + [f"| {cell(c.get('kind'))} | {cell(c.get('what'))} | {cell(c.get('basis'))} |"
                             for c in sorted(plan.get("choices") or [], key=lambda c: not own(c))])


def selftest():
    def count(basis, kind="behavior", **k):
        plan = {"problem": {"text": "people cannot undo a delete", "basis": "D-0001"}, "solution": "a delete can be taken back", "files": ["src/**"],
                "requests": [{"quote": "build it", "source": "chat"}], "excluded": ["x"], "done_when": ["y"], "no_lasting": "none", "no_changes": "none",
                "no_number": "none", "no_shape": "none", "choices": [{"kind": kind, "what": "undo button", "basis": basis}], **k}
        return len(check(modern(plan), lambda rid: rid == "D-0001"))
    cases = [
        ("decision id", count("D-0001"), 0),
        ("decision id that does not exist", count("D-0042"), 1),
        ("the person's words", count('"an undo button or so"'), 0),
        ("the assistant's own choice with a reason", count("assistant: no design yet"), 0),
        ("the assistant's own choice without a reason", count("assistant:"), 1),
        ("no basis", count("obvious"), 1),
        ("something lasting not mentioned", count("D-0001", no_lasting=""), 1),
        ("something lasting listed", count("D-0001", kind="lasting", no_lasting=""), 0),
        ("a kind under its earlier name", count("D-0001", kind="stored data", no_lasting=""), 0),
        ("a reason under its earlier name", len(check(modern({"no_threshold": "x"}))), 10),
        ("no problem", count("D-0001", problem=None), 1),
        ("a problem the assistant made up", count("D-0001", problem={"text": "the form is ugly", "basis": "assistant: it looks old"}), 1),
        ("a problem in the person's words", count("D-0001", problem={"text": "people leave", "basis": '"they leave before the first order"'}), 0),
        ("no word on how it is solved", count("D-0001", solution=""), 1),
        ("no files", count("D-0001", files=[]), 1),
        ("the summary keeps each part on one line", summary({"problem": {"text": "a\nb"}, "solution": "c", "files": ["x/**", "y"], "excluded": ["z"]}).splitlines(), ["Problem: a b", "Solution: c", "Files: x/**, y", "Not included: z"]),
        ("a kind of your own", count("D-0001", kind="claim"), 0),
        ("no kind", count("D-0001", kind=""), 1),
        ("empty plan", len(check({})), 11),
        ("no word on what looks different", count("D-0001", no_changes=""), 1),
        ("a change without how it is today", count("D-0001", changes=[{"what": "delete", "after": "undo for ten seconds"}]), 1),
        ("a change that only names its file", count("D-0001", no_changes="", files=["specs/undo.md"], changes=[{"what": "the spec", "before": "nothing", "after": "specs/undo.md, one page"}]), 1),
        ("a change before and after", count("D-0001", no_changes="", changes=[{"what": "delete", "before": "gone at once", "after": "undo for ten seconds"}]), 0),
        ("own choices come first", table({"choices": [{"basis": "D-0001"}, {"basis": "assistant: x"}]}).splitlines()[2].endswith("assistant: x |"), True),
    ]
    text = "# Flow\n\n## Steps\n\n| Step | Who | What |\n|---|---|---|\n" + "".join(
        f"| {n} | {'lead' if n < 5 else 'staff on site'} | job {n} |\n" for n in range(1, 6)) + "\n### First run\n\n1. extract\n2. review\n"
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "plan").mkdir()
        (d / "plan/flow.md").write_text(text, encoding="utf-8")
        (d / "plan/chat.md").write_text("> leave the third for later\n", encoding="utf-8")
        (d / "t.py").write_text("import sys\nprint('ok | one')\nprint('FAIL | two')\nprint('three: 4 passed, 0 failed', file=sys.stderr)\n", encoding="utf-8")

        def plan(row=None, **change):
            x = skeleton("plan/flow.md", text)
            for rows in x["steps"].values():
                for r in rows.values():
                    r.update(verdict="same", builds="screen", check="one")
            if row:
                x["steps"]["Steps"][row].update(change)
            return {"docs_folder": "plan", "agreed": [x], "tests": [f'cd plan && "{sys.executable}" ../t.py']}

        def bad(p):
            return len(check_agreed(p, d, lambda rid: rid == "D-0001"))

        def many():
            with tempfile.TemporaryDirectory() as other:
                for n in range(MOST_NAMED + 1):
                    Path(other, f"{n}.md").write_text(text, encoding="utf-8")
                return [line.split(":")[0] for line in check_agreed({}, other)]

        def shape(**k):
            return len(check_shape(modern({"choices": [{"kind": "shape", "what": "answer first, charts after", "basis": "D-0001", "shown": "plan/flow.md", **k}]}), d))
        shown = {"problem": {"text": "people cannot undo"}, "solution": "a delete can be taken back", "changes": [{"what": "delete", "before": "gone at once", "after": "undo for ten seconds", "where": "src/undo.ts"}],
                 "choices": [{"what": "ten seconds", "basis": "assistant: no design yet"}, {"what": "a button", "basis": "D-0001"}], "excluded": ["a bin"]}
        row2 = plan()["agreed"][0]["steps"]["Steps"]["2"]["text"].replace("|", "/")
        no_row, no_list = plan(), plan()
        del no_row["agreed"][0]["steps"]["Steps"]["3"], no_list["agreed"][0]["steps"]["First run"]
        cases += [
            ("tables and lists are both read", [(x["heading"], len(x["rows"])) for x in numbered(text)], [("Steps", 5), ("First run", 2)]),
            ("every agreed row in the plan", bad(plan()), 0),
            ("agreed document left out", bad({"docs_folder": "plan"}), 2),
            ("document set aside with a reason", bad({"docs_folder": "plan", "unused_docs": {"plan/flow.md": "other product"}, "no_agreed_docs": "first build"}), 0),
            ("no docs_folder: the whole project is searched", bad({}), 2),
            ("many documents and no docs_folder", many(), ["docs_folder", "agreed"]),
            ("a docs_folder that is not there", bad({"docs_folder": "nowhere"}), 1),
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
            ("a passing line that says 0 failed, on the error stream", len(verify(plan("2", check="three"), d)[1]), 0),
            ("a step a person has to read", (len(verify(plan("2", check="read: the tone"), d)[1]), "same, to be read: the tone" in agreed_table(verify(plan("2", check="read: the tone"), d)[0])), (0, True)),
            ("a table that counts, in another language", [len(x["rows"]) for x in numbered("| Schritt | Was |\n|---|---|\n| 1 | a |\n| 2 | b |\n")], [2]),
            ("a table that does not count", numbered("| Year | Orders |\n|---|---|\n| 2024 | 10 |\n| 2025 | 12 |\n"), []),
            ("a list with wrapped lines and gaps", numbered("1) first\n   and more\n\n2) second\n\nText\n")[0]["rows"], {"1": "first and more", "2": "second"}),
            ("quotation marks of other languages", [len(QUOTE.findall(s)) for s in ("„ja, gern“", "「はい、これで」", "«oui, celui»", "“fine by me”")], [1, 1, 1, 1]),
            ("shape chosen from a draft", shape(), 0),
            ("shape on the assistant's own say", shape(basis="assistant: simple"), 1),
            ("shape without a draft", shape(shown="none.html"), 1),
            ("a place to look at", [len(check_places({"changes": [{"what": "x", "where": w}]}, d)) for w in ("plan/flow.md", "plan/flow.md:3", "http://127.0.0.1:80/", "plan/none.md", "")], [0, 0, 0, 1, 1]),
            ("the plan as the person gets it", for_person(shown, [], False, {}).splitlines()[3:], ["Problem: people cannot undo", "Solution: a delete can be taken back", "", "| What changes | Today | After |", "|---|---|---|",
                "| delete | gone at once | undo for ten seconds |", "", "| I chose | Because |", "|---|---|", "| ten seconds | no design yet |", "", "Not included: a bin", "[end of part]"]),
            ("the result says only what is not as agreed", [x for x in for_person(shown, verify(plan("2", check="two"), d)[0], True, {}).splitlines() if "agreed" in x or "Steps" in x or "undo for" in x],
                ["| delete | gone at once | undo for ten seconds | src/undo.ts |", "| Not as agreed | Missing |", f"| Steps 2: {row2} | two |", "Built as agreed: 6/7"]),
            ("a step only the person can judge", "| Steps 2: " + row2 + " | the tone |" in for_person(shown, verify(plan("2", check="read: the tone"), d)[0], True, {}), True),
            ("test command missing", len(verify({**plan(), "tests": ["no-such-command"]}, d)[1]), 8),
        ]
    names = {"problema": "problem", "texto": "text", "base": "basis", "eu": "assistant", "escolhas": "choices", "tipo": "kind", "guardado": "lasting", "seguido": "agreed", "passos": "steps", "estado": "verdict", "igual": "same"}
    mine = own_words({"problema": {"texto": "x", "base": "D-0001"}, "escolhas": [{"tipo": "guardado", "base": "eu: no table yet"}], "seguido": [{"passos": {"texto": {"1": {"texto": "igual", "estado": "igual"}}}}]}, names)
    cases.append(("a plan in the project's own words", mine, {"problem": {"text": "x", "basis": "D-0001"}, "choices": [{"kind": "lasting", "basis": "assistant: no table yet"}], "agreed": [{"steps": {"texto": {"1": {"text": "igual", "verdict": "same"}}}}]}))
    cases.append(("a failing line in another language", [bad_line("dois: falhou", "falhou"), bad_line("dois: 0 failed", "falhou")], [True, False]))
    OWN_COLUMNS[:] = ["ordem"]
    cases.append(("only the project's own step tables", [x["heading"] for x in numbered("# A\n\n| # | x |\n|---|---|\n| 1 | a |\n| 2 | b |\n\n# B\n\n| Quem | Ordem |\n|---|---|\n| a | 1 |\n| b | 2 |\n")], ["B"]))
    OWN_COLUMNS.clear()
    with tempfile.TemporaryDirectory() as d:        # the whole program, on files
        Path(d, "plan.json").write_text(json.dumps({"problem": {"text": "people cannot undo", "basis": '"I lost my notes"'}, "solution": "undo", "files": ["src/**"], "requests": [{"quote": "build it", "source": "chat"}], "no_changes": "none", "no_agreed_docs": "none",
                                                    "choices": [{"kind": "number", "what": "ten seconds", "basis": "assistant: long enough"}], "no_lasting": "none", "no_shape": "none", "excluded": ["a bin"], "done_when": ["undo works"]}), encoding="utf-8")
        ends = [subprocess.run([sys.executable, os.path.abspath(__file__), os.path.join(d, "plan.json"), *more], capture_output=True, text=True, cwd=d, env={**os.environ, "CLAUDE_PROJECT_DIR": d}) for more in ([], ["--verify"])]
        cases.append(("run on a file, before and after", [(r.returncode, "1 choices, 1 made by the assistant; 0 agreed steps" in r.stdout and "0 problems" in r.stdout, r.stderr) for r in ends], [(0, True, "")] * 2))
    failed = [f"{name}: got {got!r}, expected {want!r}" for name, got, want in cases if got != want]
    for line in failed:
        print("FAIL:", line)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main(argv):
    if "--selftest" in argv:
        return alone(selftest)
    after, argv = "--verify" in argv, [a for a in argv if a != "--verify"]
    config = load_config()
    theirs = config.get("plan") or {}
    OWN_COLUMNS[:] = [c.lower() for c in theirs.get("step_columns") or []]
    root = repository(argv[-1]) if argv else Path(project_root())
    if len(argv) == 2 and argv[0] == "--skeleton":
        path = Path(argv[1]).resolve()
        print(json.dumps(skeleton(unicodedata.normalize("NFC", str(path.relative_to(root))), path.read_text(encoding="utf-8")), ensure_ascii=False, indent=1))
        return 0
    if len(argv) != 1:
        print(__doc__)
        return 2
    with open(argv[0], encoding="utf-8") as f:
        plan = modern(own_words(json.load(f), theirs.get("names") or {}))
    find = record_finder(config) if root == Path(project_root()).resolve() else None
    problems = check(plan, find) + check_shape(plan, root) + check_agreed(plan, root, find)
    rows = [(*r, None) for r in agreed_rows(plan)]
    if after:
        rows, missed = verify(plan, root, theirs.get("bad_line") or "")
        problems += missed + check_places(plan, root)
    print(summary(plan), table(plan), *(["", agreed_table(rows)] if rows else []), sep="\n")
    choices = plan.get("choices") or []
    counts = ", ".join(f"{sum(r[2].get('verdict') == v for r in rows)} {v}" for v in VERDICTS)
    print(f"\n{len(choices)} choices, {sum(map(own, choices))} made by the assistant; {len(rows)} agreed steps ({counts}); {len(problems)} problems",
          *("- " + p for p in problems), sep="\n")
    if after or not problems:       # a result is shown with what is still wrong in it; a plan only once it is complete
        print(for_person(plan, rows, after, words()))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
