#!/usr/bin/env python3
# input: cases.json, moments from earlier sessions in which the person corrected something or was content
# output: replay report; for every case what each of the four steps does with it now, the time and the usage
# closest: collab_metrics, it counts corrections in finished sessions and this one runs the steps on a moment that is over
# when: a hook, the reader or the records it reads were changed and it has to show whether the same corrections would come again
"""Run the four steps on moments that are over.

Each case is one message with what was said before it. The reader sees only what existed then: a tool or decision made after the correction would
give the answer away. The real gate decides over a transcript made for the case; no assistant works in between, so the report says what the steps
would have shown, refused and found, not what an assistant would have done with it.

  [{"id": "...", "source": "<where it stands>", "root": "<project>", "config": "<workflow.json for it>", "before": "2026-03-02T10:00:00Z",
    "recent": "<what was said before>", "message": "<the person's words>",
    "expect": {"kind": ["correction"], "any_of": ["<tool or decision that should be found>"],        # all optional
               "ask": true},                       # should the person be asked? false when a file says it, or when it was said already
    "edit": "<a result file this message is about>",                                                 # would an edit without that tool be refused?
    "text": "<what was written then>", "quote": "<the words the person objected to, empty when it was fine>"}]

The cases hold somebody's words: keep the file out of a public repository.

    python3 replay.py cases.json --only ID --only ID     # every case is one call of the small model, and two of the judges when it has a text
    python3 replay.py cases.json --dry                   # no call: what each case would show the reader, and how much
    python3 replay.py cases.json --model sonnet --no-text   # another model for the reader; the judges are not asked
    python3 replay.py cases.json --again OUT.json        # no call: the answers of an earlier run, judged again
    python3 replay.py --selftest                         # no call
"""
import argparse
import json
import os
import re
import sys
import tempfile

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(KIT, "tools"), os.path.join(KIT, "hooks")]
import check_result  # noqa: E402
import pick  # noqa: E402


LEAK_CHARS = 8      # a part of the message this long that stands in the catalogue gives the answer away (assistant judgment)


def gate_on(case, choice, conf):
    """(what the gate says to an edit that names no tool, what it says once all that was asked for is there)"""
    import planning_gate as gate
    own, call = gate.settings(), ("Edit", {"file_path": os.path.join(pick.root(), case["edit"])})
    earlier = [("said", "x"), ("tool", *call, "t0"), ("said", case["message"])]

    def waits(log):          # only the four steps; a plan and the other rules are not what is tried here
        return gate.tool_first(*call, log, own, choice) or gate.tools_unnamed(*call, log, own) or gate.left_open(*call, log, own, choice)
    bare = waits(earlier)
    say, word = pick.words(conf), gate.named_rule(own).get("word") or "Tools"
    listed = [t["name"] for t in choice["tools"]] or [t["name"] for t in pick.catalog(conf)["tools"][:1]]
    told = "\n".join([f"{word}: " + ", ".join(f"`{n}`" for n in listed), f"{say['decisions']}: x y", f"{say['found']}: nothing but a trial here", f"{say['missed']}: {say['check']} - `x`", f"{(own.get('fix_tool_first') or {}).get('fine') or gate.FINE}: nothing here can be made"])
    handed = "; ".join(gate.checks.name_of(f) for f in gate.checks.taking(case["edit"], gate.checks.features(gate.checks.settings())))
    return bare, waits([*earlier, ("wrote", told), ("tool", "Bash", {"command": "python3 tool_registry.py --find x"}, "t1")]), handed


def one(case, dry=False, given=None, model=None, judges=True):
    """A row of the report. The environment says which project is meant. `given` is the row of an earlier run: its answers are used and nothing is called."""
    os.environ["CLAUDE_PROJECT_DIR"] = os.path.expanduser(case.get("root") or os.getcwd())
    if case.get("config"):
        os.environ["WORKFLOW_CONFIG"] = os.path.abspath(case["config"])
    conf, want = pick.options(), case.get("expect") or {}
    if not conf:
        raise ValueError(f"{case['id']}: the reader is off in that project")
    cat = pick.catalog(conf, case.get("before"))
    names = {t["name"] for t in cat["tools"]} | {d["id"] for d in cat["decisions"]}
    row = {"id": case["id"], "there": [n for n in want.get("any_of") or [] if n in names], "size": len(pick.listing(cat)), "took": []}
    lines = pick.listing(cat).splitlines()
    row["lines"] = [line for line in lines for n in row["there"] if line.startswith(f"- {n}: ")]
    words = [pick.squash(p) for p in [case.get("quote") or "", *re.split(r"[.?!\n\"]+", case["message"])] if len(pick.squash(p)) >= LEAK_CHARS]
    row["leaks"] = [line for line in lines if any(w in pick.squash(line) for w in words)]
    if dry:
        return row
    if given and "choice" in given:
        late = [d["id"] for d in given["choice"]["decisions"] if d["id"] not in names] + [t["name"] for t in given["choice"]["tools"] if t["name"] not in names]
        row.update({k: given[k] for k in ("both", "single", "check", "one_saw", "took", "failed") if k in given}, late=late)
    try:
        choice, took = (given["choice"], None) if given else pick.pick(case["message"], case.get("recent") or "", conf, case.get("before"), model)
    except Exception as e:          # a late or broken answer is a result of this test, not its end
        return {**row, "failed": f"{type(e).__name__}: {str(e)[:200]}"}
    row["took"] += [took] if took else []
    found = [t["name"] for t in choice["tools"]] + [d["id"] for d in choice["decisions"]]
    row.update(choice=choice, asks=None if want.get("ask") is None else bool(choice.get("ask")) == want["ask"], kind=None if not want.get("kind") else choice["kind"] in want["kind"], find=None if not row["there"] else bool(set(found) & set(row["there"])))
    if case.get("edit"):
        row["refused"], row["still"], row["handed"] = gate_on(case, choice, conf)
        row["required"] = [n for n in row["there"] if n in (row["handed"] or "")]
    if case.get("text") and not given and judges:
        try:
            both, single, used = check_result.read(case["text"], choice, conf)
            row["took"] += used
            hit = lambda found: any(check_result.same_place(x["quote"], case["quote"]) for x in found) if case.get("quote") else False
            row.update(both=both, single=single, check=hit(both) if case.get("quote") else not both, one_saw=hit(single))
        except Exception as e:
            row["failed"] = f"{type(e).__name__}: {str(e)[:200]}"
    return row


def report(rows):
    mark = {True: "yes", False: "NO", None: "-"}
    out = ["| Case | Meaning | Asks when it should | Found by the reader | Required by kind | Refused without it | Passes with it | Check |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        gate = ("yes" if r["refused"] else "NO", "NO" if r["still"] else "yes") if "refused" in r else ("-", "-")
        out.append(f"| {r['id']} | {mark[r.get('kind')]} | {mark[r.get('asks')]} | {mark[r.get('find')]} | {', '.join(r.get('required') or []) or '-'} | {gate[0]} | {gate[1]} | {mark[r.get('check')]}{' (one reader saw it)' if r.get('one_saw') and not r.get('check') else ''} |" if "failed" not in r else f"| {r['id']} | failed: {r['failed']} | | | | | | |")
    out += [f"{r['id']}: the reader was shown what did not exist yet ({', '.join(r['late'])}), so this case does not count" for r in rows if r.get("late")]
    took = [t for r in rows for t in r["took"]]
    for model in sorted({t["model"] for t in took}):
        own = [t for t in took if t["model"] == model]
        out.append(f"{model}: {len(own)} calls, {min(t['seconds'] for t in own)} to {max(t['seconds'] for t in own)} seconds, {sum(t['usd'] or 0 for t in own):.3f} USD of usage, {sum(t['new'] for t in own)} new and {sum(t['kept'] for t in own)} kept input tokens, {sum(t['out'] for t in own)} written")
    return "\n".join(out)


def selftest():
    failed = []
    with tempfile.TemporaryDirectory() as d:
        model = ("import json,sys\nrules=sys.argv[sys.argv.index('--system-prompt')+1]\n"
                 "a=[{'quote':'on white','kind':'two readings','why':'w'}] if 'JSON list' in rules else {'kind':'correction','stage':'develop','tools':[{'name':'weigh','why':''}] if '- weigh' in rules else [],'decisions':[],'corrections':[],'about':'x','explains':False,'ask':{'missing':'how heavy it may be'}}\n"
                 "print(json.dumps({'type':'result','result':json.dumps(a),'usage':{},'total_cost_usd':0.5}))\n")
        conf = {"reader": {"on": True, "command": [sys.executable, os.path.join(d, "model.py")]}, "planning_gate": {"documents": r"letters/", "tools_named": {}, "fix_tool_first": {}}}
        for name, text in {"tools/weigh.py": "# input: a parcel\n# output: its weight\n# feature: " + json.dumps({"name": "all", "takes": "parcel", "makes": "its weight", "files": "letters/", "check": True, "run": "python3 {tool} {file}"}) + "\n", "model.py": model, "workflow.json": json.dumps(conf), "TOOLS.md": "Folders: `tools`\n| weigh | script |\n"}.items():
            os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
            with open(os.path.join(d, name), "w") as f:
                f.write(text)
        old = {k: os.environ.get(k) for k in ("CLAUDE_PROJECT_DIR", "WORKFLOW_CONFIG", "TOOLS_REGISTRY")}
        [os.environ.pop(k, None) for k in old]
        try:
            base = {"root": d, "message": "why is this so heavy?", "expect": {"kind": ["correction"], "any_of": ["weigh"]}, "edit": "letters/a.txt", "text": "it came on white paper", "quote": "on white paper"}
            now, then = one({**base, "id": "now"}), one({**base, "id": "then", "before": "2001-01-01"})
            fine = one({"root": d, "id": "fine", "message": "x", "text": "all on white here", "quote": ""})
            cases = [("all four steps", (now["kind"], now["find"], bool(now["refused"]), now["still"], now["check"]), (True, True, True, None, True)), ("a tool made later does not count", (then["there"], then["find"]), ([], None)),
                     ("asks, as it should and as it should not", (one({**base, "id": "a", "expect": {"ask": True}}, judges=False)["asks"], one({**base, "id": "b", "expect": {"ask": False}}, judges=False)["asks"]), (True, False)),
                     ("what its kind requires", now["required"], ["weigh"]),
                     ("something that was fine and is stopped", fine["check"], False), ("the usage is added up", report([now]).count("1 calls") == 3 and report([now, now]).count("1.000 USD") == 3, True), ("a dry run calls nothing", one({**base, "id": "dry"}, True)["took"], []),
                     ("words of the case in the catalogue", (now["leaks"], len(one({**base, "id": "x", "message": "what is its weight?", "quote": "its weight", "expect": {}}, True)["leaks"])), ([], 1)),
                     ("earlier answers are judged again without a call", (len(one({**base, "id": "now"}, given=now)["took"]), one({**base, "id": "now", "before": "2001-01-01"}, given=now)["late"]), (3, ["weigh"]))]
            failed = [f"{n}: got {got!r}, expected {want!r}" for n, got, want in cases if got != want]
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.update({k: v})
    for text in failed:
        print("FAIL:", text)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cases", nargs="?")
    ap.add_argument("--only", action="append")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--model", help="the model that reads the message, instead of the one in the settings")
    ap.add_argument("--no-text", action="store_true", help="leave the two judges out")
    ap.add_argument("--again", help="what --out wrote earlier: judge those answers again after the gate or the cases changed, without a call")
    ap.add_argument("--out", help="write everything the readers said to this file")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.cases:
        ap.error("cases.json is missing")
    with open(a.cases, encoding="utf-8") as f:
        cases = [c for c in json.load(f) if not a.only or c["id"] in a.only]
    rows, before = [], {}
    if a.again:
        with open(a.again, encoding="utf-8") as f:
            before = {r["id"]: r for r in json.load(f)}
        cases = [c for c in cases if c["id"] in before]
    for c in cases:
        rows.append(one(c, a.dry, before.get(c["id"]), a.model, not a.no_text))
        if a.out and not a.dry:          # after every case: a call that was paid for is not lost
            with open(a.out, "w", encoding="utf-8") as f:
                json.dump(rows, f, ensure_ascii=False, indent=1)
    print("\n".join("\n  ".join([f"{r['id']}: {r['size']} characters in the catalogue; there then: {', '.join(r['there']) or 'nothing it should find'}", *r["lines"], *(f"GIVES THE ANSWER AWAY {x}" for x in r["leaks"])]) for r in rows) if a.dry else report(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
