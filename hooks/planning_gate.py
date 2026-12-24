#!/usr/bin/env python3
# input: Claude Code UserPromptSubmit, PreToolUse or Stop hook JSON on stdin, the session transcript, workflow.json
# output: planning gate decision; a reminder to scope a new problem, or a refusal of unplanned edits, unchecked commits, unapproved paid runs, hand-drawn diagrams and unverified builds
"""Hook: scope first, plan before building, verify against what was agreed, check before committing, ask before spending.

Telling an assistant to use its tools is not enough; in long sessions it goes back to doing things by hand. Each rule
below is off until its setting exists in workflow.json at the project root, under "planning_gate":

  "new_problem"     regex. A long message that matches and was not preceded by problem-scoping gets a reminder (nothing is blocked).
  "product_files"   regex for files the customer ends up using, e.g. "\\\\.(swift|tsx?)$". With it:
                      editing more than "file_limit" (default 2) of them for one request needs a plan that build_plan.py passed
                      ("0 problems" in its output; a run that lists problems does not count);
                      committing after such edits needs every script in "before_commit" to have run since the last edit.
  "verify_on_stop"  true: a turn that edited more than "file_limit" product files does not end until "build_plan.py plan.json --verify"
                    has run after the last edit. The same stop is never refused twice.
  "paid_commands"   list of command fragments that cost money. They run only with APPROVED_BY="<the person's words in this
                    session>" or APPROVED_BY="skill:<a skill invoked in this session>" in front.
  "diagram"         {"marker": "<text only your diagram generator writes>", "how": "<command to use instead>"}. An SVG passed to
                    a show_widget tool without the marker is refused; the comment "hand-drawn: <reason>" lets one through.

The gate never blocks on its own failure: an unreadable transcript or an error lets the call through.

Settings (.claude/settings.json): UserPromptSubmit and Stop without a matcher, PreToolUse with "Edit|Write|MultiEdit|NotebookEdit|Bash|.*show_widget".

    python3 planning_gate.py --selftest
"""
import json
import os
import re
import sys
import tempfile

LONG_MESSAGE = 80      # shorter messages are answers or small requests, not new problems
FILE_LIMIT = 2         # product files one request may touch without a plan
PLAN_PASSED = re.compile(r"\b0 problems")
RECENT_MESSAGES = 2    # a plan shown before "go ahead" still counts
TAIL_BYTES = 48 * 1024 * 1024
NOT_PERSON = ("This session is being continued", "Stop hook feedback", "[Request interrupted", "<task-notification", "Caveat:")
SHELL_EDIT = re.compile(r"sed -i|write_text|\.write\(|open\([^)]*['\"][wa]['\"]|>\s*['\"]?[^\s'\"&|;]+\.\w+|\bgit apply\b|\bpatch\b")
COMMIT = re.compile(r"\bgit\b[^\n|;&]*\scommit\b")
APPROVED = re.compile(r"APPROVED_BY=(?:\"([^\"]+)\"|'([^']+)')")
NEW_FILE_TEXT = re.compile(r"(cat\s*>+[^\n<|;&]*<<-?\s*(['\"]?)(\w+)\2[^\n]*\n).*?(\n\s*\3(?=\n|$))", re.S)


def settings():
    path = os.environ.get("WORKFLOW_CONFIG") or os.path.join(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(), "workflow.json")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f).get("planning_gate") or {}


def squash(s):
    return re.sub(r"\s+", "", s or "").lower()


def shell(data):
    """The command without the text it writes into new files (`cat > file <<EOF`). Heredocs that get executed stay."""
    return NEW_FILE_TEXT.sub(r"\1\4", str(data.get("command", "")))


def person_text(row):
    """What the person typed; empty for tool results, summaries and system notices."""
    if row.get("type") != "user" or row.get("isMeta") or row.get("isSidechain") or row.get("isCompactSummary"):
        return ""
    content = (row.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return ""
        content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    text = re.sub(r"<system-reminder>.*?</system-reminder>", "", content or "", flags=re.S).strip()
    return "" if text.startswith(NOT_PERSON) else text


def events(transcript):
    """("said", text), ("tool", name, input, id) and ("result", id, text) in order, read from the end of the transcript."""
    out, seen = [], set()
    with open(transcript, "rb") as f:
        f.seek(0, os.SEEK_END)
        f.seek(max(0, f.tell() - TAIL_BYTES))
        lines = f.read().split(b"\n")
    for line in lines:
        if b'"tool_use"' not in line and b'"user"' not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or (row.get("uuid") and row["uuid"] in seen):
            continue
        seen.add(row.get("uuid"))
        text = person_text(row)
        if text:
            out.append(("said", text))
        elif row.get("type") == "assistant" and not row.get("isSidechain"):
            for b in (row.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    out.append(("tool", b.get("name", ""), b.get("input") or {}, b.get("id")))
        elif row.get("type") == "user" and not row.get("isSidechain"):
            content = (row.get("message") or {}).get("content")
            for b in content if isinstance(content, list) else []:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    c = b.get("content")
                    text = c if isinstance(c, str) else "\n".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
                    out.append(("result", b.get("tool_use_id"), text))
    return out


def product_files(name, data, pattern):
    if name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        paths = [str(data.get("file_path") or data.get("notebook_path") or "")]
    elif name == "Bash" and SHELL_EDIT.search(shell(data)):
        paths = re.findall(r"[^\s'\"=:(),\[\]]+\.\w+", shell(data))
    else:
        return set()
    return {os.path.basename(p) for p in paths if re.search(pattern, p)}


def since(log, messages):
    at = [i for i, e in enumerate(log) if e[0] == "said"]
    return log[at[-messages] if len(at) >= messages else 0:]


def ran(log, script):
    call = re.compile(r"python3?\s[^\n;|&]*" + re.escape(script) + r"(?![^\n;|&]*--selftest)")
    return any(e[0] == "tool" and e[1] == "Bash" and call.search(str(e[2].get("command", ""))) for e in log)


def passed(log, script, mark):
    """Did a run of `script` print `mark`?"""
    ids = {e[3] for e in log if ran([e], script)}
    return any(e[0] == "result" and e[1] in ids and mark.search(e[2]) for e in log)


def unverified(log, conf):
    """Number of product files edited for this request, if over the limit and build_plan.py --verify has not run since the last edit."""
    now = since(log, 1)
    edits = [(i, product_files(e[1], e[2], conf["product_files"])) for i, e in enumerate(now) if e[0] == "tool"]
    edits = [(i, files) for i, files in edits if files]
    count = len(set().union(*(files for _, files in edits)))
    if count <= conf.get("file_limit", FILE_LIMIT):
        return 0
    after = [str(e[2].get("command", "")) for e in now[edits[-1][0]:] if e[0] == "tool" and e[1] == "Bash"]
    return 0 if any("build_plan.py" in c and "--verify" in c for c in after) else count


def skills_used(log):
    return {str(e[2].get("skill", "")).split(":")[-1] for e in log if e[0] == "tool" and e[1] == "Skill"}


def reminder(text, log, conf):
    if not conf.get("new_problem") or len(text) < conf.get("long_message", LONG_MESSAGE) or not re.search(conf["new_problem"], text, re.I):
        return None
    if "problem-scoping" in skills_used(since(log, RECENT_MESSAGES)):
        return None
    return ("[planning gate] This looks like a new problem or a question of direction. Run problem-scoping before offering a solution: agree on the problem "
            "first, one question at a time. Offer directions only as a table that direction_compare.py passes. If the person asked to build something, "
            "start with build_plan.py. Ignore this for a small fix or a factual question.")


def runs(command, what):
    """Does the command really run `what`? A script counts when python or a path calls it, not when its name appears in text."""
    start = r"(?:^|[;&|(]\s*)(?:\w+=(?:\"[^\"]*\"|'[^']*'|\S+)\s+)*"
    direct = start + (r"[^\s'\";&|]*/" if what.endswith(".py") else r"\s*")
    return bool(re.search(r"(?:python3?\s[^\n;|&]*|" + direct + ")" + re.escape(what), command, re.M))


def refusal(name, data, log, conf):
    if name.endswith("show_widget"):
        rule, code = conf.get("diagram") or {}, str(data.get("widget_code", ""))
        if rule.get("marker") and code.lstrip().startswith("<svg") and rule["marker"] not in code and not re.search(r"hand-drawn:\s*\S", code):
            return f"This diagram was drawn by hand. Use {rule.get('how') or 'the diagram generator'}, or add the comment 'hand-drawn: <reason>' if it is not a diagram."
        return None
    command = shell(data) if name == "Bash" else ""
    paid = next((p for p in conf.get("paid_commands", []) if runs(command, p)), None)
    if paid and "--selftest" not in command:
        m = APPROVED.search(command)
        words = (m.group(1) or m.group(2)) if m else ""
        skill = words[6:].strip() if words.startswith("skill:") else ""
        by_person = not skill and len(squash(words)) > 1 and any(squash(words) in squash(e[1]) for e in log if e[0] == "said")
        if not by_person and not (skill and skill in skills_used(log)):
            return (f"'{paid}' costs money and nobody approved it. Ask the person what it is for and what it costs. Once approved, put APPROVED_BY=\"<their exact words>\" "
                    "in front, or APPROVED_BY=\"skill:<name>\" when a skill invoked in this session prescribes the run.")
    pattern = conf.get("product_files")
    if not pattern:
        return None
    if COMMIT.search(command):
        edits = [i for i, e in enumerate(log) if e[0] == "tool" and product_files(e[1], e[2], pattern)]
        for script in conf.get("before_commit", []) if edits else []:
            if not ran(log[edits[-1]:], script):
                return f"Run {script} after the last product edit and before this commit, and put what it lists as the assistant's own choices in the report."
    now = product_files(name, data, pattern)
    if not now:
        return None
    edited = set(now)
    for e in since(log, 1):
        if e[0] == "tool":
            edited |= product_files(e[1], e[2], pattern)
    if len(edited) > conf.get("file_limit", FILE_LIMIT) and not passed(since(log, RECENT_MESSAGES), "build_plan.py", PLAN_PASSED):
        return (f"This is product file number {len(edited)} for one request and no plan has passed. Write the plan JSON (requests, stored data, thresholds and screens, each "
                "with the person's decision or 'assistant: <reason>', and a verdict for every agreed step) and run build_plan.py until it prints '0 problems'.")
    return None


def decide(event, conf):
    if not conf:
        return None
    kind = event.get("hook_event_name", "")
    if kind == "UserPromptSubmit":
        text = person_text({"type": "user", "message": {"content": event.get("prompt", "")}})
        note = reminder(text, events(event["transcript_path"]) + [("said", text)], conf)
        return {"hookSpecificOutput": {"hookEventName": kind, "additionalContext": note}} if note else None
    if kind == "Stop":
        if event.get("stop_hook_active") or not conf.get("verify_on_stop") or not conf.get("product_files"):
            return None
        count = unverified(events(event["transcript_path"]), conf)
        return {"decision": "block", "reason": f"{count} product files were edited and not compared with what was agreed. Run build_plan.py <plan.json> --verify, then report "
                "how many agreed steps are built as agreed and which are not checked."} if count else None
    name = event.get("tool_name", "")
    why = refusal(name, event.get("tool_input") or {}, [] if name.endswith("show_widget") else events(event["transcript_path"]), conf)
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}} if why else None


def selftest():
    conf = {"new_problem": r"problem|direction", "product_files": r"\.swift$", "before_commit": ["decision_check.py"], "verify_on_stop": True, "paid_commands": ["reader.py", "claude -p"],
            "diagram": {"marker": "data-generator", "how": "diagram.py"}}

    def said(text):
        return {"type": "user", "message": {"content": text}}

    def used(name, **data):
        return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": data}]}}

    def sh(command):
        return used("Bash", command=command)
    a, b, third = used("Edit", file_path="/app/A.swift"), used("Edit", file_path="/app/B.swift"), {"file_path": "/app/C.swift"}
    long, verify = "The direction is unclear to me. " * 4, sh("python3 tools/build_plan.py plan.json --verify")

    def plan(result="3 choices; 0 problems"):
        call = sh("python3 tools/build_plan.py plan.json")
        call["message"]["content"][0]["id"] = "t1"
        return call, {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": result}]}]}}
    with tempfile.TemporaryDirectory() as d:
        def run(rows, **event):
            path = os.path.join(d, "t.jsonl")
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(json.dumps({**r, "uuid": str(i)}) for i, r in enumerate(rows)) + "\n{broken")
            return decide({"transcript_path": path, **event}, conf) is not None

        def tool(name, data, *rows):
            return run(rows, hook_event_name="PreToolUse", tool_name=name, tool_input=data)

        def prompt(text, *rows):
            return run(rows, hook_event_name="UserPromptSubmit", prompt=text)

        def stop(*rows, **event):
            return run(rows, hook_event_name="Stop", **event)

        def bash(command, *rows):
            return tool("Bash", {"command": command}, *rows)
        cases = [
            ("third product file without a plan", tool("Edit", third, said("build"), a, b), True),
            ("same file again", tool("Edit", {"file_path": "/app/B.swift"}, said("build"), a, b), False),
            ("plan passed before 'go'", tool("Edit", third, said("build"), *plan(), said("go"), a, b), False),
            ("a plan that still lists problems", tool("Edit", third, said("build"), *plan("3 choices; 10 problems"), a, b), True),
            ("many edits and no verification", stop(said("build"), a, b, used("Edit", **third)), True),
            ("verified after the last edit", stop(said("build"), a, b, used("Edit", **third), verify), False),
            ("edited again after verifying", stop(said("build"), a, b, used("Edit", **third), verify, a), True),
            ("edits of an earlier request", stop(said("build"), a, b, used("Edit", **third), said("why?")), False),
            ("the same stop is not refused twice", stop(said("build"), a, b, used("Edit", **third), stop_hook_active=True), False),
            ("a selftest is not a plan", tool("Edit", third, said("build"), sh("python3 build_plan.py --selftest"), a, b), True),
            ("a summary is not the person", tool("Edit", third, said("build"), a, b, said("This session is being continued from")), True),
            ("edits through the shell count", bash("sed -i s/a/b/ C.swift", said("build"), a, b), True),
            ("reading does not count", bash("grep -n x C.swift 2>/dev/null", said("build"), a, b), False),
            ("a new product file written by the shell counts", bash("cat > C.swift <<'E'\nlet a = 1\nE", said("build"), a, b), True),
            ("names inside a new script do not count", bash("cat > t.py <<'E'\na = 'C.swift'\nE", said("build"), a, b), False),
            ("commit without the check", bash("git commit -m x", said("go"), a), True),
            ("commit after the check", bash("git commit -m x", said("go"), a, sh("python3 decision_check.py")), False),
            ("check before the last edit does not count", bash("git commit -m x", said("go"), sh("python3 decision_check.py"), a), True),
            ("commit without product edits", bash("git commit -m x", said("go")), False),
            ("commit words inside a new script", bash("cat > t.py <<'E'\nx = 'git commit -m x'\nE", said("go"), a), False),
            ("commit after writing a file", bash("cat > t.py <<'E'\nx = 1\nE\ngit commit -m x", said("go"), a), True),
            ("paid run without approval", bash("python3 reader.py", said("do it")), True),
            ("paid run with the person's words", bash('APPROVED_BY="use the API" python3 reader.py', said("Sure, use the API.")), False),
            ("paid run with invented words", bash('APPROVED_BY="use the API" python3 reader.py', said("why?")), True),
            ("paid run by a skill not invoked", bash('APPROVED_BY="skill:review" python3 reader.py', said("go")), True),
            ("paid run by an invoked skill", bash('APPROVED_BY="skill:review" python3 reader.py', said("go"), used("Skill", skill="review")), False),
            ("a paid tool named inside text", bash("python3 - <<'E'\nrow = ['| reader.py']\nE\ngit add a/reader.py", said("go")), False),
            ("a paid tool called by its path", bash("cd x && ./a/reader.py", said("go")), True),
            ("a paid run on the second line", bash("cd x\nA=1 claude -p hi", said("go")), True),
            ("a paid run after a mere mention", bash("cat reader.py | claude -p", said("go")), True),
            ("reading a paid tool is free", bash("sed -n 1,9p reader.py", said("go")), False),
            ("hand-drawn diagram", tool("mcp__x__show_widget", {"widget_code": "<svg></svg>"}), True),
            ("generated diagram", tool("mcp__x__show_widget", {"widget_code": "<svg data-generator></svg>"}), False),
            ("new problem gets a reminder", prompt(long, said("before")), True),
            ("no reminder right after scoping", prompt(long, said("before"), used("Skill", skill="problem-scoping")), False),
            ("no reminder for a short answer", prompt("no problem", said("before")), False),
        ]
    failed = [name for name, got, want in cases if got != want]
    if decide({"hook_event_name": "PreToolUse", "tool_name": "Edit", "tool_input": third}, {}) is not None:
        failed.append("no settings means no gate")
    for name in failed:
        print("FAIL:", name)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main():
    if "--selftest" in sys.argv:
        return selftest()
    try:
        result = decide(json.load(sys.stdin), settings())
    except Exception as e:  # never block the work on the gate's own failure
        print(f"planning_gate skipped: {e!r}", file=sys.stderr)
        return 0
    if result:
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
