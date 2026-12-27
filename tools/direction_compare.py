#!/usr/bin/env python3
# input: problem JSON that grows from stage to stage (cases, axes, cuts, outcome, tools looked at, candidates, results), TOOLS.md, workflow.json
# output: one stage of the double diamond; what is missing before it can go on, and the part of the reply that shows the person the differences and nothing else
"""Discover, Define, Develop, Deliver: widen on the problem, narrow it, widen on the solution, narrow it.

One working file carries a problem through the stages, so that every later one still sees what the earlier ones settled. "stage" says how
far it is; the stages before it are checked too, because a wrong problem under a finished solution costs the solution. The file is thrown
away at the end: what stays is the decisions, the tools and one row for each way others solved it.

  discover   real cases of the problem, clearly different from each other. Nothing is judged.
     question    what is open
     axes[]      at least two, each {name, values[]}: the ways in which the cases differ
     cases[]     {name, case (who did what, what went wrong), who, at {axis: value}, origin ("record: ...", "code: ...", "elsewhere: ...", "person: ...")}.
                 At least three, no two at the same place, every value taken by one of them. A case out of your own head is not a case.
                 When the person put options or wishes on the table, those are the cases of define: who would do what
  define     the axis that decides, what is cut along it, and the intended outcome. This is where an assistant is weakest: it lists criteria that
             come from nowhere, puts two things into one, and lays everything side by side without anything getting less.
     axes[]      also {decides (what is done differently depending on where a case stands), from ("person: <words>", "record: ..." or "cases: A / B", two
                 cases that it tells apart), holds ("A / B: <why>", two cases it puts together and why they may be handled the same; if they may not, that is
                 the axis you are missing)}. For each axis there have to be two cases that only this axis tells apart; without them it repeats another one
     cuts[]      {axis, keep[values], by (the person's "words" or a decision id)}. Each has to leave less than before. Without cuts the tool shows what
                 each one would leave, and the person cuts. "proposed: <a reason they can check>" as by takes a plain cut for granted and says so; the
                 tool then asks only about what is left, and the stage stays open until the person agreed
     sort        true when nothing is to be left out and the things only have to be divided. Several may then stand at one place, no cut is shown, and
                 the person says what stands wrong. Their agreement goes into given
     nowhere[]   {name, why}: what was on the table and fits no place. It shows that a value is missing, or that it belongs somewhere else
     outside[]   {what, why}: where this work ends. What it does not cover, and what else the same decision touches (another screen, a later section, a
                 caller) and is left as it is. "nothing: <why>" when all of it is covered. What nobody could answer belongs to the work, not here
     problem, who
     outcome     {change (what the people who have it do or have then; not what is built), seen_by (what would show it), today, enough (where it counts as reached),
                 other_way (another way to reach the same: if there is none, it is an output and not an outcome), by, goal (when the project keeps a goals file)}
     given       the person's "words" or a decision that settle the problem already. Then neither cases nor cuts are asked for, only problem, who and outcome
  develop    different answers to that problem. What the project already has comes first, then how others solved it.
     looked      {tool or pattern: "no" | "part: <what it gives, what it lacks>" | "whole: <what it gives>"}; every tool in TOOLS.md, "hooks/*" stands for several
     ways[]      the axes on which the answers differ, like axes
     candidates[] {name, approach, at, origin (also "tool: <name>" and "today: ..."), cost {text, paid}, earlier[] {source, content, relation: agrees | conflicts | unrelated}
                 or searched[]}. At least three besides today's way; one from elsewhere with its address unless a tool does the whole
                 approved_by (the person's "words") before it is built, built (file or address) once it is
     Nothing is recommended, ranked or scored. Which one is right is not known yet, and saying so early closes the search
  deliver    the ones the person called good, measured against the outcome, cut and combined into one.
     candidates[] also liked (the person's "words"), result {seen, how ("measured: ..." or "told: ..."), who ("same", or whom it was tried on)}, out {because, by}
     final       {name, takes {candidate: what was taken from it}, by (the person's "words")}

Settings, all optional, in workflow.json at the project root (WORKFLOW_CONFIG names another file):
  {"goals": {"path": "goals.json", "name_field": "name"}, "record_search": ["python3", "tools/search.py"], "references": "references.md", "registry": "TOOLS.md", "stage_notes": "docs/stages.md"}
stage_notes is a file with what this project adds to the stages: its own rules, its records, the names of its tools. The four stage skills read it.
Without record_search, a cited decision id is looked up as decisions/<id>.md (DECISIONS_DIR changes the folder).
Ids that look like D-0007 or 0007-use-postgres are known; for others give {"decisions": {"id": "<regex without groups>"}}.
A setting that names a file the project does not have is reported and skipped.

    python3 direction_compare.py problem.json          # exit code 1 while anything is missing
    python3 direction_compare.py problem.json --ask    # three of the cases for the person: which two are alike, and what sets the third apart
    python3 direction_compare.py problem.json --keep   # write what others built, and how it did here, to the references file
    python3 direction_compare.py --selftest
"""
import fnmatch
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tool_registry  # noqa: E402
from reply import CELL, flat, grid, line, part, project_root, words  # noqa: E402

STAGES = ("discover", "define", "develop", "deliver")
OLDER = {("explore", "problem"): "discover", ("narrow", "problem"): "define", ("explore", "solution"): "develop", ("narrow", "solution"): "deliver"}
RELATION = ("agrees", "conflicts", "unrelated")
CHECKABLE = re.compile(r"^(measured|source|code|told):\s*\S", re.I)     # evidence somebody else can look at
CASE_ORIGIN = re.compile(r"^(record|code|elsewhere|person):\s*\S", re.I)
ORIGIN = re.compile(r"^(tool|record|code|elsewhere|person|judgment|today):\s*\S", re.I)
PROPOSED = re.compile(r"^proposed:\s*\S", re.I)
AXIS_FROM = re.compile(r"^(person|record|cases):\s*\S", re.I)
SEEN_HOW = re.compile(r"^(measured|told):\s*\S", re.I)
LOOKED = re.compile(r"^(no|part|whole)\b", re.I)
ADDRESS = re.compile(r"https?://\S+")
RECORD_ID = re.compile(r"\b(?:[A-Z]{1,10}-\d[\d-]*|\d{3,4}-[a-z][a-z0-9-]*)\b")      # D-0007, INFRA-12, 0007-use-postgres
QUOTE = re.compile("[\"“„«「『][^\"“”»」』]{2,}[\"“”»」』]")
JUDGING = ("recommended", "recommend", "status", "best", "score", "rank", "verdict")
SEARCH_SECONDS = 30
WIDE_ENOUGH = 3          # cases, or candidates besides today's way (assistant judgment)
MOST_AXES = 3            # more than this and nobody holds the map in mind (assistant judgment)
NAMED = 12               # tools named in one message before it says how many are left
REFERENCES = "references.md"
KEPT_HEAD = "| Reference | Solves | What it does | Where | How it did here |"


def load_config():
    path = os.environ.get("WORKFLOW_CONFIG") or os.path.join(project_root(), "workflow.json")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def record_id():
    """What an id of this project's decision record looks like: one of the usual forms, or decisions.id in workflow.json."""
    own = (load_config().get("decisions") or {}).get("id")
    return re.compile(own) if own else RECORD_ID


def absent(names):
    """The files among `names` that the project does not have."""
    return [n for n in names if n and not os.path.isfile(os.path.join(project_root(), n))]


def search_scripts(config):
    return [part for part in config.get("record_search") or [] if re.search(r"\.(py|sh|js|mjs)$", part)]


def missing_files(config):
    """Settings that name a file the project does not have, each with what to do."""
    goals = absent([(config.get("goals") or {}).get("path")])
    return ([f'workflow.json: goals file {n} does not exist. Create it as [{{"name": "<goal>"}}], or remove "goals"' for n in goals]
            + [f'workflow.json: record_search names {n}, which does not exist. Remove "record_search" to look decisions up in decisions/' for n in absent(search_scripts(config))])


def record_finder(config):
    """find(id) -> True when the record holds that id. None when the project keeps no record to check against."""
    root = project_root()
    command = config.get("record_search")
    if command and not absent(search_scripts(config)):
        def search(rid):
            r = subprocess.run([*command, rid], cwd=root, capture_output=True, text=True, timeout=SEARCH_SECONDS)
            return r.returncode == 0 and rid in r.stdout
        return search
    folder = os.path.join(root, os.environ.get("DECISIONS_DIR", "decisions"))
    if os.path.isdir(folder):
        return lambda rid: any(name == rid + ".md" or name.startswith(rid + "-") for name in os.listdir(folder))
    return None


def load_goals(config):
    where = config.get("goals")
    if not where or absent([where["path"]]):
        return []
    with open(os.path.join(project_root(), where["path"]), encoding="utf-8") as f:
        return [g[where.get("name_field", "name")] for g in json.load(f)]


def registry():
    """{name: path} of the tools the project lists in its registry (TOOLS.md, or "registry" in workflow.json), and its references file when it keeps one.
    The path is the last cell of a row when that is one, else the folder in the heading above the table."""
    config = load_config()
    path, kept, folder = os.path.join(project_root(), tool_registry.settings()["path"]), config.get("references") or REFERENCES, ""
    out = {} if absent([kept]) else {kept: kept}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            rows = f.read().splitlines()
        for i, row in enumerate(rows):
            cells = [c.strip() for c in row.strip().strip("|").split("|")]
            if row.startswith("#"):
                folder = next(iter(re.findall(r"`([^`]+)`", row) or re.findall(r"\S*\w/\S+", row)), "")
            elif row.startswith("| ") and not (i + 1 < len(rows) and rows[i + 1].startswith("|--")) and (re.fullmatch(r"`[^`]+`", cells[-1]) or folder):
                out[cells[0]] = cells[-1].strip("`") if re.fullmatch(r"`[^`]+`", cells[-1]) else os.path.join(folder, cells[0])
    return out


def filled(value):
    return bool(str(value or "").strip())


def said(value, find=None):
    """Is it the person's words in quotes, or a decision that exists?"""
    ids = record_id().findall(str(value or ""))
    return bool(QUOTE.search(str(value or ""))) or bool(ids) and all(not find or find(i) for i in ids)


def stage_of(data):
    return data.get("stage") if data.get("stage") in STAGES else OLDER.get((data.get("stage"), data.get("space", "solution")))


def is_today(candidate):
    return str(candidate.get("origin") or "").lower().startswith("today:")


def place(item, axes):
    at = item.get("at") or {}
    return tuple(at.get(a.get("name")) for a in axes)


def spread(items, axes, label, shared=False):
    """What keeps a set from being clearly different things: axes that are none, versions of one idea (unless a place may be shared), values nobody stands at."""
    out, taken = [], {}
    if len(axes) < 2 or any(not filled(a.get("name")) or len(a.get("values") or []) < 2 for a in axes):
        out.append(f"{label}: name at least two ways in which they can differ, each with two or more values")
    if len(axes) > MOST_AXES:
        out.append(f"{label}: {len(axes)} are more than anybody holds in mind; keep the {MOST_AXES} that decide something")
    for d in items:
        name = d.get("name") or "unnamed"
        for a in axes:
            if (d.get("at") or {}).get(a.get("name")) not in (a.get("values") or []):
                out.append(f"{name} / at: give one of {', '.join(map(str, a.get('values') or []))} for \"{a.get('name')}\"")
        if place(d, axes) in taken and not shared:
            out.append(f"{name}: a version of {taken[place(d, axes)]}, at the same place on every axis; replace it or name the axis they differ on")
        taken.setdefault(place(d, axes), name)
    for i, a in enumerate(axes):
        out += [f"{label} / {a.get('name')}: nothing at \"{v}\"; find one or drop the value" for v in a.get("values") or [] if v not in {p[i] for p in taken}]
    return out


def judged(items):
    return [f"{d.get('name')} / {k}: nothing is recommended, ranked or scored at this stage; say what differs, and the person judges" for d in items for k in JUDGING if d.get(k)]


def check_discover(data):
    cases, axes = data.get("cases") or [], data.get("axes") or []
    out = [] if filled(data.get("question")) else ["question: say what is open"]
    if len(cases) < WIDE_ENOUGH:
        out.append(f"cases: find at least {WIDE_ENOUGH}")
    for c in cases:
        name = c.get("name") or "unnamed case"
        out += [f"{name} / {k}: empty" for k in ("name", "case", "who") if not filled(c.get(k))]
        if len(flat(c.get("case"))) > CELL:
            out.append(f"{name} / case: {len(flat(c['case']))} characters, at most {CELL}; one moment, not the whole story")
        if not CASE_ORIGIN.match(str(c.get("origin") or "")):
            out.append(f"{name} / origin: start with record, code, elsewhere or person. A case nobody lived through shows nothing")
    out += [f"nowhere / {n.get('name')}: say why it fits no place" for n in data.get("nowhere") or [] if not filled(n.get("why"))]
    return out + judged(cases) + spread(cases, axes, "axes", bool(data.get("sort")))


def told_apart(cases, axes, i):
    """Two cases that stand at the same place on every other axis and at different ones on this one."""
    def rest(c):
        return [v for k, v in enumerate(place(c, axes)) if k != i]
    return next(((a, b) for a, b in itertools.combinations(cases, 2) if rest(a) == rest(b) and place(a, axes)[i] != place(b, axes)[i]), None)


def check_axes(data):
    """Does each axis come from somewhere, decide something, and say something the others do not?"""
    axes, cases, out = data.get("axes") or [], data.get("cases") or [], []
    named = {c.get("name"): c for c in cases}
    for i, a in enumerate(axes):
        name, source = a.get("name"), str(a.get("from") or "")
        if not filled(a.get("decides")):
            out.append(f"axes / {name} / decides: say what is done differently depending on where a case stands. If nothing is, it is a description and not an axis")
        if not AXIS_FROM.match(source):
            out.append(f"axes / {name} / from: it comes from nowhere. Name two cases that it tells apart (\"cases: A / B\"), or the person's words. If you have neither, ask them with --ask")
        elif source.lower().startswith("cases:"):
            pair = [x.strip() for x in source.split(":", 1)[1].split("/")]
            if len(pair) != 2 or any(p not in named for p in pair):
                out.append(f"axes / {name} / from: name two of the cases, \"cases: A / B\"")
            elif len({(named[p].get("at") or {}).get(name) for p in pair}) < 2:
                out.append(f"axes / {name} / from: {pair[0]} and {pair[1]} stand at the same place on it")
        at = [(c.get("at") or {}).get(name) for c in cases]
        pair = [x.strip() for x in str(a.get("holds") or "").partition(":")[0].split("/")]
        if len(set(at)) < len(at) and (len(pair) != 2 or any(p not in named for p in pair) or len({(named[p].get("at") or {}).get(name) for p in pair}) != 1 or not filled(str(a.get("holds")).partition(":")[2])):
            out.append(f"axes / {name} / holds: try to break it. Take the two cases it puts together that differ most, and say why they may be handled the same (\"A / B: <why>\"). If they may not, you are missing an axis")
        if len(axes) > 1 and not told_apart(cases, axes, i):
            out.append(f"axes / {name}: no two cases that only this axis tells apart, so it says the same as another one or holds two things at once. Find such a pair, split it, or drop it")
    return out


def after_cuts(data):
    """The cases left at the start and after each cut."""
    out = [data.get("cases") or []]
    for cut in data.get("cuts") or []:
        out.append([c for c in out[-1] if (c.get("at") or {}).get(cut.get("axis")) in (cut.get("keep") or [])])
    return out


def check_cuts(data, find):
    names, steps, out = [a.get("name") for a in data.get("axes") or []], after_cuts(data), []
    for cut, before, after in zip(data.get("cuts") or [], steps, steps[1:]):
        name = f"cuts / {cut.get('axis')}"
        if cut.get("axis") not in names:
            out.append(f"{name}: not one of the axes")
        elif not after:
            out.append(f"{name}: nothing is left")
        elif len(after) == len(before):
            out.append(f"{name}: leaves everything as it was, so it narrows nothing")
        if not PROPOSED.match(str(cut.get("by") or "")) and not said(cut.get("by"), find):
            out.append(f"{name} / by: cite the person's words or a decision. What to leave out is theirs to say")
    return out


def check_outcome(data, goals, find):
    o = data.get("outcome") or {}
    out = [f"{k}: empty" for k in ("problem", "who") if not filled(data.get(k))]
    out += [f"outcome / {k}: {why}" for k, why in (
        ("change", "say what the people who have the problem do or have then, not what is built"), ("seen_by", "say what would show it, so that Deliver can tell what works from what does not"),
        ("today", "say how that stands today, or \"not known\""), ("enough", "say where it counts as reached"),
        ("other_way", "name another way to reach the same. If there is none, this is something you want to build and not what it is for")) if not filled(o.get(k))]
    if not said(o.get("by"), find):
        out.append("outcome / by: cite the person's words or a decision; the outcome is theirs to set")
    if goals and o.get("goal") not in goals:
        out.append(f"outcome / goal: name one of the project's goals ({', '.join(goals)})")
    return out


def check_outside(data):
    """Where the work ends. Without it the next step quietly covers too much, or leaves out what the person took for granted."""
    outside = data.get("outside")
    if isinstance(outside, str):
        return [] if re.match(r"nothing:\s*\S", outside, re.I) else ["outside: list what this work does not cover, or write \"nothing: <why>\""]
    rows = outside or []
    return ([] if rows else ["outside: say where this work ends: what it does not cover, and what else the same decision touches"]) + [
        f"outside / {r.get('what') or 'unnamed'}: say what, and why it may stay out" for r in rows if not (filled(r.get("what")) and filled(r.get("why")))]


def is_open(data):
    """Defining, and the person has not cut or agreed to the division yet, or not to a cut the assistant proposed."""
    cuts = data.get("cuts") or []
    return not filled(data.get("given")) and (bool(data.get("sort")) or not cuts or any(PROPOSED.match(str(c.get("by") or "")) for c in cuts))


def check_define(data, goals, find):
    if filled(data.get("given")):
        return ([] if said(data["given"], find) else ["given: quote the person's words or cite the decision that settles the problem"]) + check_outcome(data, goals, find) + check_outside(data)
    found = check_discover(data) + check_axes(data)
    return found + check_cuts(data, find) + ([] if is_open(data) else check_outcome(data, goals, find) + check_outside(data))


def not_looked(looked, tools):
    return [name for name, path in tools.items() if not any(fnmatch.fnmatch(x, p) for x in (name, path) for p in looked)]


def check_develop(data, find, tools):
    looked, ways, candidates = data.get("looked") or {}, data.get("ways") or [], data.get("candidates") or []
    left, new = not_looked(looked, tools), [c for c in candidates if not is_today(c)]
    out = [f"looked: {len(left)} tools of this project were not looked at: {', '.join(left[:NAMED])}{', ...' if len(left) > NAMED else ''}"] if left else []
    out += ["looked: say what of this project was looked at before looking elsewhere"] if not looked else []
    out += [f"looked / {k}: write \"no\", \"part: <what it gives, what it lacks>\" or \"whole: <what it gives>\"" for k, v in looked.items() if not LOOKED.match(str(v)) or re.match(r"(part|whole)\W*$", str(v), re.I)]
    if len(new) < WIDE_ENOUGH:
        out.append(f"candidates: find at least {WIDE_ENOUGH} besides today's way")
    if not any(map(is_today, candidates)):
        out.append("candidates: add how it is handled today, or what happens if nothing is done (origin \"today: ...\")")
    if not any(str(v).lower().startswith("whole") for v in looked.values()) and not any(re.match(r"elsewhere:", str(c.get("origin")), re.I) and ADDRESS.search(str(c.get("origin"))) for c in new):
        out.append("candidates: no tool here does the whole, so look at how others solved a similar problem and bring at least one with its address (origin \"elsewhere: <name> <address>\")")
    for c in candidates:
        name, cost, earlier = c.get("name") or "unnamed candidate", c.get("cost") or {}, c.get("earlier") or []
        out += [f"{name} / {k}: empty" for k in ("name", "approach") if not filled(c.get(k))]
        if not ORIGIN.match(str(c.get("origin") or "")):
            out.append(f"{name} / origin: start with tool, elsewhere, record, code, person, judgment or today")
        if is_today(c):
            continue
        if not filled(cost.get("text")):
            out.append(f"{name} / cost: say what it takes (time, money, upkeep)")
        elif cost.get("paid") and not re.search(r"\d", cost["text"]):
            out.append(f"{name} / cost: one that keeps costing money needs the price as a number")
        if not earlier and not c.get("searched"):
            out.append(f"{name} / earlier: cite earlier decisions, or list the words you searched for")
        for e in earlier:
            if e.get("relation") not in RELATION or not filled(e.get("source")) or not filled(e.get("content")):
                out.append(f"{name} / earlier: give source, content and relation ({', '.join(RELATION)})")
                continue
            m = record_id().search(e["source"])
            if find and m and not find(m.group(0)):
                out.append(f"{name} / earlier: {m.group(0)} is not in the record")
        if filled(c.get("built")):
            if not said(c.get("approved_by"), find):
                out.append(f"{name} / approved_by: it was built, so quote the words with which the person said yes to it")
            if not ADDRESS.match(str(c["built"])) and not os.path.exists(os.path.join(project_root(), str(c["built"]))):
                out.append(f"{name} / built: {c['built']} does not exist")
    return out + judged(candidates) + spread(candidates, ways, "ways")


def check_deliver(data, find):
    candidates, final = data.get("candidates") or [], data.get("final") or {}
    liked, out = [c for c in candidates if filled(c.get("liked"))], []
    if not liked:
        out.append("candidates: none was called good by the person yet (liked: their words). Stay in develop until one is")
    for c in liked:
        name, result = c.get("name"), c.get("result") or {}
        if not said(c["liked"], find):
            out.append(f"{name} / liked: quote the person's words")
        if not filled(c.get("built")):
            out.append(f"{name} / built: only what exists can be measured")
        if not filled(result.get("seen")) or not SEEN_HOW.match(str(result.get("how") or "")):
            out.append(f"{name} / result: give what was seen of \"{(data.get('outcome') or {}).get('seen_by')}\" and how (measured or told). A small trial first; a guess is not a result")
        if not filled(result.get("who")):
            out.append(f"{name} / result / who: write \"same\" when it was tried on the people who have the problem, else on whom")
        if final and name not in (final.get("takes") or {}) and not (filled((c.get("out") or {}).get("because")) and said((c.get("out") or {}).get("by"), find)):
            out.append(f"{name}: neither in the final one nor cut with a reason and the person's words")
    if final:
        out += [f"final / {k}: empty" for k in ("name", "takes") if not final.get(k)]
        out += [f"final / takes: \"{t}\" is not one of the ones the person called good" for t in final.get("takes") or {} if t not in {c.get("name") for c in liked}]
        if not said(final.get("by"), find):
            out.append("final / by: quote the person's words; which one stays is theirs to say")
    return out


def check(data, goals=(), find=None, tools=None):
    """Everything that is missing or unsupported at this stage and the ones before it."""
    stage = stage_of(data)
    if stage != data.get("stage"):
        return [f"stage: one of {', '.join(STAGES)}" + (f"; what you wrote is \"{stage}\" now, and its fields are at the top of this file" if stage else "")]
    if stage == "discover":
        return check_discover(data) + (["cuts: nothing is cut while discovering"] if data.get("cuts") else [])
    out = check_define(data, list(goals), find)
    if stage == "define":
        return out
    out += ["cuts: the person has not said yet which part of the problem comes first; finish define"] if is_open(data) else []
    return out + check_develop(data, find, tools or {}) + (check_deliver(data, find) if stage == "deliver" else [])


def next_step(data):
    stage, candidates = stage_of(data), data.get("candidates") or []
    if stage == "discover":
        return "Next: define. Say what each axis decides and which two cases show it, then let the person cut."
    if stage == "define":
        return "Next: the person cuts. Ask which part comes first; recommend one only for a reason they can check." if is_open(data) else "Next: develop. Go through every tool of the project first, then look elsewhere."
    if stage == "develop":
        if not any(filled(c.get("built")) for c in candidates):
            return "Next: the person says which ones to build. Build each only as far as the difference shows."
        return ("Next: deliver. Measure the ones the person called good." if any(filled(c.get("liked")) for c in candidates) else
                "Next: show what was built side by side. Go on building and looking elsewhere until the person says one is really good. Keep what you found with --keep.")
    return "Next: keep the final one and what was cut, with the reasons, as decisions. Keep what you found with --keep." if data.get("final") else "Next: the person cuts and combines. Show where each one stands against the outcome."


def cell(s):
    return str(s or "").replace("|", "/").replace("\n", " ")


def table(data):
    """The whole of the stage, for the assistant."""
    stage = stage_of(data)
    items, axes = (data.get("candidates") or [], data.get("ways") or []) if stage in STAGES[2:] else (data.get("cases") or [], data.get("axes") or [])
    rows = [f"Problem: {flat(data.get('problem'))}" if filled(data.get("problem")) else f"Question: {flat(data.get('question'))}", ""]
    if items:
        rows += ["| | " + "".join(f"{cell(a.get('name'))} | " for a in axes) + "Comes from |", "|---" * (len(axes) + 2) + "|"]
        rows += [f"| {cell(d.get('name'))}: {cell(d.get('approach') or d.get('case'))} | " + "".join(f"{cell(v)} | " for v in place(d, axes)) + f"{cell(d.get('origin'))} |" for d in items]
    free = sorted(set(itertools.product(*[map(str, a.get("values") or []) for a in axes])) - {tuple(map(str, place(d, axes))) for d in items}) if axes else []
    return "\n".join(rows + ([f"\nPlaces without one ({len(free)}): " + "; ".join(" + ".join(f) for f in free[:6]) + ("; ..." if len(free) > 6 else "")] if free else []))


def names(items):
    return ", ".join(str(c.get("name")) for c in items) or "-"


def cut_options(data):
    """What would stay and what would go for every value that still tells the cases apart."""
    cases, rows = after_cuts(data)[-1], []
    for a in data.get("axes") or []:
        for v in a.get("values") or []:
            stay = [c for c in cases if (c.get("at") or {}).get(a.get("name")) == v]
            if stay and len(stay) < len(cases):
                rows.append([f"{a.get('name')}: {v}", names(stay), names([c for c in cases if c not in stay])])
    return rows


def left_out(data):
    """Everything the person has to know is not covered: the cases that were cut, and where the work ends."""
    outside = data.get("outside")
    return set_aside(data) + [[r.get("what"), r.get("why")] for r in (outside if isinstance(outside, list) else [])]


def set_aside(data):
    """[[case, why it went]] for the cuts made so far."""
    steps, out = after_cuts(data), []
    for cut, before, after in zip(data.get("cuts") or [], steps, steps[1:]):
        for c in before:
            if c not in after:
                because = str(cut["by"]).split(":", 1)[1].strip() if PROPOSED.match(str(cut.get("by") or "")) else f"{cut.get('axis')}: {(c.get('at') or {}).get(cut.get('axis'))}"
                out.append([c.get("name"), because])
    return out


def axis_lines(axes, say):
    """Each axis with what it decides and where it was found, as a list of its own."""
    return ["", *(f"- {flat(a.get('name'))}: {flat(a.get('decides'))} ({say.get('from', 'from')}: {flat(str(a.get('from')).split(':', 1)[-1])})" for a in axes), ""]


def for_define(data, say):
    axes, cases, o = data.get("axes") or [], data.get("cases") or [], data.get("outcome") or {}
    if is_open(data):
        nowhere = grid(("Fits nowhere", "Because"), [[n.get("name"), n.get("why")] for n in data.get("nowhere") or []], say)
        lines = line("Situation", data.get("question"), say)
        if data.get("sort"):
            wrong, there = "What stands in the wrong place, and is there one of these ways to divide that does not help you?", {}
            for c in cases:
                there.setdefault(place(c, axes), []).append(c)
            order = lambda p: [(a.get("values") or []).index(v) if v in (a.get("values") or []) else 99 for a, v in zip(axes, p)]
            lines += axis_lines(axes, say) + grid([a.get("name") for a in axes] + ["What stands there"], [[*p, names(there[p])] for p in sorted(there, key=order)], say)
            return lines + nowhere + [say.get(wrong, wrong)]
        lines += grid(["Case"] + [a.get("name") for a in axes], [[f"{c.get('name')}: {c.get('case')}", *place(c, axes)] for c in cases], say) + nowhere
        ends, taken = "Which one do you keep first? What goes is set aside with its reason and can come back.", "I would set these aside already. Tell me if you see it differently."
        lines += axis_lines(axes, say)
        lines += ([say.get(taken, taken)] + grid(("Set aside", "Because"), set_aside(data), say)) if data.get("cuts") else []
        return lines + grid(("If you keep", "Stays", "Goes"), cut_options(data), say) + [say.get(ends, ends)]
    return (line("Problem", data.get("problem"), say) + line("Who", data.get("who"), say) + line("Intended outcome", o.get("change"), say) + line("What will show it", o.get("seen_by"), say)
            + line("Today", o.get("today"), say) + line("Enough", o.get("enough"), say) + grid(("Set aside", "Because"), left_out(data), say))


def for_develop(data, say):
    ways, candidates = data.get("ways") or [], data.get("candidates") or []

    def known(c):
        clash = [f"{say.get('conflicts', 'conflicts')}: {e.get('content')} ({e.get('source')})" for e in c.get("earlier") or [] if e.get("relation") == "conflicts"]
        return "; ".join(filter(None, [flat((c.get("cost") or {}).get("text")), *clash])) or "-"
    rows = [[f"{c.get('name')}: {c.get('approach')}", *place(c, ways), str(c.get("origin")).split(":", 1)[-1].strip(), known(c)] for c in candidates]
    built = [[c.get("name"), c.get("built")] for c in candidates if filled(c.get("built"))]
    return (line("Problem", data.get("problem"), say) + line("Intended outcome", (data.get("outcome") or {}).get("change"), say) + grid(["Candidate"] + [w.get("name") for w in ways] + ["Comes from", "Good to know"], rows, say)
            + grid(("Built", "Look here"), built, say) + [say.get("Which one is right is yours to judge.", "Which one is right is yours to judge.")])


def for_deliver(data, say):
    o, final, liked = data.get("outcome") or {}, data.get("final") or {}, [c for c in data.get("candidates") or [] if filled(c.get("liked"))]

    def seen(c):
        r = c.get("result") or {}
        who = str(r.get("who") or "same").strip()
        return f"{r.get('seen')} ({str(r.get('how')).split(':', 1)[-1].strip()}{'' if who.lower() == 'same' else ', ' + say.get('tried on', 'tried on') + ' ' + who})"
    lines = line("Intended outcome", o.get("change"), say) + line("What will show it", o.get("seen_by"), say) + line("Today", o.get("today"), say) + line("Enough", o.get("enough"), say)
    lines += grid(("Candidate", "Seen", "Look here"), [[c.get("name"), seen(c), c.get("built")] for c in liked], say)
    if final:
        lines += line("Final", final.get("name"), say) + grid(("Taken from", "What was taken"), list((final.get("takes") or {}).items()), say)
        lines += grid(("Set aside", "Because"), [[c.get("name"), (c.get("out") or {}).get("because")] for c in liked if c.get("name") not in (final.get("takes") or {})], say)
    return lines


def for_person(data, say):
    """The stage as the person gets it: what differs, on the same few points, and what is theirs to say."""
    stage = stage_of(data)
    if stage == "discover":
        axes = data.get("axes") or []
        lines = line("Question", data.get("question"), say) + grid(["Case"] + [a.get("name") for a in axes], [[f"{c.get('name')}: {c.get('case')}", *place(c, axes)] for c in data.get("cases") or []], say)
        return part(stage, lines + [say.get("Nothing is left out yet.", "Nothing is left out yet.")])
    return part(stage, {"define": for_define, "develop": for_develop, "deliver": for_deliver}[stage](data, say))


def three(cases, axes):
    """Three cases that differ in as much as possible, from as many people as possible."""
    def far(trio):
        return sum(x != y for a, b in itertools.combinations(trio, 2) for x, y in zip(place(a, axes), place(b, axes))), len({c.get("who") for c in trio})
    return max(itertools.combinations(cases, 3), key=far) if len(cases) > 2 else tuple(cases)


def ask(data, say):
    """Three real cases and one question. What sets one apart from the other two is the axis, in the person's own words (George Kelly's triads, 1955)."""
    text = "Two of these are alike and one is not. Which one, and what makes it different?"
    return part("question", grid(("Case", "What happened"), [[c.get("name"), c.get("case")] for c in three(data.get("cases") or [], data.get("axes") or [])], say) + [say.get(text, text)])


def keep(data, path):
    """Add what others built, and how it did here, to the references file; a row that is there already is brought up to date."""
    rows = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            rows = {r.split("|")[1].strip(): r.rstrip("\n") for r in f if r.startswith("| ") and not r.startswith(KEPT_HEAD[:12])}
    before = dict(rows)
    for c in data.get("candidates") or []:
        origin = str(c.get("origin") or "")
        if origin.lower().startswith("elsewhere:"):
            r, out = c.get("result") or {}, c.get("out") or {}
            did = "; ".join(filter(None, [flat(r.get("seen")), "set aside: " + flat(out.get("because")) if filled(out.get("because")) else "", "in the final one" if c.get("name") in ((data.get("final") or {}).get("takes") or {}) else ""]))
            rows[flat(c.get("name"))] = "| " + " | ".join(map(cell, (c.get("name"), data.get("problem"), c.get("approach"), origin.split(":", 1)[1].strip(), did or ("built, not measured" if filled(c.get("built")) else "not tried")))) + " |"
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(["# References", "", "How others solved problems like ours. Written by `direction_compare.py --keep`; looked at before anything new is searched.", "", KEPT_HEAD, "|---|---|---|---|---|", *rows.values(), ""]))
    return sum(before.get(k) != v for k, v in rows.items())


def other_registry(root):
    """What registry() reads from a list of tools that is laid out differently (for the self-test)."""
    with open(os.path.join(root, "list.md"), "w", encoding="utf-8") as f:
        f.write("## Kitchen `tools/kitchen/`\n\n| Name | Does |\n|---|---|\n| shop.py | `list.txt`, one line each |\n\n## Skills .claude/skills\n\n| Skill | Does |\n|---|---|\n| plan | plans |\n")
    os.environ["TOOLS_REGISTRY"] = "list.md"
    try:
        return registry()
    finally:
        os.environ.pop("TOOLS_REGISTRY")


def alone(test):
    """Run a selftest without the settings and the record of the project it is started in."""
    before = {k: os.environ.get(k) for k in ("CLAUDE_PROJECT_DIR", "WORKFLOW_CONFIG", "DECISIONS_DIR")}
    try:
        with tempfile.TemporaryDirectory() as root:
            for k in before:
                os.environ.pop(k, None)
            os.environ["CLAUDE_PROJECT_DIR"] = root
            return test()
    finally:
        for k, v in before.items():
            os.environ.pop(k, None) if v is None else os.environ.update({k: v})


def selftest():
    axes = [{"name": "when", "values": ["saving", "mealtime"], "decides": "which screen changes", "from": "cases: Forgot / Too tired", "holds": "Too tired / No basil: both look at the phone in the kitchen"},
            {"name": "what is missing", "values": ["time", "an ingredient"], "decides": "whether the app plans or shops", "from": 'person: "it is always the one thing I do not have"', "holds": "Forgot / Too tired: a quicker recipe helps both"}]

    def case(name, when, lack, origin="person: interview 3", **k):
        return {"name": name, "case": f"{name} on a Friday", "who": "people with ten or more saved recipes", "at": {"when": when, "what is missing": lack}, "origin": origin, **k}
    cases = [case("Forgot", "saving", "time"), case("Too tired", "mealtime", "time"), case("No basil", "mealtime", "an ingredient", "record: support mail 12")]
    outside = [{"what": "the page that prints a recipe", "why": "it reads the same list, and nothing in it changes"}]
    outcome = {"change": "they cook one saved recipe a week", "seen_by": "recipes marked as cooked", "today": "not known", "enough": "one a week for a month", "other_way": "a friend asks them on Friday", "by": '"I want them to cook"'}
    cut = {"axis": "when", "keep": ["mealtime"], "by": '"start with mealtime"'}
    wide = {"stage": "discover", "question": "why saved recipes are not cooked", "axes": axes, "cases": cases}
    narrow = {**wide, "stage": "define", "cuts": [cut], "problem": "at mealtime nothing they saved can be cooked", "who": "people with ten or more saved recipes", "outcome": outcome, "outside": outside}
    ways = [{"name": "who acts", "values": ["person", "app"]}, {"name": "how often", "values": ["once", "every week"]}]

    def way(name, who, often, origin, **k):
        return {"name": name, "approach": "b", "at": {"who acts": who, "how often": often}, "origin": origin, "cost": {"text": "a day"}, "searched": ["recipe"], **k}
    today = {"name": "Today", "approach": "they remember", "at": {"who acts": "person", "how often": "once"}, "origin": "today: nothing comes back"}
    meal_kit = way("Meal kit", "app", "every week", "elsewhere: a meal kit https://example.com/kit")
    many = [today, way("List", "app", "once", "tool: shopping_list"), way("Club", "person", "every week", "judgment: x"), meal_kit]
    open_ = {**narrow, "stage": "develop", "looked": {"shopping_list": "part: writes the list, does not pick a recipe", "hooks/*": "no"}, "ways": ways, "candidates": many}
    have = {"shopping_list": "tools/shopping_list.py", "gate": "hooks/gate.py"}
    good = {**meal_kit, "approved_by": '"build that one"', "built": "https://example.com/draft", "liked": '"this is really good"', "result": {"seen": "3 of 5 cooked", "how": "measured: two weeks", "who": "same"}}
    last = {**open_, "stage": "deliver", "candidates": [*many[:3], good], "final": {"name": "One recipe a week", "takes": {"Meal kit": "one pick a week"}, "by": '"that one, with one pick"'}}

    def found(data, tools=have, goals=()):
        return check(data, goals, lambda rid: rid == "D-0001", tools)

    def has(data, *marks):
        text = "\n".join(found(data))
        return [m for m in marks if m not in text]

    def with_axis(i, **k):
        return {**narrow, "axes": [{**a, **k} if n == i else a for n, a in enumerate(axes)]}

    def with_way(name, **k):
        return {**open_, "candidates": [{**c, **k} if c["name"] == name else c for c in many]}
    same = [{**axes[0]}, {"name": "how tired", "values": ["low", "high"], "decides": "x", "from": "cases: Forgot / Too tired"}]
    twice = [{**c, "at": {"when": c["at"]["when"], "how tired": "high" if c["at"]["when"] == "mealtime" else "low"}} for c in cases]
    clash = [{"source": "D-0001", "content": "no reminders", "relation": "conflicts"}]
    shown = for_person(narrow, {})
    checks = [
        ("cases that differ", found(wide), []),
        ("two cases are not wide", has({**wide, "cases": cases[:2]}, "find at least 3"), []),
        ("a version of another case", has({**wide, "cases": [*cases, case("Late", "mealtime", "time")]}, "Late: a version of Too tired"), []),
        ("a value no case stands at", has({**wide, "cases": [cases[0], cases[1], case("Bored", "saving", "time")]}, 'nothing at "an ingredient"'), []),
        ("a case nobody lived through", has({**wide, "cases": [*cases[:2], {**cases[2], "origin": "judgment: likely"}]}, "nobody lived through"), []),
        ("a case that tells the whole story", has({**wide, "cases": [*cases[:2], {**cases[2], "case": "x" * (CELL + 1)}]}, "one moment"), []),
        ("one way to differ is a line, not a map", has({**wide, "axes": axes[:1]}, "at least two ways"), []),
        ("nothing is cut while discovering", has({**wide, "cuts": [cut]}, "nothing is cut"), []),
        ("nothing is judged while discovering", has({**wide, "cases": [{**cases[0], "score": 3}, *cases[1:]]}, "nothing is recommended"), []),
        ("a defined problem", found(narrow), []),
        ("an axis that comes from nowhere", has(with_axis(0, **{"from": "judgment: it matters"}), "comes from nowhere"), []),
        ("an axis that decides nothing", has(with_axis(0, decides=""), "a description and not an axis"), []),
        ("a pair that the axis does not tell apart", has(with_axis(0, **{"from": "cases: Too tired / No basil"}), "at the same place on it"), []),
        ("nobody tried to break the axis", has(with_axis(0, holds=""), "try to break it"), []),
        ("tried on two cases that it does not put together", has(with_axis(0, holds="Forgot / No basil: x"), "try to break it"), []),
        ("two axes that say the same", has({**narrow, "axes": same, "cases": twice}, "axes / when: no two cases that only this axis", "axes / how tired: no two cases that only this axis"), []),
        ("too many axes", has({**narrow, "axes": axes * 2}, "more than anybody holds in mind"), []),
        ("a cut that leaves everything", has({**narrow, "cuts": [{**cut, "keep": ["saving", "mealtime"]}]}, "narrows nothing"), []),
        ("a cut that leaves nothing", has({**narrow, "cuts": [{**cut, "keep": []}]}, "nothing is left"), []),
        ("a cut on the assistant's own say", has({**narrow, "cuts": [{**cut, "by": "assistant: it is bigger"}]}, "theirs to say"), []),
        ("a cut with a decision that is not there", has({**narrow, "cuts": [{**cut, "by": "D-0099"}]}, "theirs to say"), []),
        ("not cut yet: no problem sentence is asked for", found({k: v for k, v in narrow.items() if k not in ("cuts", "problem", "who", "outcome")}), []),
        ("not cut yet: what each cut would leave", "| when: mealtime | Too tired, No basil | Forgot |" in for_person({**narrow, "cuts": []}, {}), True),
        ("a plain cut that is proposed", found({**wide, "stage": "define", "cuts": [{**cut, "by": "proposed: nobody saves on Fridays (record: 12 mails)"}]}), []),
        ("a proposed cut is told as one, and only the rest is asked", [x in for_person({**narrow, "cuts": [{**cut, "by": "proposed: nobody saves on Fridays"}]}, {}) for x in ("| Forgot | nobody saves on Fridays |", "| what is missing: time | Too tired | No basil |", "| when: mealtime |")], [True, True, False]),
        ("nothing is built on a cut that was only proposed", has({**open_, "cuts": [{**cut, "by": "proposed: x"}]}, "finish define"), []),
        ("things that are only divided", found({**wide, "stage": "define", "sort": True, "cases": [*cases, case("Late", "mealtime", "time")], "nowhere": [{"name": "Rent", "why": "no recipe is involved"}]}), []),
        ("a division shows places and asks what is wrong", [x in for_person({**wide, "stage": "define", "sort": True, "cases": [*cases, case("Late", "mealtime", "time")], "nowhere": [{"name": "Rent", "why": "no recipe"}]}, {}) for x in ("| mealtime | time | Too tired, Late |", "| Rent | no recipe |", "If you keep")], [True, True, False]),
        ("a division the person did not agree to", has({**open_, "sort": True}, "finish define"), []),
        ("an output called an outcome", has({**narrow, "outcome": {**outcome, "other_way": ""}}, "not what it is for"), []),
        ("an outcome without a way to see it", has({**narrow, "outcome": {**outcome, "seen_by": ""}}, "what would show it"), []),
        ("an outcome the assistant set", has({**narrow, "outcome": {**outcome, "by": "assistant: usual"}}, "theirs to set"), []),
        ("an outcome beside the project's goals", len(found(narrow, goals=("keep people",))), 1),
        ("a problem that is settled already", found({"stage": "define", "given": "D-0001", "problem": "p", "who": "w", "outcome": outcome, "outside": outside}), []),
        ("work that says nowhere where it ends", has({"stage": "define", "given": "D-0001", "problem": "p", "who": "w", "outcome": outcome}, "outside: say where"), []),
        ("all of it is covered, with the reason", [found({**narrow, "outside": v}) for v in ("nothing: one file, used by nobody else", "nothing")], [[], ['outside: list what this work does not cover, or write "nothing: <why>"']]),
        ("what is left out is told next to what was cut", [x in for_person(narrow, {}) for x in ("| Forgot | when: saving |", "| the page that prints a recipe | it reads the same list, and nothing in it changes |")], [True, True]),
        ("settled on the assistant's own say", has({"stage": "define", "given": "it is clear", "problem": "p", "who": "w", "outcome": outcome}, "given: quote"), []),
        ("what was set aside and why", "| Forgot | when: saving |" in shown and "Intended outcome: they cook one saved recipe a week" in shown, True),
        ("different answers", found(open_), []),
        ("answers before the problem is defined", has({**open_, "cuts": []}, "finish define"), []),
        ("a tool nobody looked at", has({**open_, "looked": {"shopping_list": "part: x"}}, "1 tools of this project were not looked at: gate"), []),
        ("a tool looked at without a word on what it lacks", has({**open_, "looked": {**open_["looked"], "shopping_list": "part"}}, "what it lacks"), []),
        ("nobody looked elsewhere", has(with_way("Meal kit", origin="elsewhere: a meal kit"), "at least one with its address"), []),
        ("a tool that does the whole", found({**with_way("Meal kit", origin="code: x"), "looked": {"shopping_list": "whole: picks and lists", "hooks/*": "no"}}), []),
        ("today's way is missing", has({**open_, "candidates": [*many[1:], way("Alone", "person", "once", "code: x")]}, "handled today"), []),
        ("a recommendation while developing", has(with_way("Club", status="recommended"), "the person judges"), []),
        ("a running cost without a price", has(with_way("Club", cost={"text": "some", "paid": True}), "price as a number"), []),
        ("record was not searched", has(with_way("Club", searched=[]), "words you searched for"), []),
        ("cited decision that does not exist", has(with_way("Club", earlier=[{"source": "D-0099", "content": "x", "relation": "agrees"}]), "D-0099 is not in the record"), []),
        ("a conflict is shown, not decided", "conflicts: no reminders (D-0001)" in for_person(with_way("Club", earlier=clash), {}), True),
        ("built without a yes", has(with_way("Club", built="https://example.com/x"), "said yes to it"), []),
        ("built, but not there", has(with_way("Club", built="none.html", approved_by='"yes"'), "does not exist"), []),
        ("measured and combined", found(last), []),
        ("nobody called one good", has({**open_, "stage": "deliver"}, "Stay in develop"), []),
        ("a guess is not a result", has({**last, "candidates": [*many[:3], {**good, "result": {"seen": "likely more", "how": "judgment: x", "who": "same"}}]}, "a guess is not a result"), []),
        ("one that disappeared", has({**last, "final": {**last["final"], "takes": {"Other": "x"}}}, "Meal kit: neither in the final one nor cut", '"Other" is not one of'), []),
        ("the final one on the assistant's own say", has({**last, "final": {**last["final"], "by": "assistant: best"}}, "which one stays"), []),
        ("tried on somebody else", "tried on our own team" in for_person({**last, "candidates": [*many[:3], {**good, "result": {**good["result"], "who": "our own team"}}]}, {}), True),
        ("three cases and one question", [x in ask(wide, {}) for x in ("Forgot on a Friday", "No basil on a Friday", "Two of these are alike")], [True] * 3),
        ("an earlier name is sent to the new one", has({"stage": "explore", "space": "problem"}, 'is "discover" now'), []),
        ("the stages under their earlier names", [stage_of({"stage": s, "space": p}) for s, p in OLDER] + [stage_of({"stage": "wide"})], [*OLDER.values(), None]),
        ("what comes next", [next_step(d).split(".")[0] for d in (wide, {**narrow, "cuts": []}, narrow, open_, last)], ["Next: define", "Next: the person cuts", "Next: develop", "Next: the person says which ones to build", "Next: keep the final one and what was cut, with the reasons, as decisions"]),
        ("ids of other record styles", [RECORD_ID.search(s).group(0) for s in ("INFRA-123", "see 0007-use-postgres")], ["INFRA-123", "0007-use-postgres"]),
    ]
    before = {k: os.environ.get(k) for k in ("CLAUDE_PROJECT_DIR", "WORKFLOW_CONFIG")}
    with tempfile.TemporaryDirectory() as root:
        os.environ["CLAUDE_PROJECT_DIR"] = root
        os.environ.pop("WORKFLOW_CONFIG", None)
        os.mkdir(os.path.join(root, "decisions"))
        open(os.path.join(root, "decisions", "D-0001.md"), "w").close()
        gone, kept = {"goals": {"path": "goals.json"}, "record_search": ["python3", "tools/search.py"]}, os.path.join(root, REFERENCES)
        with open(os.path.join(root, "TOOLS.md"), "w") as f:
            f.write("| Tool | Kind | Input | Output | Path |\n|---|---|---|---|---|\n| list | script | - | a list | `tools/list.py` |\n")
        checks += [("files the settings name but the project lacks", len(missing_files(gone)), 2), ("a missing goals file is no goals", load_goals(gone), []),
                   ("a missing search script falls back to decisions/", record_finder(gone)("D-0001"), True), ("nothing to report without settings", missing_files({}), []),
                   ("the tools of the project", registry(), {"list": "tools/list.py"}), ("a registry that names the folder in its headings", other_registry(root), {"shop.py": "tools/kitchen/shop.py", "plan": ".claude/skills/plan"}),
                   ("references: one new, the same again, brought up to date", [keep(open_, kept), keep(open_, kept), keep(last, kept), sum(r.startswith("| Meal kit") for r in open(kept))], [1, 0, 1, 1]),
                   ("references are looked at like a tool", REFERENCES in registry(), True)]
        os.environ["WORKFLOW_CONFIG"] = os.path.join(root, "workflow.json")
        with open(os.environ["WORKFLOW_CONFIG"], "w", encoding="utf-8") as f:
            json.dump({"decisions": {"id": r"결정-\d+"}}, f)
        checks.append(("ids of the project's own form are looked up", [said("결정-7", lambda rid: rid == "결정-7"), said("결정-8", lambda rid: rid == "결정-7")], [True, False]))
    for k, v in before.items():
        os.environ.pop(k, None) if v is None else os.environ.update({k: v})
    failed = [f"{name}: got {got!r}, expected {want!r}" for name, got, want in checks if got != want]
    for text in failed:
        print("FAIL:", text)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main(argv):
    if "--selftest" in argv:
        return alone(selftest)
    flags, paths = [a for a in argv if a.startswith("--")], [a for a in argv if not a.startswith("--")]
    if len(paths) != 1 or set(flags) - {"--ask", "--keep"}:
        print(__doc__)
        return 2
    with open(paths[0], encoding="utf-8") as f:
        data = json.load(f)
    config = load_config()
    if "--ask" in flags:
        print(ask(data, words()))
        return 0
    if "--keep" in flags:
        path = os.path.join(project_root(), config.get("references") or REFERENCES)
        print(f"{keep(data, path)} rows new or changed in {path}")
        return 0
    problems = missing_files(config) + check(data, load_goals(config), record_finder(config), registry())
    print(table(data))
    if config.get("stage_notes") and not problems:
        print(f"\nWhat this project adds to {stage_of(data)}: {config['stage_notes']}")
    if not problems:
        print("\n" + next_step(data), for_person(data, words()), sep="\n")
    print(f"\n{len(problems)} problems", *("- " + p for p in problems), sep="\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
