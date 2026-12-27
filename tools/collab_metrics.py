#!/usr/bin/env python3
# input: decision files (decisions/*.md with front matter), optionally Claude Code session transcripts (.jsonl files or folders)
# output: reversed decisions; how many were reversed and why, how often a problem was reopened after it was built, plus the person's own lines that sound like a correction
"""Count the decisions that had to be reversed, and why.

A reversal is not bad in itself. People change their minds and learn new things. What an assistant can prevent is a reversal
that happened because it missed context that was already recorded, or misunderstood what was asked. So every replaced decision
says why, in its front matter:

    superseded_because: missed context | misunderstood | new information | changed mind

and only the first two count. The share is given with its numbers, because a few decisions prove nothing.

Transcripts are for finding reversals nobody wrote down. The tool prints the lines in which the person seems to correct or undo something,
word for word, and gives no rate: wording is too weak a signal to count. Read them and record the real ones as decisions.
It knows English phrases; add those of your language or your work in workflow.json: {"decisions": {"correction": "<regex>"}}.

A wrong problem found in the plan costs a sentence; found in the finished result it costs the result. So transcripts also give, for everything
that build_plan.py planned, how many messages the person wrote from the first plan to the last comparison, and whether the problem or
the way to solve it was changed only after something had been built.

    python3 collab_metrics.py                                             decisions of this project
    python3 collab_metrics.py ~/.claude/projects/<project> --days 14      and candidate lines of the last 14 days
    python3 collab_metrics.py --selftest

Environment: DECISIONS_DIR (default decisions, relative to the project root).
"""
import argparse
import glob
import json
import os
import re
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hooks"))
from decision_notice import CORRECTION, REASONS, load, options  # noqa: E402
from planning_gate import PLAN_FILES, PLAN_PASSED, PROBLEM, SOLUTION, events, person_text, ran, squash, written  # noqa: E402

PREVENTABLE = ("missed context", "misunderstood")
LINE = 200            # characters of a candidate line that are shown


def reversals(decisions):
    """(decisions made, [(reason or "", decision)] for the reversed ones)"""
    made = [d for d in decisions if d.get("status") in ("active", "superseded", "retired")]
    return made, [(str(d.get("superseded_because") or "").strip().lower(), d) for d in made if d["status"] == "superseded"]


def report(decisions):
    made, back = reversals(decisions)
    known = [r for r, _ in back if r in REASONS]
    counted = sum(r in PREVENTABLE for r in known)
    rows = ["| Reversed because | Decisions | Counts |", "|---|---|---|"]
    rows += [f"| {r} | {known.count(r)} | {'yes' if r in PREVENTABLE else 'no'} |" for r in REASONS]
    rows += ["", f"{counted} of {len(made)} decisions were reversed for a reason the assistant could have prevented."]
    rows += [f"- {d.get('id')} -> {d.get('superseded_by') or '?'} ({r}): {d.get('title')}" for r, d in back if r in REASONS]
    rows += [f"- {d.get('id')}: add superseded_because ({', '.join(REASONS)})" for r, d in back if r not in REASONS]
    return "\n".join(rows)


def said(paths, days):
    """(date, text) for every message the person typed. Rows repeated by resumed and forked sessions are read once."""
    since, seen = time.time() - days * 86400 if days else 0, set()
    for path in paths:
        if os.path.getmtime(path) < since:
            continue
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict) or (row.get("uuid") and row["uuid"] in seen):
                    continue
                seen.add(row.get("uuid"))
                text = "" if row.get("entrypoint") == "sdk-cli" else person_text(row)      # sdk-cli: a script ran claude -p
                if text:
                    yield str(row.get("timestamp") or "")[:10], text


def candidates(messages, more=None):
    """The sentence around each phrase that undoes something; `more` is the project's own regex."""
    out = []
    for date, text in messages:
        for line in text.splitlines():
            if CORRECTION.search(line) or more and re.search(more, line, re.I):
                out.append((date, line.strip()[:LINE]))
    return out


def courses(log):
    """What each planned thing went through: [{problem, messages (of the person, first plan to last comparison), reopened: ["problem" | "way", ...]}]"""
    out, now, calls, said_ = [], None, {}, 0
    for e in log:
        if e[0] == "said":
            said_ += 1
        elif e[0] == "tool":
            calls[e[3]] = "verify" if ran([e], "build_plan.py", "--verify") else "plan" if ran([e], "build_plan.py") else ""
            if now and written(e[1], e[2]) and not calls[e[3]]:
                now["built"] = True
        elif e[0] == "result" and calls.get(e[1]) and PROBLEM.search(e[2]) and (calls[e[1]] == "verify" or PLAN_PASSED.search(e[2])):
            problem, way, files = (squash(p.search(e[2]).group(1)) if p.search(e[2]) else "" for p in (PROBLEM, SOLUTION, PLAN_FILES))
            if not now or problem != now["key"] and files != now["files"]:          # another problem in other files is another piece of work
                now = {"problem": PROBLEM.search(e[2]).group(1), "from": said_, "messages": 0, "reopened": [], "built": False}
                out.append(now)
            elif now["built"] and problem != now["key"]:
                now["reopened"].append("problem")
                now["built"] = False
            elif now["built"] and way != now["way"]:
                now["reopened"].append("way")
                now["built"] = False
            now.update(key=problem, way=way, files=files, messages=said_ - now["from"])
    return out


def late(found):
    """The courses in two sentences and a line for each that was reopened."""
    if not found:
        return "No plan of build_plan.py in these transcripts, so nothing is known about problems reopened after building."
    middle, again = sorted(c["messages"] for c in found)[len(found) // 2], [c for c in found if c["reopened"]]
    return "\n".join([f"{len(found)} planned; the person wrote {middle} messages (median) from the first plan to the last comparison.",
                      f"{sum('problem' in c['reopened'] for c in found)} had the problem reopened after building, {sum('way' in c['reopened'] for c in found)} the way to solve it."]
                     + [f"- {c['problem'][:LINE]}: {', '.join(c['reopened'])} ({c['messages']} messages)" for c in again])


def expand(paths):
    files = []
    for p in map(os.path.expanduser, paths):
        files += sorted(glob.glob(os.path.join(p, "**", "*.jsonl"), recursive=True)) if os.path.isdir(p) else [p]
    return files


def selftest():
    def decision(i, status="active", **k):
        return {"id": f"D-{i:04}", "title": f"t{i}", "status": status, **k}
    book = [decision(1), decision(2, "superseded", superseded_by="D-0003", superseded_because="missed context"), decision(3),
            decision(4, "superseded", superseded_by="D-0005", superseded_because="Changed mind"), decision(5), decision(6, "superseded", superseded_by="D-0001"), {"id": "note"}]
    text = report(book)
    rows = [{"type": "user", "uuid": "1", "timestamp": "2026-01-05T00:00:00Z", "message": {"content": "Looks fine.\nBut start over with the header."}},
            {"type": "user", "uuid": "1", "timestamp": "2026-01-05T00:00:00Z", "message": {"content": "start over"}},
            {"type": "user", "uuid": "2", "isCompactSummary": True, "message": {"content": "The person said start over."}},
            {"type": "user", "uuid": "3", "origin": {"kind": "task-notification"}, "message": {"content": "revert"}},
            {"type": "user", "uuid": "4", "message": {"content": "<bash-input>git revert HEAD</bash-input>"}},
            {"type": "user", "uuid": "5", "message": {"content": [{"type": "tool_result", "content": "redo"}]}},
            {"type": "assistant", "uuid": "6", "message": {"content": [{"type": "text", "text": "I will start over."}]}},
            {"type": "user", "uuid": "7", "message": {"content": "thanks"}},
            {"type": "user", "uuid": "8", "entrypoint": "sdk-cli", "message": {"content": "redo the summary"}}]
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "s.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(r) for r in rows) + "\n{broken")
        messages = list(said(expand([d]), 0))
    checks = [("only preventable reasons count", "1 of 6 decisions were reversed" in text),
              ("a changed mind is listed, not counted", "| changed mind | 1 | no |" in text),
              ("a reversal without a reason is named", "- D-0006: add superseded_because" in text),
              ("only what the person typed is read, once", len(messages) == 2),
              ("the candidate is the person's own line", candidates(messages) == [("2026-01-05", "But start over with the header.")]),
              ("phrases of another language come from the settings", len(candidates([("", "Bitte zurück auf Anfang.")], "auf anfang")) == 1 and not candidates([("", "Bitte zurück auf Anfang.")]))]
    def planned(problem, way, files="src/**", after="", i=[0]):
        i[0] += 1
        return [("tool", "Bash", {"command": f"python3 build_plan.py p.json{after}"}, i[0]), ("result", i[0], f"Problem: {problem}\nSolution: {way}\nFiles: {files}\n0 problems")]
    edit, person = ("tool", "Edit", {"file_path": "src/a.ts"}, "e"), ("said", "and now?")
    course = courses([person, *planned("a", "x"), person, edit, *planned("a", "x", after=" --verify"), person, *planned("b", "x"), edit, *planned("b", "y")])
    checks += [("a problem changed after building, then the way", course[0]["reopened"] == ["problem", "way"] and course[0]["messages"] == 2 and len(course) == 1),
               ("a plan changed before anything was built", courses([person, *planned("a", "x"), *planned("b", "y"), edit])[0]["reopened"] == []),
               ("another problem in other files", len(courses([*planned("a", "x"), edit, *planned("b", "y", "docs/**")])) == 2),
               ("the sentence names both", "1 had the problem reopened after building, 1 the way" in late(course) and "nothing is known" in late([]))]
    failed = [name for name, ok in checks if not ok]
    for name in failed:
        print("FAIL:", name)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("paths", nargs="*", help="transcript files or folders, e.g. ~/.claude/projects/<project>")
    ap.add_argument("--days", type=int, default=14, help="only transcripts changed in the last N days (0 = all)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    decisions = load(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    print(report(decisions) if decisions else "No decision files yet. See examples/decisions/ for the format.")
    if a.paths:
        paths = expand(a.paths)
        recent = [p for p in paths if not a.days or os.path.getmtime(p) > time.time() - a.days * 86400]
        print("\n" + late([c for p in recent for c in courses(events(p))]))
        messages = list(said(paths, a.days))
        more = options({}).get("correction")
        found = candidates(messages, more)
        print(f"\nLines that may correct or undo something, from {len(messages)} messages the person typed. Read them; this is not a count of reversals.")
        print("Looked for English phrases" + (" and the ones in workflow.json." if more else " only. For another language set decisions.correction in workflow.json."))
        print("\n".join(f"- {date} {line}" for date, line in found) or "- none")
    return 0


if __name__ == "__main__":
    sys.exit(main())
