#!/usr/bin/env python3
# input: comparison JSON (problem, goal, and per direction: approach, contribution, weakness, evidence, earlier decisions, cost, status), workflow.json
# output: direction comparison; table of candidate directions plus every blank or unsupported field
"""Compare directions before showing any of them to the person.

Directions offered one at a time and dropped one at a time waste the person's attention: whether a direction serves the
goal, contradicts an earlier decision or costs money per use then surfaces only after it was explained. This tool
refuses the comparison until those fields are filled for every direction.

JSON fields
  problem      one sentence
  goal         a goal listed in the project's goals file, or any goal plus "goal_source" when the project has no such file
  directions[] name, approach, contribution (how it reaches the goal), weakness,
               evidence ("source: ...", "code: ...", "told: ...", "judgment: ..." or "unconfirmed: ..."),
               earlier[] {source, content, relation: agrees | conflicts | unrelated}, or "searched"[] when nothing was found,
               cost {text, model_calls (true/false), approved_by (the person's words, if model_calls)},
               status (recommended | candidate | dropped), reason (needed unless candidate),
               override (needed when a recommended direction conflicts with an earlier decision)

Settings, all optional, in workflow.json at the project root (WORKFLOW_CONFIG names another file):
  {"goals": {"path": "goals.json", "name_field": "name"}, "record_search": ["python3", "tools/search.py"]}
Without record_search, a cited decision id is looked up as decisions/<id>.md (DECISIONS_DIR changes the folder).
Exit code 1 while anything is missing.

    python3 direction_compare.py comparison.json
    python3 direction_compare.py --selftest
"""
import json
import os
import re
import subprocess
import sys

STATUS = ("recommended", "candidate", "dropped")
RELATION = ("agrees", "conflicts", "unrelated")
EVIDENCE = re.compile(r"^(source|code|told|judgment|unconfirmed):\s*\S", re.I)
RECORD_ID = re.compile(r"\b[A-Z]{1,4}-\d[\d-]*\b")
SEARCH_SECONDS = 30


def project_root():
    return os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()


def load_config():
    path = os.environ.get("WORKFLOW_CONFIG") or os.path.join(project_root(), "workflow.json")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def record_finder(config):
    """find(id) -> True when the record holds that id. None when the project keeps no record to check against."""
    root = project_root()
    command = config.get("record_search")
    if command:
        def search(rid):
            r = subprocess.run([*command, rid], cwd=root, capture_output=True, text=True, timeout=SEARCH_SECONDS)
            return r.returncode == 0 and rid in r.stdout
        return search
    folder = os.path.join(root, os.environ.get("DECISIONS_DIR", "decisions"))
    if os.path.isdir(folder):
        return lambda rid: os.path.isfile(os.path.join(folder, rid + ".md"))
    return None


def load_goals(config):
    where = config.get("goals")
    if not where:
        return []
    with open(os.path.join(project_root(), where["path"]), encoding="utf-8") as f:
        return [g[where.get("name_field", "name")] for g in json.load(f)]


def filled(value):
    return bool(str(value or "").strip())


def check(data, goals, find):
    """Everything that is missing or unsupported."""
    out = [f"{k}: empty" for k in ("problem", "goal") if not filled(data.get(k))]
    if goals and filled(data.get("goal")) and data["goal"] not in goals:
        out.append(f"goal '{data['goal']}' is not one of the project's goals ({', '.join(goals)})")
    if not goals and not filled(data.get("goal_source")):
        out.append("goal_source: the project has no goals file, so say where this goal comes from")
    directions = data.get("directions") or []
    if len(directions) < 2:
        out.append("directions: put at least two side by side")
    if sum(d.get("status") == "recommended" for d in directions) > 1:
        out.append("recommend only one direction")
    for d in directions:
        name = d.get("name") or "unnamed direction"
        out += [f"{name} / {k}: empty" for k in ("name", "approach", "contribution", "weakness", "evidence") if not filled(d.get(k))]
        if filled(d.get("evidence")) and not EVIDENCE.match(str(d["evidence"])):
            out.append(f"{name} / evidence: start with source, code, told, judgment or unconfirmed")
        if d.get("status") not in STATUS:
            out.append(f"{name} / status: one of {', '.join(STATUS)}")
        elif d["status"] != "candidate" and not filled(d.get("reason")):
            out.append(f"{name} / reason: say why it is {d['status']}")
        cost = d.get("cost") or {}
        if not filled(cost.get("text")) or not isinstance(cost.get("model_calls"), bool):
            out.append(f"{name} / cost: give text and model_calls (true or false)")
        elif cost["model_calls"] and not re.search(r"\d", cost["text"]):
            out.append(f"{name} / cost: a direction that calls a model needs its price per use as a number")
        elif cost["model_calls"] and d.get("status") == "recommended" and not filled(cost.get("approved_by")):
            out.append(f"{name} / cost: do not recommend paid model calls the person has not approved")
        earlier = d.get("earlier") or []
        if not earlier and not d.get("searched"):
            out.append(f"{name} / earlier: cite earlier decisions, or list the words you searched for")
        for e in earlier:
            if e.get("relation") not in RELATION or not filled(e.get("source")) or not filled(e.get("content")):
                out.append(f"{name} / earlier: give source, content and relation ({', '.join(RELATION)})")
                continue
            m = RECORD_ID.search(e["source"])
            if find and m and not find(m.group(0)):
                out.append(f"{name} / earlier: {m.group(0)} is not in the record")
        if d.get("status") == "recommended" and any(e.get("relation") == "conflicts" for e in earlier) and not filled(d.get("override")):
            out.append(f"{name} / override: it conflicts with an earlier decision; say why that may change")
    return out


def table(data):
    def cell(s):
        return str(s or "").replace("|", "/").replace("\n", " ")
    rows = [f"Problem: {data.get('problem', '')}", f"Goal: {data.get('goal', '')}", "",
            "| Direction | How it reaches the goal | Earlier decisions | Cost | Weakness | Verdict |", "|---|---|---|---|---|---|"]
    for d in data.get("directions") or []:
        conflicts = [f"{e.get('content')} ({e.get('source')})" for e in d.get("earlier") or [] if e.get("relation") == "conflicts"]
        verdict = cell(d.get("status")) + (f": {cell(d.get('reason'))}" if filled(d.get("reason")) else "")
        rows.append(f"| {cell(d.get('name'))}: {cell(d.get('approach'))} | {cell(d.get('contribution'))} | "
                    f"{cell('conflicts: ' + '; '.join(conflicts)) if conflicts else 'no conflict'} | {cell((d.get('cost') or {}).get('text'))} | "
                    f"{cell(d.get('weakness'))} | {verdict} |")
    return "\n".join(rows)


def selftest():
    def way(**k):
        return {"name": "A", "approach": "b", "contribution": "c", "weakness": "d", "evidence": "judgment: e", "status": "candidate",
                "cost": {"text": "none", "model_calls": False}, "searched": ["diary"], **k}

    def count(*ways, goals=("keep",), **k):
        return len(check({"problem": "p", "goal": "keep", "directions": list(ways), **k}, list(goals), lambda rid: rid == "D-0001"))
    clash = [{"source": "D-0001", "content": "no ratings", "relation": "conflicts"}]
    paid = {"text": "2 cents per use", "model_calls": True}
    cases = [
        ("complete comparison passes", count(way(), way(name="B")), 0),
        ("a single direction is refused", count(way()), 1),
        ("a goal the project does not have", count(way(), way(), goal="other"), 1),
        ("a goal without a goals file needs its source", count(way(), way(), goals=()), 1),
        ("evidence without a kind", count(way(evidence="because"), way()), 1),
        ("model calls without a price", count(way(cost={"text": "some", "model_calls": True}), way()), 1),
        ("paid direction recommended without approval", count(way(cost=paid, status="recommended", reason="x"), way()), 1),
        ("paid direction recommended with approval", count(way(cost={**paid, "approved_by": "fine"}, status="recommended", reason="x"), way()), 0),
        ("record was not searched", count(way(searched=[]), way()), 1),
        ("cited decision that does not exist", count(way(earlier=[{"source": "D-0099", "content": "x", "relation": "agrees"}]), way()), 1),
        ("conflict recommended without a reason to override", count(way(earlier=clash, status="recommended", reason="x"), way()), 1),
        ("conflict with a reason to override", count(way(earlier=clash, status="recommended", reason="x", override="y"), way()), 0),
        ("dropped without a reason", count(way(status="dropped"), way()), 1),
        ("two recommendations", count(way(status="recommended", reason="x"), way(status="recommended", reason="x")), 1),
        ("the table names the conflict", "conflicts: no ratings (D-0001)" in table({"directions": [way(earlier=clash)]}), True),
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
        data = json.load(f)
    config = load_config()
    problems = check(data, load_goals(config), record_finder(config))
    print(table(data))
    print(f"\n{len(data.get('directions') or [])} directions, {len(problems)} problems", *("- " + p for p in problems), sep="\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
