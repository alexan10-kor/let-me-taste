#!/usr/bin/env python3
# input: Claude Code PreToolUse hook JSON on stdin (Write, Bash, browser and simulator control)
# output: deny decision; refuses a new script or long manual screen work before TOOLS.md was opened, and a script without an input/output header
"""PreToolUse hook: look up existing tools before writing a new one.

Blocks a new script (Write to a new .py/.sh/.js/.mjs file, or `cat > x.py <<EOF` in Bash) when:
  1. this session has not opened the tool registry (TOOLS.md) or run tool_registry.py, or
  2. the new script does not declare `input:` and `output:` in its first 40 lines.
Blocks driving a browser, simulator or desktop by hand for more than 10 calls while the registry has not been opened.

The registry rule clears as soon as the registry is opened. When the transcript cannot be read,
the hook lets the call through: it never blocks on its own failure.

Settings (.claude/settings.json):
  "PreToolUse": [{"matcher": "Write|Bash|mcp__.*(computer|browser_batch|control)",
                  "hooks": [{"type": "command", "command": "python3 $HOME/.claude/assistant-workflow/hooks/tools_first.py"}]}]
Environment: TOOLS_REGISTRY (default TOOLS.md) names the registry file.

    python3 tools_first.py --selftest
"""
import json
import os
import re
import sys
import tempfile

SCRIPT_EXT = (".py", ".sh", ".js", ".mjs")
HEAD_LINES = 40
HAND_STEPS = 10   # screen steps allowed by hand before the registry has to be opened
BY_HAND = re.compile(r"mcp__.*__(computer|browser_batch|control)$")
HEREDOC = re.compile(r"cat\s*>\s*['\"]?(\S+?\.(?:py|sh|js|mjs))['\"]?\s*<<")
FIELD = re.compile(r"^\s*(?:#|//|\*|\"\"\"|''')?\s*(input|output)\s*:\s*\S", re.I | re.M)


def registry_markers():
    return (os.environ.get("TOOLS_REGISTRY", "TOOLS.md"), "tool_registry")


def new_scripts(tool, data):
    """(path, text) pairs for scripts this call creates."""
    if tool == "Write":
        p = data.get("file_path", "")
        if p.endswith(SCRIPT_EXT) and not os.path.exists(p):
            return [(p, data.get("content", ""))]
    elif tool == "Bash":
        cmd = data.get("command", "")
        return [(p, cmd) for p in HEREDOC.findall(cmd) if not os.path.exists(p)]
    return []


def has_header(text):
    head = "\n".join(text.splitlines()[:HEAD_LINES + 5])
    kinds = {m.group(1).lower() for m in FIELD.finditer(head)}
    return {"input", "output"} <= kinds


def session_so_far(transcript):
    """(registry opened by an earlier tool call, screen steps done by hand). (None, 0) when the transcript cannot be read."""
    markers = registry_markers()
    opened, steps = False, 0
    try:
        with open(transcript, encoding="utf-8") as f:
            for line in f:
                if '"tool_use"' not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                content = (row.get("message") or {}).get("content")
                if row.get("type") != "assistant" or not isinstance(content, list):
                    continue
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "tool_use":
                        opened = opened or any(m in json.dumps(part.get("input"), ensure_ascii=False) for m in markers)
                        steps += bool(BY_HAND.match(part.get("name", "")))
    except (OSError, TypeError):
        return None, 0
    return opened, steps


def decide(event):
    scripts = new_scripts(event.get("tool_name", ""), event.get("tool_input") or {})
    by_hand = bool(BY_HAND.match(event.get("tool_name", "")))
    if not scripts and not by_hand:
        return None
    reasons = []
    opened, steps = session_so_far(event.get("transcript_path") or "")
    if by_hand and opened is False and steps >= HAND_STEPS:
        reasons.append(f"{steps} screen steps done by hand and {registry_markers()[0]} not opened. Look for a tool that does this, or write one, then use it.")
    if scripts and opened is False:
        reasons.append(f"Open {registry_markers()[0]} (or run tool_registry.py --find <output>) before writing a new script. "
                       "Reuse or extend a tool that already produces the output you need.")
    for path, text in scripts:
        if not has_header(text):
            reasons.append(f"{os.path.basename(path)}: declare '# input:' and '# output:' in the first {HEAD_LINES} lines "
                           "so the registry can find this tool by its output.")
    if not reasons:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": " ".join(reasons)}}


def selftest():
    with tempfile.TemporaryDirectory() as d:
        seen = os.path.join(d, "seen.jsonl")
        unseen = os.path.join(d, "unseen.jsonl")
        with open(seen, "w") as f:
            f.write(json.dumps({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "Read", "input": {"file_path": "/repo/TOOLS.md"}}]}}) + "\n")
        with open(unseen, "w") as f:
            f.write(json.dumps({"type": "user", "message": {"content": "please read TOOLS.md"}}) + "\n")
        step = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "mcp__browser__computer", "input": {}}]}}) + "\n"
        with open(seen) as f:
            opened = f.read()
        for name, text in (("few", step * 3), ("many", step * HAND_STEPS), ("many_seen", opened + step * HAND_STEPS)):
            with open(os.path.join(d, name), "w") as f:
                f.write(text)
        good = "#!/usr/bin/env python3\n# input: a csv\n# output: a table\n"
        new = os.path.join(d, "new.py")
        cases = [
            ("registry opened + header", {"tool_name": "Write", "transcript_path": seen,
                                          "tool_input": {"file_path": new, "content": good}}, False),
            ("registry not opened (user mention does not count)", {"tool_name": "Write", "transcript_path": unseen,
                                                                   "tool_input": {"file_path": new, "content": good}}, True),
            ("missing header", {"tool_name": "Write", "transcript_path": seen,
                                "tool_input": {"file_path": new, "content": "print(1)\n"}}, True),
            ("heredoc without header", {"tool_name": "Bash", "transcript_path": seen,
                                        "tool_input": {"command": f"cat > {new} <<'EOF'\nprint(1)\nEOF"}}, True),
            ("not a script", {"tool_name": "Write", "transcript_path": unseen,
                              "tool_input": {"file_path": os.path.join(d, "notes.md"), "content": "x"}}, False),
            ("a few screen steps by hand", {"tool_name": "mcp__browser__computer", "transcript_path": os.path.join(d, "few")}, False),
            ("many screen steps by hand", {"tool_name": "mcp__browser__computer", "transcript_path": os.path.join(d, "many")}, True),
            ("many screen steps after the registry", {"tool_name": "mcp__browser__computer", "transcript_path": os.path.join(d, "many_seen")}, False),
            ("unreadable transcript fails open", {"tool_name": "Write", "transcript_path": os.path.join(d, "nope"),
                                                  "tool_input": {"file_path": new, "content": good}}, False),
        ]
        failed = []
        for name, event, should_deny in cases:
            if (decide(event) is not None) != should_deny:
                failed.append(name)
                print("FAIL:", name)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main():
    if "--selftest" in sys.argv:
        return selftest()
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    result = decide(event)
    if result:
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
