#!/usr/bin/env python3
# input: decision files (decisions/*.md with front matter) and a Claude Code PostToolUse hook JSON on stdin (Read, Edit, Write)
# output: active decisions for a file; added to the assistant's context, or broken decision links with --check
"""Surface the decisions that govern a file when the assistant opens or edits it.

Rework often starts when an assistant redoes something that was already decided,
or follows a decision that was later replaced. Each decision is one small file:

    ---
    id: D-0003
    title: Specs are written before tasks are opened
    status: active            # active | superseded | retired
    date: 2026-03-02
    decided_by: product owner # a role, not a name
    applies_to: [specs/**, tasks/**]
    supersedes: D-0001
    superseded_by:
    ---
    Why, what it rules out, where it came from.

When a matching file is read or edited, the hook adds the active decisions to the
assistant's context, once per decision per session. Replaced decisions are not
shown as rules; the active one names what it replaced.

Settings (.claude/settings.json):
  "PostToolUse": [{"matcher": "Read|Edit|Write",
                   "hooks": [{"type": "command", "command": "python3 $HOME/.claude/assistant-workflow/hooks/decision_notice.py"}]}]
Environment: DECISIONS_DIR (default decisions, relative to the project root).

    python3 decision_notice.py --path specs/login.md   # list decisions for a path
    python3 decision_notice.py --check                 # broken links, missing fields (exit 1 if any)
    python3 decision_notice.py --selftest
"""
import fnmatch
import glob
import json
import os
import sys
import tempfile

REQUIRED = ("id", "title", "status", "date", "applies_to")
STATUSES = ("active", "superseded", "retired")


def parse(path):
    """Front matter as a dict. Lists may be [a, b] or '- item' lines."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if not text.startswith("---"):
        return None
    head, _, body = text[3:].partition("\n---")
    meta, key = {}, None
    for line in head.splitlines():
        if not line.strip():
            continue
        if line.lstrip().startswith("- ") and key:
            if meta.get(key) in (None, ""):
                meta[key] = []
            if isinstance(meta[key], list):
                meta[key].append(line.strip()[2:].strip())
            continue
        k, sep, v = line.partition(":")
        if not sep:
            continue
        key, v = k.strip(), v.split(" #")[0].strip()
        if v.startswith("[") and v.endswith("]"):
            meta[key] = [x.strip().strip("\"'") for x in v[1:-1].split(",") if x.strip()]
        else:
            meta[key] = v
    meta["_body"] = body.strip()
    meta["_path"] = path
    return meta


def load(root):
    folder = os.path.join(root, os.environ.get("DECISIONS_DIR", "decisions"))
    out = []
    for p in sorted(glob.glob(os.path.join(folder, "*.md"))):
        d = parse(p)
        if d:
            if isinstance(d.get("applies_to"), str):
                d["applies_to"] = [d["applies_to"]] if d["applies_to"] else []
            out.append(d)
    return out


def matching(decisions, rel_path):
    rel_path = rel_path.replace(os.sep, "/")
    return [d for d in decisions if d.get("status") == "active"
            and any(fnmatch.fnmatch(rel_path, pat) for pat in d.get("applies_to", []))]


def check(decisions):
    problems, ids = [], {d.get("id") for d in decisions}
    by_id = {d.get("id"): d for d in decisions}
    for d in decisions:
        name = d.get("id") or d["_path"]
        for k in REQUIRED:
            if not d.get(k):
                problems.append(f"{name}: missing '{k}'")
        if d.get("status") and d["status"] not in STATUSES:
            problems.append(f"{name}: status must be one of {', '.join(STATUSES)}")
        nxt = d.get("superseded_by")
        if nxt and nxt not in ids:
            problems.append(f"{name}: superseded_by {nxt} does not exist")
        if nxt and d.get("status") == "active":
            problems.append(f"{name}: has superseded_by but is still active")
        prev = d.get("supersedes")
        if prev and prev not in ids:
            problems.append(f"{name}: supersedes {prev}, which does not exist")
        elif prev and by_id[prev].get("status") == "active":
            problems.append(f"{name}: supersedes {prev}, which is still active")
    return problems


def describe(d):
    extra = f" (replaces {d['supersedes']})" if d.get("supersedes") else ""
    return f"- {d['id']} {d['title']}{extra} [{d.get('date', '')}] - {os.path.relpath(d['_path'])}"


def hook(event):
    data = event.get("tool_input") or {}
    path = data.get("file_path") or data.get("notebook_path")
    if not path:
        return None
    root = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    rel = os.path.relpath(os.path.abspath(path), root)
    if rel.startswith(".."):
        return None
    hits = matching(load(root), rel)
    state_file = os.path.join(tempfile.gettempdir(), f"decision_notice_{event.get('session_id', 'none')}.json")
    try:
        shown = set(json.load(open(state_file)))
    except (OSError, ValueError):
        shown = set()
    new = [d for d in hits if d["id"] not in shown]
    if not new:
        return None
    with open(state_file, "w") as f:
        json.dump(sorted(shown | {d["id"] for d in new}), f)
    text = f"Active decisions for {rel} (follow them, or ask before going against one):\n" + "\n".join(describe(d) for d in new)
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}


def selftest():
    failed = []
    with tempfile.TemporaryDirectory() as root:
        os.makedirs(os.path.join(root, "decisions"))
        files = {
            "D-0001.md": "---\nid: D-0001\ntitle: Old rule\nstatus: superseded\ndate: 2026-01-01\napplies_to: [specs/**]\nsuperseded_by: D-0002\n---\nold\n",
            "D-0002.md": "---\nid: D-0002\ntitle: New rule\nstatus: active\ndate: 2026-02-01\napplies_to:\n  - specs/**\nsupersedes: D-0001\n---\nnew\n",
            "D-0003.md": "---\nid: D-0003\ntitle: Broken\nstatus: active\ndate: 2026-02-02\napplies_to: [app/*]\nsuperseded_by: D-0009\n---\n",
        }
        for name, text in files.items():
            open(os.path.join(root, "decisions", name), "w").write(text)
        ds = load(root)
        hits = [d["id"] for d in matching(ds, "specs/login/flow.md")]
        if hits != ["D-0002"]:
            failed.append(f"matching returned {hits}")
        problems = check(ds)
        if len(problems) != 2 or not all("D-0003" in p for p in problems):
            failed.append(f"check returned {problems}")
        event = {"session_id": "selftest-" + str(os.getpid()), "cwd": root,
                 "tool_input": {"file_path": os.path.join(root, "specs", "a.md")}}
        first, second = hook(event), hook(event)
        if not first or "D-0002" not in first["hookSpecificOutput"]["additionalContext"]:
            failed.append("hook did not report D-0002")
        if second is not None:
            failed.append("hook repeated a decision in the same session")
        try:
            os.remove(os.path.join(tempfile.gettempdir(), f"decision_notice_{event['session_id']}.json"))
        except OSError as e:
            print("WARN: could not remove selftest state:", e)
    for f in failed:
        print("FAIL:", f)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main():
    args = sys.argv[1:]
    if "--selftest" in args:
        return selftest()
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    if "--check" in args:
        problems = check(load(root))
        for p in problems:
            print(p)
        print(f"{len(problems)} problem(s)")
        return 1 if problems else 0
    if "--path" in args:
        rel = args[args.index("--path") + 1]
        for d in matching(load(root), rel):
            print(describe(d))
        return 0
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    result = hook(event)
    if result:
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
