#!/usr/bin/env python3
# input: Claude Code session transcripts (.jsonl files or folders), optional patterns JSON and history file
# output: collaboration metrics; acceptance of offered options, additions, off-list answers, re-ask and rework rates, regressions
"""Measure whether an AI assistant's work is accepted, not how much it did.

Reads Claude Code transcripts (~/.claude/projects/<project>/*.jsonl) and counts:

  acceptance rate   share of decision requests (an assistant message with labelled options
                    'A.' 'B.' ... and a question) that the person answered by picking an option
                    or approving, in a short reply with nothing added
  with additions    picked an option but added conditions (the options were close, not right)
  outside options   answered with something that was not offered
  re-ask rate       share of human messages that ask what the assistant meant, or say it is too long
  rework rate       share of human messages that undo agreed work ("start over", "revert", ...)

These are proxies read from wording. Check a sample with --examples before trusting a change.
Contribution, as used in docs/metrics.md:
    contribution = acceptance x value per accepted item - failure rate x cost to undo a failure

Usage:
    python3 collab_metrics.py PATH [PATH ...] [--days 14] [--history metrics_history.jsonl]
                              [--patterns patterns.json] [--examples 10] [--json]
    python3 collab_metrics.py --selftest

Exit code: 1 when --history is given and a metric got worse beyond its threshold, else 0.
"""
import argparse
import glob
import json
import os
import re
import sys
import tempfile
import time

PATTERNS = {
    # option line: 'A. text', '**B)** text', '- C. text', 'Option D: text', Korean '가. text'
    "option_line": r"^\s*(?:[-*]\s*)?(?:\*\*)?(?:Option\s+)?([A-F]|[가-바])(?:\*\*)?\s*[.):]\s*(?:\*\*)?\s*\S",
    "label_in_reply": r"(?:^|[\s,.(/])([A-F]|[가-바])(?:$|[\s,.)/!]|안|로|으로|요)",
    "approve": r"^(yes|yep|ok|okay|sure|go( ahead)?|approved?|lgtm|sounds good|do it|네|예|응|ㅇㅇ+|좋아요?|좋습니다|승인|그래|진행해?|ㄱㄱ|고고)\b",
    "reask": r"what do you mean|don'?t understand|unclear|too long|shorter|confus|무슨 ?말|뭔 ?소리|이해(가)? ?안|무슨 ?뜻|너무 길|짧게|어려워",
    "rework": r"start over|from scratch|redo|revert|roll ?back|undo (that|this|it)|throw (it|this) away|처음부터 다시|다시 ?(만들|짜|작성)|되돌려|갈아엎|무용|쓸모 ?없|헛수고",
}
EXTRA_CHARS = 6           # characters left after removing the picked label or approval word; more counts as an addition
TAIL = 600                # characters at the end of the assistant text searched for the question mark
NOISE = re.compile(r"<(system-reminder|local-command-[a-z]+|command-[a-z]+|task-notification)[^>]*>.*?</\1>", re.S)
ITEM_SPLIT = re.compile(r"(?:^|\s)\d{1,2}[.)]\s+")   # '1. ' '2) ' at line start or after a space
THRESHOLDS = {"acceptance": -0.05, "reask": 0.015, "rework": 0.015}   # change that counts as a regression


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return ""


def human_text(row):
    """The person's words in a transcript row, or None for tool results, meta rows and system notes."""
    if row.get("type") != "user" or row.get("isMeta") or row.get("isSidechain"):
        return None
    content = (row.get("message") or {}).get("content")
    if isinstance(content, list) and any(isinstance(p, dict) and p.get("type") == "tool_result" for p in content):
        return None
    text = NOISE.sub("", text_of(content)).strip()
    if not text or text.startswith("<") or text.startswith("[Request interrupted"):
        return None
    return text


def turns(path, seen):
    """Yield (assistant_text_before, human_text) pairs from one transcript.
    `seen` holds message ids already counted: resumed and forked sessions repeat earlier rows."""
    assistant = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            uid = row.get("uuid")
            if uid in seen:
                continue
            if uid:
                seen.add(uid)
            if row.get("type") == "assistant" and not row.get("isSidechain"):
                t = text_of((row.get("message") or {}).get("content"))
                if t:
                    assistant.append(t)
                continue
            h = human_text(row)
            if h is not None:
                yield "\n".join(assistant), h
                assistant = []


def options_in(text, p):
    labels = []
    for line in text.splitlines():
        m = p["option_line"].match(line)
        if m and m.group(1) not in labels:
            labels.append(m.group(1))
    tail = text[-TAIL:]
    return labels if len(labels) >= 2 and ("?" in tail or "？" in tail) else []


def classify(reply, labels, p):
    """One reply may answer several numbered requests ('1. A 2. ok'); each item is judged on its own."""
    if p["reask"].search(reply):
        return "re-ask"
    items = [i.strip() for i in ITEM_SPLIT.split(reply.strip()) if i.strip()] or [""]
    verdicts = []
    for item in items:
        picked = [m for m in p["label_in_reply"].findall(" " + item + " ") if m in labels]
        approval = p["approve"].match(item.lower())
        if picked or approval:
            rest = item[approval.end():] if approval else item
            for label in picked:
                rest = rest.replace(label, "", 1)
            extra = len(re.sub(r"[\s.,!~:;()\-]", "", rest))
            verdicts.append("accepted" if extra <= EXTRA_CHARS else "with additions")
        else:
            verdicts.append("outside options")
    if all(v == "accepted" for v in verdicts):
        return "accepted"
    if any(v != "outside options" for v in verdicts):
        return "with additions"
    return "outside options"


def measure(paths, days, patterns):
    p = {k: re.compile(v, re.I | re.M) if k != "option_line" else re.compile(v, re.M) for k, v in patterns.items()}
    since = time.time() - days * 86400 if days else 0
    counts = {"human": 0, "reask": 0, "rework": 0, "requests": 0,
              "accepted": 0, "with additions": 0, "outside options": 0, "re-ask": 0}
    examples, seen = [], set()
    for path in paths:
        if os.path.getmtime(path) < since:
            continue
        for before, reply in turns(path, seen):
            counts["human"] += 1
            counts["reask"] += bool(p["reask"].search(reply))
            counts["rework"] += bool(p["rework"].search(reply))
            labels = options_in(before, p)
            if labels:
                kind = classify(reply, labels, p)
                counts["requests"] += 1
                counts[kind] += 1
                examples.append((kind, labels, reply[:160].replace("\n", " ")))
    return counts, examples


def rates(c):
    def r(a, b):
        return round(a / b, 3) if b else None
    return {"acceptance": r(c["accepted"], c["requests"]),
            "with_additions": r(c["with additions"], c["requests"]),
            "outside_options": r(c["outside options"], c["requests"]),
            "reask": r(c["reask"], c["human"]),
            "rework": r(c["rework"], c["human"])}


def regressions(now, before):
    out = []
    for key, limit in THRESHOLDS.items():
        a, b = now.get(key), before.get(key)
        if a is None or b is None:
            continue
        delta = a - b
        if (limit < 0 and delta <= limit) or (limit > 0 and delta >= limit):
            out.append(f"{key}: {b} -> {a}")
    return out


def expand(paths):
    files = []
    for p in paths:
        p = os.path.expanduser(p)
        files += sorted(glob.glob(os.path.join(p, "**", "*.jsonl"), recursive=True)) if os.path.isdir(p) else [p]
    return files


def report(c, r):
    pct = lambda v: "-" if v is None else f"{v * 100:.1f}%"
    return "\n".join([
        "| Metric | Value | Count |", "|---|---|---|",
        f"| Acceptance (picked as offered) | {pct(r['acceptance'])} | {c['accepted']} / {c['requests']} decision requests |",
        f"| Picked, with additions | {pct(r['with_additions'])} | {c['with additions']} |",
        f"| Outside the options | {pct(r['outside_options'])} | {c['outside options']} |",
        f"| Re-ask rate | {pct(r['reask'])} | {c['reask']} / {c['human']} human messages |",
        f"| Rework rate | {pct(r['rework'])} | {c['rework']} / {c['human']} human messages |"])


def selftest():
    def a(text):
        return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}

    def u(text):
        return {"type": "user", "message": {"content": text}}
    ask = "Two ways to scope this:\nA. Fix the login copy only\nB. Rewrite the whole onboarding\nI recommend A. Which one?"
    rows = [a(ask), u("A"),
            a(ask), u("B, but keep the current illustrations and ship it behind a flag"),
            a(ask), u("Neither. Remove the step entirely."),
            a(ask), u("what do you mean by onboarding?"),
            a("Done. 1. edited copy 2. ran tests"), u("thanks"),
            a("Here is the draft."), u("This is wrong, start over."),
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}},
            {"type": "user", "isMeta": True, "message": {"content": "meta"}},
            a(ask), u("ok"),
            a(ask), u("1. A 2. ok"),
            a(ask), u("1. A 2. ok but only on staging, and tell the designer first")]
    failed = []
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "s.jsonl")
        with open(path, "w") as f:
            f.write("\n".join(json.dumps(x) for x in rows) + "\n")
        c, ex = measure([path], 0, PATTERNS)
        r = rates(c)
        with open(os.path.join(d, "s_copy.jsonl"), "w") as f:      # a resumed session repeating the same rows
            f.write("\n".join(json.dumps(dict(x, uuid=str(i))) for i, x in enumerate(rows)) + "\n")
        with open(path, "w") as f:
            f.write("\n".join(json.dumps(dict(x, uuid=str(i))) for i, x in enumerate(rows)) + "\n")
        c, ex = measure([path, os.path.join(d, "s_copy.jsonl")], 0, PATTERNS)
        r = rates(c)
        expect = {"human": 9, "requests": 7, "accepted": 3, "with additions": 2, "outside options": 1, "re-ask": 1, "rework": 1}
        for k, v in expect.items():
            if c[k] != v:
                failed.append(f"{k}: expected {v}, got {c[k]}")
        if r["acceptance"] != round(3 / 7, 3):
            failed.append(f"acceptance: expected 0.429, got {r['acceptance']}")
        if regressions({"acceptance": 0.3, "rework": 0.02}, {"acceptance": 0.4, "rework": 0.0}) != \
                ["acceptance: 0.4 -> 0.3", "rework: 0.0 -> 0.02"]:
            failed.append("regression check")
    for f in failed:
        print("FAIL:", f)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--days", type=int, default=14, help="only transcripts changed in the last N days (0 = all)")
    ap.add_argument("--patterns", help="JSON file overriding any of: " + ", ".join(PATTERNS))
    ap.add_argument("--history", help="JSONL file: append this run and compare with the previous one")
    ap.add_argument("--examples", type=int, default=0, help="print N classified replies for a manual sample check")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.paths:
        ap.error("give transcript files or folders, e.g. ~/.claude/projects/<project>")
    patterns = dict(PATTERNS)
    if a.patterns:
        with open(a.patterns, encoding="utf-8") as f:
            patterns.update(json.load(f))
    c, examples = measure(expand(a.paths), a.days, patterns)
    r = rates(c)
    if a.json:
        print(json.dumps({"counts": c, "rates": r}, ensure_ascii=False, indent=1))
    else:
        print(report(c, r))
    for kind, labels, reply in examples[-a.examples:] if a.examples else []:
        print(f"[{kind}] options {'/'.join(labels)} <- {reply}")
    if not a.history:
        return 0
    previous = None
    if os.path.exists(a.history):
        with open(a.history, encoding="utf-8") as f:
            lines = [l for l in f.read().split("\n") if l.strip()]
            previous = json.loads(lines[-1]) if lines else None
    with open(a.history, "a", encoding="utf-8") as f:
        f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M"), "days": a.days, **r}) + "\n")
    worse = regressions(r, previous or {})
    for w in worse:
        print("WORSE:", w)
    return 1 if worse else 0


if __name__ == "__main__":
    sys.exit(main())
