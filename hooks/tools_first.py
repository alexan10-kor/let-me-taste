#!/usr/bin/env python3
# input: Claude Code PreToolUse or Stop hook JSON on stdin (Write, Bash, browser and simulator control), the session transcript
# output: deny decision; refuses a new script or long manual screen work before TOOLS.md was opened, a script without an input/output header, a new tool that does not name the closest existing one, and a one-off program run again instead of saved
"""Hook: look up existing tools before writing a new one, and keep what was written.

A new script is a tool when it is written into a folder the registry names or into the temporary folder, and anywhere else when it declares
`# input:` and `# output:` itself. Other source files are the work itself and are left alone. Blocks a new tool (Write to a new file, or a heredoc written to one in Bash) when:
  1. this session has not opened the tool registry (TOOLS.md) or run tool_registry.py, or
  2. it is in a registry folder and does not declare `input:` and `output:` in its first 40 lines, or
  3. it declares them but not `closest:`, the existing tool that comes nearest and why that one is not extended instead. The name has to be in the
     registry or be a file that exists; `none` is accepted with a reason. Whether the reason is a good one is for the person to read, not for this hook.
Blocks driving a browser, simulator or desktop by hand for more than 10 calls while the registry has not been opened.
Blocks a one-off program (python - <<EOF, python -c, node -e) of 8 lines or more when nearly the same one already ran in this session without
an error: the second time it is saved as a tool. A first run, a corrected rerun of a program that failed, and short lines are left alone.
When a turn ends, the registry is rebuilt from the folders it names, so a tool written in this turn is found by the next task.

The registry rule clears as soon as the registry is opened. A project that has no registry yet is never blocked: the first
new script gets a note with the command that builds one. When the transcript cannot be read, the hook lets the call through:
it never blocks on its own failure.

Settings (.claude/settings.json): see hooks/hooks.json. PreToolUse with "Write|Bash|mcp__.*(computer|browser_batch|control)", Stop without a matcher.
Where the registry is, its folders and the project's words for input, output and closest come from "registry" in workflow.json (see
tool_registry.py). Two more settings there make the hook stricter:
  "everywhere": true     any new script waits until the registry was opened, not only one that is a tool
  "new_tool_needs": [{"files": "<regex of its path>", "line": "<regex>", "say": "<what to do>"}]     a new script at such a path has to contain that line
Environment: TOOLS_REGISTRY (default TOOLS.md) names the registry file, before the setting.

    python3 tools_first.py --selftest
"""
import json
import os
import re
import sys
import tempfile

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(KIT, "hooks"), os.path.join(KIT, "tools")]
import planning_gate as gate  # noqa: E402  splits a shell command into the programs it starts
import tool_registry  # noqa: E402

SCRIPT_EXT = tool_registry.SCRIPT_EXT
HEAD_LINES = 40
HAND_STEPS = 10   # screen steps allowed by hand before the registry has to be opened
BY_HAND = re.compile(r"mcp__.*__(computer|control|browser_\w+)$")
FIELD = r"^\s*(?:#|//|--|\*|\"\"\"|''')?\s*(WORDS)\s*:\s*\S"
OWN_HEADER = r"^\s*(?:#|//|--|\*)\s*(WORDS)\s*:\s*\S"   # outside the tool folders only a comment counts: `input: x` is ordinary code there
CLOSEST = r"^\s*(?:#|//|--|\*)?\s*(?:WORDS)\s*:\s*`?([^\s`,;:]+)`?[\s,;:-]*(.*)$"
REASON_WORDS = 3
COMMON = {"with", "from", "that", "this", "each", "file", "files", "name", "names", "list", "table", "text", "json", "none"}

ONE_OFF_LINES = 8     # shorter programs are looks, not tools
SAME = 0.5            # share of four-word runs two programs have in common; measured on real sessions, repeats of one program lie above it


def registry_path(event):
    root = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    return os.path.join(root, registry_markers()[0])


def no_registry(event):
    """What to say in a project without a registry: once per session, and only when a script is about to be written."""
    note = os.path.join(tempfile.gettempdir(), f"tools_first_{event.get('session_id', 'none')}")
    if os.path.exists(note):
        return None
    open(note, "w").close()
    name = registry_markers()[0]
    text = (f"This project has no {name}, so nothing lists the scripts it already has. To start one, put '# input:' and '# output:' lines at the top of "
            f"each script and run: python3 \"{KIT}/tools/tool_registry.py\" tools --out {name} (name your own script folders). From then on a new script waits until {name} was opened.")
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": text}}


def registry_markers():
    """The registry's path, and what a call that opened it mentions: the file, or the script that writes it."""
    path = tool_registry.settings()["path"]
    return path, os.path.splitext(os.path.basename(path))[0] + ".", "tool_registry"


def pattern(shape, *fields):
    """FIELD, OWN_HEADER or CLOSEST with the English words for these fields and the project's own."""
    own = tool_registry.settings().get("fields") or {}
    return re.compile(shape.replace("WORDS", "|".join(re.escape(w) for f in fields for w in (f, own.get(f)) if w)), re.I | re.M)


def new_scripts(tool, data):
    """(path, text) pairs for scripts this call creates."""
    if tool == "Write":
        p = data.get("file_path", "")
        if p.endswith(SCRIPT_EXT) and not os.path.exists(p):
            return [(p, data.get("content", ""))]
    elif tool == "Bash":
        cmd = data.get("command", "")
        return [(p, cmd) for p in (gate.written(tool, data) if "<<" in cmd else ()) if p.endswith(SCRIPT_EXT) and not os.path.exists(p)]
    return []


def place(path, event):
    """"tools" in a folder the registry names, "scratch" in the temporary folder, "elsewhere" outside both."""
    real = os.path.realpath(os.path.join(event.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(), os.path.expanduser(path)))
    if gate.temporary(real):
        return "scratch"
    return "tools" if any(real.startswith(os.path.realpath(d) + os.sep) for d in tool_folders(event)) else "elsewhere"


def tool_folders(event):
    """The folders for tools, from the settings, the registry or the default, as full paths."""
    root = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    with open(registry_path(event), encoding="utf-8") as f:
        named = tool_registry.settings().get("folders") or tool_registry.folders_of(f.read()) or ["tools"]
    full = [os.path.join(root, os.path.expanduser(d)) for d in named]
    return [p for d in full for p in (tool_registry.expand([d]) or [d])]


def one_offs(name, data):
    """Programs written into the command itself, 8 lines or longer, each as its set of four-word runs."""
    if name != "Bash" or "\n" not in str(data.get("command", "")):
        return []
    out = []
    for text in gate.inline_programs(str(data["command"])):
        if len(text.strip().splitlines()) >= ONE_OFF_LINES:
            words = re.findall(r"\w+|[^\w\s]", text)
            out.append({tuple(words[i:i + 4]) for i in range(len(words) - 3)})
    return out


def ran_before(programs, transcript, this=None):
    """Did nearly the same program already run in this session without an error? `this` is the call that is about to run: the transcript may hold it already."""
    earlier, failed = [], {this}
    try:
        with open(transcript, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - gate.TAIL_BYTES))        # a very long session is read from its end, so that the call does not wait
            for line in (raw.decode("utf-8", "replace") for raw in f):
                if '"tool_use"' not in line and '"is_error":true' not in line.replace(" ", ""):
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                content = (row.get("message") or {}).get("content")
                for part in content if isinstance(content, list) and not row.get("isSidechain") else []:
                    if isinstance(part, dict) and part.get("type") == "tool_use":
                        earlier += [(part.get("id"), p) for p in one_offs(part.get("name", ""), part.get("input") or {})]
                    elif isinstance(part, dict) and part.get("is_error"):
                        failed.add(part.get("tool_use_id"))
    except (OSError, TypeError):
        return False
    return any(len(a & b) >= SAME * len(a | b) for a in programs for i, b in earlier if i not in failed and a | b)


def top(text):
    return "\n".join(text.splitlines()[:HEAD_LINES + 5])


def has_header(text, shape=FIELD):
    names = tool_registry.field_names()
    return {"input", "output"} <= {names[m.group(1).lower()] for m in pattern(shape, "input", "output").finditer(top(text))}


def listed(registry):
    """{tool name: its line} from the text of a registry."""
    rows = (line for line in registry.splitlines() if line.startswith("| ") and not line.startswith(("| Tool |", "|---")))
    return {row.split("|")[1].strip(): row for row in rows}


def nearest(path, text, tools):
    """Up to three tools that share the most words with the new one's name, input and output."""
    def words(t):
        return {w for w in re.findall(r"[^\W\d_]{4,}", t.lower())} - COMMON
    field = pattern(FIELD, "input", "output")
    mine = words(os.path.basename(path) + " " + " ".join(line for line in top(text).splitlines() if field.match(line)))
    scored = sorted(((len(mine & words(row)), name) for name, row in tools.items()), key=lambda x: (-x[0], x[1]))
    return [name for n, name in scored[:3] if n]


def no_closest(path, text, event):
    """Why this new tool does not say what it was compared with, or None."""
    with open(registry_path(event), encoding="utf-8") as f:
        tools = listed(f.read())
    m = pattern(CLOSEST, "closest").search(top(text))
    near = nearest(path, text, tools)
    hint = f" Closest by its words: {', '.join(near)}." if near else ""
    fields = tool_registry.settings().get("fields") or {}
    word = fields.get("closest") or "closest"
    ask = f"add '# {word}: <existing tool>, <why it is not extended instead>', or extend that tool and write no new one"
    if not m:
        return f"{os.path.basename(path)}: {ask}.{hint}"
    name, reason = m.group(1), m.group(2)
    root = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    known = name in tools or os.path.splitext(os.path.basename(name))[0] in tools or os.path.isfile(os.path.join(root, os.path.expanduser(name)))
    if name.lower() not in ("none", fields.get("none")) and not known:
        return f"{os.path.basename(path)}: '{name}' is neither in {registry_markers()[0]} nor a file; {ask}.{hint}"
    if len(reason.split()) < REASON_WORDS:
        return f"{os.path.basename(path)}: say after '{word}: {name}' why it is not extended instead.{hint}"
    return None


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
    if event.get("hook_event_name") == "Stop":
        if os.path.exists(registry_path(event)):
            tool_registry.rebuild(registry_path(event))
        return None
    scripts = new_scripts(event.get("tool_name", ""), event.get("tool_input") or {})
    by_hand = bool(BY_HAND.match(event.get("tool_name", "")))
    programs = [] if scripts else one_offs(event.get("tool_name", ""), event.get("tool_input") or {})
    if not scripts and not by_hand and not programs:
        return None
    if not os.path.exists(registry_path(event)):
        return no_registry(event) if scripts else None
    conf = tool_registry.settings()
    scripts = [(path, text, where) for path, text in scripts for where in [place(path, event)] if where != "elsewhere" or conf.get("everywhere") or has_header(text, OWN_HEADER)]
    if programs:
        if not ran_before(programs, event.get("transcript_path") or "", event.get("tool_use_id") or 0):
            return None
        where = os.path.relpath(tool_folders(event)[0], os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()))
        return deny(f"Nearly the same program already ran in this session. The second time it becomes a tool: save it in {where}/ with '# input:' and '# output:' lines at the top, "
                    "take what differs between the two runs as arguments, and run it from there.")
    reasons = []
    opened, steps = session_so_far(event.get("transcript_path") or "")
    if by_hand and opened is False and steps >= HAND_STEPS:
        reasons.append(f"{steps} screen steps done by hand and {registry_markers()[0]} not opened. Look for a tool that does this, or write one, then use it.")
    if scripts and opened is False:
        reasons.append(f"Open {registry_markers()[0]} (or run tool_registry.py --find <output>) before writing a new script. "
                       "Reuse or extend a tool that already produces the output you need.")
    for path, text, where in scripts:
        reasons += [f"{os.path.basename(path)}: {need['say']}" for need in conf.get("new_tool_needs") or [] if re.search(need["files"], within(path, event)) and not re.search(need["line"], text)]
        if where == "tools" and not has_header(text):
            own = conf.get("fields") or {}
            reasons.append(f"{os.path.basename(path)}: declare '# {own.get('input', 'input')}:' and '# {own.get('output', 'output')}:' in the first {HEAD_LINES} lines "
                           "so the registry can find this tool by its output.")
        elif has_header(text, FIELD if where == "tools" else OWN_HEADER):
            reasons += filter(None, [no_closest(path, text, event)])
            if tool_registry.pick_on() and not re.search(r"(?im)^\s*(?:#|//|--|\*)\s*when\s*:\s*\S.{10,}", top(text)):
                reasons.append(f"{os.path.basename(path)}: add '# when: <the situation that calls for it, in one sentence>', or the reader will not find this tool when it is needed.")
    return deny(" ".join(reasons)) if reasons else None


def within(path, event):
    """The path from the project root."""
    root = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd())
    return os.path.relpath(os.path.realpath(os.path.join(event.get("cwd") or root, os.path.expanduser(path))), root).replace(os.sep, "/")


def deny(why):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}}


def selftest():
    for name in ("CLAUDE_PROJECT_DIR", "WORKFLOW_CONFIG", "TOOLS_REGISTRY"):     # run from inside a session, the settings of a real project would take part
        os.environ.pop(name, None)
    with tempfile.TemporaryDirectory() as d:
        os.environ["CLAUDE_PROJECT_DIR"] = d
        open(os.path.join(d, "TOOLS.md"), "w").close()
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
        good = "#!/usr/bin/env python3\n# input: a csv\n# output: a table\n# closest: none, nothing here reads a csv\n"
        headed = "# input: a page and its relations\n# output: arrows that disagree with the relations\n"
        listing = tool_registry.render([{"name": "page_check", "kind": "script", "input": "a page and its relations", "output": "failed checks", "path": "tools/page_check.py"}], ["tools"])[0]
        new, source = os.path.join(d, "tools", "new.py"), os.path.join(d, "src", "parser.py")
        cases = [
            ("registry opened + header", {"tool_name": "Write", "transcript_path": seen,
                                          "tool_input": {"file_path": new, "content": good}}, False),
            ("registry not opened (user mention does not count)", {"tool_name": "Write", "transcript_path": unseen,
                                                                   "tool_input": {"file_path": new, "content": good}}, True),
            ("missing header", {"tool_name": "Write", "transcript_path": seen,
                                "tool_input": {"file_path": new, "content": "print(1)\n"}}, True),
            ("heredoc without header", {"tool_name": "Bash", "transcript_path": seen,
                                        "tool_input": {"command": f"cat > {new} <<'EOF'\nprint(1)\nEOF"}}, True),
            ("a source file of the project is not a tool", {"tool_name": "Write", "transcript_path": unseen,
                                                            "tool_input": {"file_path": source, "content": "def parse(x): pass\n"}}, False),
            ("a tool in another language", {"tool_name": "Write", "transcript_path": seen,
                                            "tool_input": {"file_path": os.path.join(d, "tools", "sum.rb"), "content": "puts 1\n"}}, True),
            ("a header in that language", {"tool_name": "Write", "transcript_path": seen,
                                           "tool_input": {"file_path": os.path.join(d, "tools", "sum.sql"), "content": "-- input: orders\n-- output: totals\n-- closest: none, no query here adds up orders\nselect 1;\n"}}, False),
            ("code that has input and output fields is not a tool", {"tool_name": "Write", "transcript_path": unseen, "tool_input": {"file_path": os.path.join(d, "src", "form.ts"), "content": "export const form = {\n  input: a,\n  output: b,\n};\n"}}, False),
            ("a tool written outside the tool folders", {"tool_name": "Write", "transcript_path": unseen, "tool_input": {"file_path": os.path.join(d, "notes", "x.py"), "content": good}}, True),
            ("a heredoc before the file name", {"tool_name": "Bash", "transcript_path": seen,
                                                "tool_input": {"command": f"cat <<'EOF' > {new}\nprint(1)\nEOF"}}, True),
            ("not a script", {"tool_name": "Write", "transcript_path": unseen,
                              "tool_input": {"file_path": os.path.join(d, "notes.md"), "content": "x"}}, False),
            ("a few screen steps by hand", {"tool_name": "mcp__browser__computer", "transcript_path": os.path.join(d, "few")}, False),
            ("many screen steps by hand", {"tool_name": "mcp__browser__computer", "transcript_path": os.path.join(d, "many")}, True),
            ("many screen steps after the registry", {"tool_name": "mcp__browser__computer", "transcript_path": os.path.join(d, "many_seen")}, False),
            ("unreadable transcript fails open", {"tool_name": "Write", "transcript_path": os.path.join(d, "nope"),
                                                  "tool_input": {"file_path": new, "content": good}}, False),
        ]
        body = "\n".join(f"total_{i} = sum(row['{c}'] for row in rows)" for i, c in enumerate("abcdefgh"))
        run = f"python3 - <<'E'\nrows = load('march.csv')\n{body}\nE"

        def after(name, command, error=False):
            path = os.path.join(d, name)
            with open(path, "w") as f:
                f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": command}}]}}) + "\n")
                f.write(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": error, "content": "x"}]}}) + "\n")
            return path
        again = run.replace("march", "april")
        cases += [
            ("a one-off program", {"tool_name": "Bash", "transcript_path": unseen, "tool_input": {"command": run}}, False),
            ("a one-off program the transcript holds before it ran", {"tool_name": "Bash", "tool_use_id": "t1", "transcript_path": after("own", run), "tool_input": {"command": run}}, False),
            ("nearly the same program a second time", {"tool_name": "Bash", "transcript_path": after("ok", run), "tool_input": {"command": again}}, True),
            ("a corrected rerun of a program that failed", {"tool_name": "Bash", "transcript_path": after("bad", run, True), "tool_input": {"command": again}}, False),
            ("a different program", {"tool_name": "Bash", "transcript_path": after("other", "python3 - <<'E'\n" + "\n".join(f"print(open('n{i}').read())" for i in range(9)) + "\nE"), "tool_input": {"command": run}}, False),
            ("the saved tool run twice", {"tool_name": "Bash", "transcript_path": after("tool", "python3 tools/totals.py march.csv"), "tool_input": {"command": "python3 tools/totals.py april.csv"}}, False),
        ]
        failed = []
        for name, event, should_deny in cases:
            if (decide(event) is not None) != should_deny:
                failed.append(name)
        with open(os.path.join(d, "TOOLS.md"), "w") as f:
            f.write(listing)
        for name, line, should_deny in (("nothing said about existing tools", "", True), ("a tool that is not there", "# closest: made_up, it reads something else\n", True), ("no reason", "# closest: page_check\n", True),
                                        ("the closest tool and a reason", "# closest: page_check, it reads HTML pages and this reads drawings\n", False)):
            for folder in ("tools", "notes"):
                said = decide({"tool_name": "Write", "transcript_path": seen, "tool_input": {"file_path": os.path.join(d, folder, "arrows.py"), "content": headed + line}})
                if (said is not None) != should_deny or (said and "page_check" not in json.dumps(said)):
                    failed.append(f"{name} ({folder})")
        os.mkdir(os.path.join(d, "tools"))
        with open(os.path.join(d, "TOOLS.md"), "w") as f:
            f.write("Folders: `tools`\n")
        with open(os.path.join(d, "tools", "totals.py"), "w") as f:
            f.write(good)
        if decide({"hook_event_name": "Stop"}) is not None or "totals | script" not in open(os.path.join(d, "TOOLS.md")).read():
            failed.append("the end of a turn adds a new tool to the registry and blocks nothing")
        os.remove(os.path.join(d, "TOOLS.md"))
        first = {"tool_name": "Write", "session_id": f"selftest-{os.getpid()}", "transcript_path": unseen, "tool_input": {"file_path": new, "content": "print(1)\n"}}
        said, again = decide(first), decide(first)
        os.remove(os.path.join(tempfile.gettempdir(), f"tools_first_{first['session_id']}"))
        if not said or "permissionDecision" in said["hookSpecificOutput"] or "tool_registry.py" not in said["hookSpecificOutput"]["additionalContext"]:
            failed.append("a project without a registry gets the command and is not blocked")
        if again is not None:
            failed.append("the note is shown once per session")
        if decide({"tool_name": "mcp__browser__computer", "transcript_path": os.path.join(d, "many")}) is not None:
            failed.append("screen steps in a project without a registry are not blocked")

        # a project with its own place, words and stricter rules
        os.makedirs(os.path.join(d, "docs"))
        open(os.path.join(d, "docs", "lista.md"), "w").close()
        with open(os.path.join(d, "workflow.json"), "w") as f:
            json.dump({"registry": {"path": "docs/lista.md", "folders": ["kit", "*/kit"], "everywhere": True, "fields": {"input": "entrada", "output": "saida", "closest": "parecida", "none": "nenhuma"},
                                    "new_tool_needs": [{"files": r"^shop/kit/", "line": "only here:", "say": "say why with '# only here:'"}]}}, f)
        for name, text in (("ran", "python3 docs/lista.py --find x"), ("read", "cat docs/lista.md")):
            with open(os.path.join(d, name), "w") as f:
                f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": text}}]}}) + "\n")
        own = "# entrada: a\n# saida: b\n# parecida: nenhuma, nothing else reads a\n"
        for name, path, text, told, should_deny in (("own words", "kit/a.py", own, "ran", False), ("own registry not opened", "kit/a.py", own, "unseen.jsonl", True), ("no header in an own folder", "shop/kit/a.py", "only here: x", "read", True),
                                                    ("a source file, everywhere", "src/a.py", "x = 1\n", "unseen.jsonl", True), ("a source file after the registry", "src/a.py", "x = 1\n", "read", False),
                                                    ("a needed line is missing", "shop/kit/a.py", own, "ran", True), ("a needed line is there", "shop/kit/a.py", own + "# only here: its prices\n", "ran", False)):
            os.makedirs(os.path.join(d, "shop", "kit"), exist_ok=True)
            if (decide({"tool_name": "Write", "transcript_path": os.path.join(d, told), "tool_input": {"file_path": os.path.join(d, path), "content": text}}) is not None) != should_deny:
                failed.append(f"the project's own settings: {name}")
    for name in failed:
        print("FAIL:", name)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main():
    if "--selftest" in sys.argv:
        return selftest()
    try:
        result = decide(json.load(sys.stdin))
    except Exception as e:  # never block the work on the hook's own failure
        print(f"tools_first skipped: {e!r}", file=sys.stderr)
        return 0
    if result:
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
