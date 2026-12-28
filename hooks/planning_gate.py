#!/usr/bin/env python3
# input: Claude Code UserPromptSubmit, PreToolUse or Stop hook JSON on stdin, the session transcript, workflow.json
# output: planning gate decision; a reminder to say which stage a new problem is in, or a refusal of unplanned edits, edits without the skill they need, unchecked commits and commands nobody approved; for the next message, skill steps left out without a word, results of a step that did not reach the person and unverified builds
"""Hook: define first, plan before building, verify against what was agreed, check before committing, ask before spending.

Telling an assistant to use its tools is not enough; in long sessions it goes back to doing things by hand. Each rule
below is off until its setting exists in workflow.json at the project root, under "planning_gate". A rule refuses an act before it happens.
What is found when a turn ends never holds the reply back: the assistant is told with the next message (later.py).

  "new_problem"     regex. The first message of a session, and a later one of at least "long_message" characters (default 160; about half
                    that in Korean, Japanese or Chinese) that matches, gets a reminder unless the skill of a stage ran just before (nothing is blocked).
                    \\b does not end a word in languages that attach endings to it; leave it out there.
  "documents"       regex for documents that are a result on their own: a spec, a proposal, a report. Starting one, or writing it anew, needs
                    a plan that build_plan.py passed. A small edit of one that exists does not.
  "product_files"   regex for the files that make up a result together: source code, infrastructure settings. With it:
                      editing more than "file_limit" (default 2) of them for one request needs a plan that build_plan.py passed
                      ("0 problems" in its output; a run that lists problems does not count). Once a plan passed, a file it does not name is refused,
                      and so is every edit until the person was shown how the plan solves the problem and what the assistant chose on its own;
                      committing after such edits needs every script in "before_commit" to have run since the last edit. An entry may be
                      {"files": "<regex>", "run": "<script>"} for a script that only looks at some of them.
  "skill_first"     [{"files": "<regex>", "skills": ["<skill>"]}]. A matching file is edited only after those skills were invoked in this session.
  "skill_steps"     [{"files": "<regex>", "skill": "<skill>", "before": [<step>], "after": [<step>]}]. Invoking a skill does not mean its steps were
                    done. A step is {"step": "<name>", "run": "<script and the words after it>", "passed": "<regex its output shows when it is done>"};
                    "run" may be a list when any one of several counts. A matching file is edited only after every "before" step passed in this session. When a turn that edited one
                    ends and an "after" step has not passed since the last edit, the assistant is told with the next message. A step may be left out when the
                    reply tells the person so: "Left out: <name> - <reason>" ("left_out" sets that word in your language).
  "verify_on_stop"  true: when a turn wrote a document or edited more than "file_limit" product files and "build_plan.py plan.json --verify" has not
                    run after the last edit, the assistant is told with the next message.
  "reply_parts"     true: the tools of this kit end with the part of the reply that belongs to their step ("[for the person: plan]"). When a part
                    printed in a turn is not in what the assistant wrote to the person, it is told with the next message. Columns and labels may be
                    renamed and the words may change; the content of the cells may not be dropped. "Left out: <step> - <reason>" leaves one out. With it, a plan for another problem
                    than the one that was defined is refused: Define comes first again, or the reply says why it still holds.
  "tools_named"     {"word": "Tools", "files": "<regex>"}, both optional. Opening the list of tools once in a long session is not using
                    it, and a name out of memory is not a search. So every message of the person comes with a reminder, and the first file made for it
                    waits until the registry was searched for this message and the assistant said which tools it will use, in a line the person sees:
                    "Tools: `name`, `name`", every name standing in the registry. There is no way around a missing tool: the closest one is extended, or a
                    new one is written into a tool folder and the registry rebuilt, and then it is named and used. A named tool that did not run, and a turn
                    of work without a search, are told with the next message. "files" defaults to documents,
                    product files and the files of skill_steps. "word" is that word in your language. Without a registry the rule is off.
  "fix_tool_first"  {"fine": "Not the tool", "propose": "Tool to change", "files": "<regex>", "selftest": "<regex>", "passed": "<regex>"}, all optional. When the
                    person corrects something that was made in this session, the tool that let it through is changed before the result: the missed case goes
                    into its selftest, and the edit of the result waits until a script in a folder of the registry was changed and its selftest passed after
                    that. Two lines to the person do instead: "Not the tool: <reason>", and "Tool to change: `<name>` - <what>" when only a rule, a
                    skill or a hook would catch it, because those change after the person agrees. Files of the result that a one-off script wrote while no
                    tool was changed are told with the next message: that step belongs in the tool. What sounds like a correction is the same as in
                    decision_notice.py ("decisions": {"correction": "<regex>"} adds your language). "files" defaults as in tools_named.
  "content"         [{"tool": "<regex>", "field": "<name>", "when": "<regex>", "one_of": ["<regex>"], "say": "<what to do instead>"}]. A call of that tool whose
                    field matches "when" has to match one of the others: a drawing made by the project's own script, not by hand.
  "ask_first"       list of commands that cost money, reach other people or cannot be undone ("terraform destroy", "npm publish", "claude -p").
                    They run only with APPROVED_BY="<the person's words in this session>" or APPROVED_BY="skill:<a skill invoked in this
                    session>" in front. The older name "paid_commands" is read too.

A shell command counts as an edit of the files it writes or removes (redirects, cp, mv, rm, tee, sed -i, formatters told to write, Python
that opens a file for writing), not of every file it mentions, and as a run of the programs it starts, not of every name in its text. When a write's target cannot be read from
the command, every matching file it mentions counts. Files in the system's temporary folder never count, but a script that lies there is read when it is started:
what it writes counts like an edit by hand.

The gate never blocks on its own failure: an unreadable transcript or an error lets the call through. A workflow.json that is not
valid JSON turns the gate off, so the next message says so.

Settings (.claude/settings.json): UserPromptSubmit and Stop without a matcher, PreToolUse with "Edit|Write|MultiEdit|NotebookEdit|Bash".

    python3 planning_gate.py --check       # what each rule covers in this project, so that a rule that matches nothing is noticed
    python3 planning_gate.py --selftest
"""
import ast
import functools
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata

sys.path[:0] = [os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"), os.path.dirname(os.path.abspath(__file__))]
from reply import PART, found, lacks, part, words  # noqa: E402
import tool_registry  # noqa: E402
import later  # noqa: E402

LONG_MESSAGE = 160     # shorter messages are answers or small requests, not new problems
FILE_LIMIT = 2         # product files one request may touch without a plan
PLAN_PASSED = re.compile(r"\b0 problems")
OWN_CHOICE = re.compile(r"^\|[^|\n]*\| *([^|\n]*?) *\| *assistant:", re.M)     # a row of the table build_plan.py prints
SOLUTION, PLAN_FILES = re.compile(r"^Solution: *(\S.*?) *$", re.M), re.compile(r"^Files: *(\S.*?) *$", re.M)     # and two of its lines
PRINTS_PART = "build_plan.py", "next_question.py", "direction_compare.py"
BETWEEN = "staysIfReplyIsCut"          # what the assistant tells the person between two tool calls is recorded as thinking with this mark; its real thinking has none
STAGE_SKILLS = {"discover", "define", "develop", "deliver"}
PROBLEM = re.compile(r"^Problem: *(\S.*?) *$", re.M)     # the first such line of what a tool printed, before the part for the person
RECENT_MESSAGES = 2    # a plan shown before "go ahead" still counts
TAIL_BYTES = 48 * 1024 * 1024
SCRIPT_BYTES = 400_000
SELFTEST, SELFTEST_PASSED, FINE, PROPOSE = r"--self-?test", r"\b(pass(ed)?|ok)\b", "Not the tool", "Tool to change"
REASON_CHARS = 8       # a line that gives a reason has at least this many characters after the colon (assistant judgment)
WORK_CALLS = 3         # a turn with more tool calls than this is work, not a look (assistant judgment)
SKILL_CALL = re.compile(rb'"name": ?"Skill"')      # looked for in the whole transcript: a skill invoked early in a long session was still invoked
LEFT_OUT = "Left out"
NOT_PERSON = ("This session is being continued", "Stop hook feedback", "[Request interrupted", "<task-notification", "Caveat:",
              "Background (from the session", "Something went wrong while you were working", "The app was quit while you were working")
APPROVED = re.compile(r"APPROVED_BY=(?:\"([^\"]+)\"|'([^']+)')")
MACHINE_BLOCK = re.compile(r"<([a-z]+(?:-[a-z]+)+)\b[^>]*>.*?</\1>", re.S)   # <system-reminder>, <bash-input>, <task-notification>: tags the harness writes
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD_PLAN = f'python3 "{KIT}/tools/build_plan.py"'

HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)(\w+)\1([^\n]*)\n(.*?)(?:\n[ \t]*\2(?=[ \t]*(?:\n|\)|$))|\Z)", re.S)
MARK = re.compile(r"HEREDOC(\d+)$")
KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "}", "time"}
WRAPPERS = {"env", "nohup", "sudo", "command", "exec", "timeout", "xargs", "nice", "caffeinate", "npx"}
WRAPPER_ARG = re.compile(r"-.*|[\d.]+[smhd]?|\{\}|\w+=.*")
SHELLS, PYTHON, OTHER_CODE = {"sh", "bash", "zsh"}, re.compile(r"python[\d.]*$"), {"node", "bun", "deno", "ruby", "perl", "osascript"}
TOOL_FILES = {".py", ".sh", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".swift", ".go"}
OTHER_WRITE = re.compile(r"writeFile|appendFile|createWriteStream|File\.write|open\([^)]*['\"][wa>]")
WRITES_WITH = {"yq": "-i", "clang-format": "-i", "gofmt": "-w", "goimports": "-w", "shfmt": "-w"}      # short flags that mean "write the file"
LONG_WRITES = {"--write", "--in-place", "--inplace", "--fix"}
UNKNOWN = "\0"           # stands for a part of a path that the command's text does not give


def settings():
    path = os.environ.get("WORKFLOW_CONFIG") or os.path.join(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(), "workflow.json")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f).get("planning_gate") or {}


def broken_settings(event):
    """A note for the next message when workflow.json cannot be read; without it the gate would be off and nobody would know."""
    try:
        settings()
    except ValueError as e:
        if event.get("hook_event_name") == "UserPromptSubmit":
            return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext":
                    f"[planning gate] The gate is off: workflow.json is not valid JSON ({e}). Tell the person and offer to fix it."}}
    return None


def squash(s):
    return re.sub(r"\s+", "", s or "").lower()


def person_text(row):
    """What the person typed; empty for tool results, summaries and system notices."""
    if row.get("type") != "user" or row.get("isMeta") or row.get("isSidechain") or row.get("isCompactSummary"):
        return ""
    if (row.get("origin") or {}).get("kind") not in (None, "human"):
        return ""
    content = (row.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return ""
        content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    text = MACHINE_BLOCK.sub("", content or "").strip()
    return "" if text.startswith(NOT_PERSON) else text


def step_scripts(conf):
    """File names of the scripts that count as a step of a skill."""
    runs = [r for rule in (conf or {}).get("skill_steps") or [] for s in (rule.get("before") or []) + (rule.get("after") or []) for r in (s["run"] if isinstance(s["run"], list) else [s["run"]])]
    return {os.path.basename(r.split()[0]) for r in runs if r.split()}


def events(transcript, conf=None):
    """("said", text), ("wrote", text), ("tool", name, input, id) and ("result", id, text) in order, read from the end of the transcript.
    From the part before that, only skills invoked and the steps of `conf` that were run, with their results."""
    out, seen = [], set()
    with open(transcript, "rb") as f:
        start, early = max(0, f.seek(0, os.SEEK_END) - TAIL_BYTES), []
        f.seek(0)
        call = re.compile(b"|".join([SKILL_CALL.pattern] + [re.escape(s.encode()) for s in sorted(step_scripts(conf))]))
        answer, ids, at = re.compile(rb'"tool_use_id": ?"([^"]+)"'), set(), 0
        while at < start:
            line = f.readline()
            at += len(line)
            if b'"tool_use"' in line and call.search(line):
                early.append(line)
                ids.update(re.findall(rb'"id": ?"([^"]+)"', line))
            elif ids and b'"tool_use_id"' in line and ids & set(answer.findall(line)):
                early.append(line)
        lines = early + f.read().split(b"\n")
    for line in lines:
        if not any(k in line for k in (b'"tool_use"', b'"user"', b'"text"', BETWEEN.encode())):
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
                elif isinstance(b, dict) and b.get("type") == "text":
                    out.append(("wrote", b.get("text", "")))
                elif isinstance(b, dict) and row.get(BETWEEN) and b.get("thinking"):
                    out.append(("wrote", b["thinking"]))
        elif row.get("type") == "user" and not row.get("isSidechain"):
            content = (row.get("message") or {}).get("content")
            for b in content if isinstance(content, list) else []:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    c = b.get("content")
                    text = c if isinstance(c, str) else "\n".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
                    out.append(("result", b.get("tool_use_id"), text))
    return out


def closing(text, i):
    """Index of the parenthesis that closes the one before `i`."""
    depth = 1
    while i < len(text):
        if text[i] in "'\"":
            j = text.find(text[i], i + 1)
            i = len(text) if j < 0 else j
        elif text[i] in "()":
            depth += 1 if text[i] == "(" else -1
            if not depth:
                return i
        i += 1
    return len(text)


def split_shell(text):
    """The simple commands of a shell text, in order: [(words, files redirected into, commands substituted inside)]."""
    out, words, writes, inner, word, expect, i = [], [], [], [], None, "", 0

    def end_word():
        nonlocal word, expect
        if word is not None:
            {"": words, "write": writes}.get(expect, []).append(word)
            word, expect = None, ""

    def end_command():
        nonlocal words, writes, inner
        end_word()
        if words or writes or inner:
            out.append((words, writes, inner))
        words, writes, inner = [], [], []
    while i < len(text):
        c, two = text[i], text[i:i + 2]
        if c == "\\":
            word = word if two == "\\\n" else (word or "") + text[i + 1:i + 2]
            i += 2
        elif c == "'":
            j = text.find("'", i + 1)
            j = len(text) if j < 0 else j
            word, i = (word or "") + text[i + 1:j], j + 1
        elif c == '"':
            word, i = word or "", i + 1
            while i < len(text) and text[i] != '"':
                if text[i] == "\\":
                    word, i = word + text[i + 1:i + 2], i + 2
                elif text[i:i + 2] == "$(":
                    j = closing(text, i + 2)
                    inner.append(text[i + 2:j])
                    word, i = word + UNKNOWN, j + 1
                else:
                    word, i = word + text[i], i + 1
            i += 1
        elif two in ("$(", "<(", ">("):
            j = closing(text, i + 2)
            inner.append(text[i + 2:j])
            word, i = (word or "") + UNKNOWN, j + 1
        elif c == "`":
            j = text.find("`", i + 1)
            j = len(text) if j < 0 else j
            inner.append(text[i + 1:j])
            word, i = (word or "") + UNKNOWN, j + 1
        elif c == "#" and word is None:
            i = text.find("\n", i)
            i = len(text) if i < 0 else i
        elif c == ">" or two == "&>":
            word = None if word and word.isdigit() else word
            end_word()
            while i < len(text) and text[i] in "&>|":
                if text[i] == "&" and text[i - 1] == ">":       # >&2 names a stream, not a file
                    expect = "skip"
                i += 1
            expect = "" if expect == "skip" and re.match(r"[\d-]", text[i:i + 1]) and not re.match(r"[\d-]+\w*\.", text[i:]) else "write"
            if not expect:
                i += 1
        elif c == "<":
            end_word()
            expect, i = "skip", i + len(re.match(r"<+", text[i:]).group(0))
        elif c in "\n;&|()":
            end_command()
            i += 1
        elif c.isspace():
            end_word()
            i += 1
        else:
            word, i = (word or "") + c, i + 1
    end_command()
    return out


def python_effects(source):
    """(files a Python text writes, commands it starts). An unknown part of a path is UNKNOWN."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return {UNKNOWN}, []
    known, writes, starts = {}, set(), []

    def value(n):
        if isinstance(n, ast.Constant):
            return {str(n.value)}
        if isinstance(n, ast.Name):
            return known.get(n.id) or {UNKNOWN}
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Div)):
            return join([value(n.left), value(n.right)], "/" if isinstance(n.op, ast.Div) else "")
        if isinstance(n, ast.JoinedStr):
            return join([value(v.value) if isinstance(v, ast.FormattedValue) else value(v) for v in n.values], "")
        if isinstance(n, ast.Call):
            name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
            if name in ("mkdtemp", "gettempdir", "TemporaryDirectory"):
                return {os.path.join(tempfile.gettempdir(), "new")}
            if name == "join" and n.args and not isinstance(n.args[0], (ast.List, ast.GeneratorExp, ast.ListComp)):
                return join([value(a) for a in n.args], "/")
            if name in ("Path", "expanduser", "abspath", "realpath", "str") and n.args:
                return join([value(a) for a in n.args], "/")
            if name in ("expanduser", "resolve", "absolute") and isinstance(n.func, ast.Attribute):
                return value(n.func.value)
            if name == "with_name" and n.args:
                return {os.path.join(os.path.dirname(a), b) for a in value(n.func.value) for b in value(n.args[0])}
        return {UNKNOWN}

    def join(parts, sep):
        out = {""}
        for part in parts:
            out = {(b if sep and b.startswith(("/", "~")) else a + (sep if a else "") + b) for a in out for b in part}
            if len(out) > 200:
                return {UNKNOWN}
        return out

    def bind(target, node):
        if isinstance(target, ast.Name):
            known.setdefault(target.id, set()).update(value(node))
        elif isinstance(target, (ast.Tuple, ast.List)) and isinstance(node, (ast.Tuple, ast.List)) and len(target.elts) == len(node.elts):
            for t, v in zip(target.elts, node.elts):
                bind(t, v)
    functions = {n.name: [a.arg for a in n.args.args] for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    for _ in range(2):            # twice, so that a name built from another name is filled in
        before, known = known, {}
        known.update({k: set(v) for k, v in before.items() if UNKNOWN not in v})
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    bind(t, n.value)
            elif isinstance(n, ast.withitem) and n.optional_vars is not None and isinstance(n.context_expr, ast.Call):
                if value(n.context_expr) != {UNKNOWN}:
                    bind(n.optional_vars, n.context_expr)
            elif isinstance(n, (ast.For, ast.comprehension)):
                items = n.iter.elts if isinstance(n.iter, (ast.List, ast.Tuple)) else []
                for item in items:
                    bind(n.target, item)
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in functions:
                for name, a in zip(functions[n.func.id], n.args):
                    known.setdefault(name, set()).update(value(a))
    for n in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
        owner = n.func.value if isinstance(n.func, ast.Attribute) else None
        name = n.func.attr if owner is not None else getattr(n.func, "id", "")
        module = getattr(owner, "id", "")
        if name == "open" and (owner is None or module in ("io", "codecs")) and n.args or name == "open" and owner is not None:
            args = n.args if owner is None or module in ("io", "codecs") else [owner, *n.args]
            mode = args[1] if len(args) > 1 else next((k.value for k in n.keywords if k.arg == "mode"), None)
            if isinstance(mode, ast.Constant) and re.search("[wax+]", str(mode.value)):
                writes |= value(args[0])
        elif name in ("write_text", "write_bytes") and owner is not None:
            writes |= value(owner)
        elif module in ("shutil", "os") and name in ("copy", "copy2", "copyfile", "move", "rename", "replace") and len(n.args) > 1:
            writes |= value(n.args[1])
        elif name in ("run", "Popen", "call", "check_call", "check_output", "system", "popen") and n.args:
            if isinstance(n.args[0], (ast.List, ast.Tuple)):
                starts.append([next(iter(value(a))) for a in n.args[0].elts if not isinstance(a, ast.Starred)])
            else:
                starts += [w for v in value(n.args[0]) for w in effects(v)[1]]
    return writes, starts


@functools.lru_cache(maxsize=None)
def effects(command):
    """(files a shell command writes, programs it starts as word lists). An unknown target is a path that ends in UNKNOWN."""
    bodies, env, writes, starts, made = [], {}, set(), [], {}      # made: scripts this command writes, which it may also run

    def cut(m):
        bodies.append(m.group(4))
        return f" HEREDOC{len(bodies) - 1} {m.group(3)}\n"

    def fill(word):
        for _ in range(3):
            word = re.sub(r"\$\{?(\w+)\}?", lambda m: env.get(m.group(1), m.group(0)), word)
        return re.sub(r"\$(\{[^}]*\}|\w+)", UNKNOWN, word)

    def walk(text, folder):
        def add(*paths):
            for p in paths:
                p = os.path.expanduser(p)
                writes.add(p if os.path.isabs(p) or p.startswith(UNKNOWN) else os.path.join(folder, p))
        for words, redirected, inner in split_shell(text):
            for part in inner:
                walk(part, folder)
            add(*map(fill, redirected))
            while words:
                m = re.match(r"(\w+)=(.*)", words[0], re.S)
                if m:
                    env[m.group(1)] = fill(m.group(2))
                    words = words[1:]
                elif words[0] in KEYWORDS:
                    words = words[1:]
                elif os.path.basename(words[0]) in WRAPPERS:
                    words = words[1:]
                    while words and WRAPPER_ARG.fullmatch(words[0]):
                        words = words[1:]
                elif words[0] in ("uv", "poetry", "pipenv") and words[1:2] == ["run"]:
                    words = words[2:]
                elif words[0] == "export":
                    env.update({k: fill(v) for k, sep, v in (w.partition("=") for w in words[1:]) if sep})
                    words = []
                else:
                    break
            if not words:
                continue
            words = [fill(w) for w in words]
            data = [bodies[int(m.group(1))] for m in map(MARK.match, words) if m]
            words = [w for w in words if not MARK.match(w)]
            if data and words[:1] == ["cat"]:
                made.update({os.path.join(folder, os.path.expanduser(fill(p))): data[-1] for p in redirected})
            if not words:
                continue
            name, plain = os.path.basename(words[0]), [w for w in words[1:] if not w.startswith("-")]
            starts.append(words)
            inline = [words[i + 1] for i, w in enumerate(words[:-1]) if re.fullmatch(r"-\w*[ce]", w)][:1]
            if (PYTHON.match(name) or name in SHELLS) and plain and not inline:
                inline = [made[p] for p in [os.path.join(folder, os.path.expanduser(plain[0]))] if p in made]
                inline = inline or [t for w in plain for t in scratch_script(os.path.join(folder, os.path.expanduser(w)))]      # a runner may be given the script
            if name == "cd":
                folder = os.path.join(folder, os.path.expanduser(plain[0])) if plain else os.path.expanduser("~")
            elif name in ("cp", "mv", "install", "rsync") and len(plain) > 1:
                into = plain[-1].endswith("/") or len(plain) > 2 or os.path.isdir(os.path.join(folder, os.path.expanduser(plain[-1])))
                add(*(os.path.join(plain[-1], os.path.basename(p)) for p in plain[:-1]) if into else [plain[-1]])
            elif name in ("tee", "rm", "unlink", "truncate"):
                add(*plain)
            elif name == "git" and plain[:1] in (["rm"], ["restore"]):
                add(*plain[1:])
            elif WRITES_WITH.get(name) in words[1:] or LONG_WRITES & set(words[1:]) and name not in ("sed", "perl"):
                add(*(w for w in plain if re.search(r"[/.]", w) and not re.match(r"[.\[]\S*[=|\[(\s]", w)))
            elif name in ("sed", "perl") and any(re.match(r"-\w*i|--in-place", w) for w in words[1:]):
                scripts = 0 if any(re.match(r"-\w*e", w) for w in words[1:]) and name == "sed" else 1
                rest = [w for w in plain if w]
                add(*(rest[scripts:] if len(rest) > scripts else [UNKNOWN]))
            elif name == "patch" or name == "git" and "apply" in words[1:3]:
                named = re.findall(r"^\+\+\+ (?:b/)?(\S+)", "\n".join(data), re.M)
                add(*(named or [UNKNOWN]))
            elif name in SHELLS:
                for part in data + inline:
                    walk(part, folder)
            elif PYTHON.match(name):
                for part in (data if not plain or "-" in words[1:2] else []) + inline:
                    files, commands = python_effects(part)
                    add(*files)
                    starts.extend(commands)
            elif name in OTHER_CODE and any(OTHER_WRITE.search(part) for part in data + inline):
                add(UNKNOWN)
    walk(HEREDOC.sub(cut, command), "")
    return frozenset(writes), tuple(tuple(w) for w in starts)


def scratch_script(path):
    """The text of a script in the temporary folder, as a list; empty for one of the project's own, which is a tool and answers for itself."""
    try:
        if path.endswith((".py", ".sh")) and temporary(path) and os.path.getsize(path) < SCRIPT_BYTES:
            with open(path, encoding="utf-8", errors="replace") as f:
                return [f.read()]
    except OSError:
        pass
    return []


def inline_programs(command):
    """Texts of Python and other programs written into a shell command (python - <<EOF, python -c, node -e)."""
    bodies, out = [], []

    def cut(m):
        bodies.append(m.group(4))
        return f" HEREDOC{len(bodies) - 1} {m.group(3)}\n"

    def walk(text):
        for words, _, inner in split_shell(text):
            data = [bodies[int(m.group(1))] for m in map(MARK.match, words) if m]
            words = [w for w in words if not MARK.match(w)]
            at = next((i for i, w in enumerate(words) if PYTHON.match(os.path.basename(w)) or os.path.basename(w) in OTHER_CODE), None)
            if at is not None:
                rest = words[at + 1:]
                out.extend([rest[i + 1] for i, w in enumerate(rest[:-1]) if re.fullmatch(r"-\w*[ce]", w)][:1])
                out.extend(data if rest[:1] == ["-"] or all(w.startswith("-") for w in rest) else [])
            for part in inner:
                walk(part)
    walk(HEREDOC.sub(cut, command))
    return out


def temporary(path):
    """In the system's temporary folder, unless the project itself lives there."""
    root = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    real = os.path.realpath(path) if os.path.isabs(path) else ""
    folders = [os.path.realpath(p) for p in ("/tmp", "/var/folders", tempfile.gettempdir())]
    return bool(real) and not real.startswith(root + os.sep) and any(real.startswith(f + os.sep) for f in folders)


def written(name, data):
    """Paths a tool call writes. A path that ends in UNKNOWN has a name the call does not give."""
    if name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        return {str(data.get("file_path") or data.get("notebook_path") or "")}
    return effects(str(data.get("command", "")))[0] if name == "Bash" else set()


def product_files(name, data, pattern):
    """The files matching `pattern` that a tool call writes, by their path in the project (four modules may each have a main.tf)."""
    paths = {p for p in written(name, data) if not temporary(p)}
    if any(p.endswith(UNKNOWN) for p in paths):
        paths |= set(re.findall(r"[^\s'\"=:(),\[\]]+\.\w+", str(data.get("command", ""))))
    root = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    real = {os.path.realpath(os.path.join(root, p)) for p in paths if not p.endswith(UNKNOWN)}
    names = {unicodedata.normalize("NFC", os.path.relpath(r, root) if r.startswith(root + os.sep) else r) for r in real}      # macOS may spell a Korean name in pieces
    return {f for f in names if re.search(pattern, f)}


def results(name, data, conf):
    """The documents and product files a tool call writes."""
    return set().union(*(product_files(name, data, conf[k]) for k in ("documents", "product_files") if conf.get(k)))


def started(name, data, conf):
    """The documents a tool call starts or writes anew."""
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    return {f for f in product_files(name, data, conf["documents"]) if name == "Write" or not os.path.exists(os.path.join(root, f))} if conf.get("documents") else set()


def since(log, messages):
    at = [i for i, e in enumerate(log) if e[0] == "said"]
    return log[at[-messages] if len(at) >= messages else 0:]


def starts(name, data, what, *also):
    """Does a tool call start `what` (a script, or a program with the words that must follow it)? A name in quoted text or in a grep is not a start."""
    program, *rest = what.split()
    while rest and program in WRAPPERS:        # "npx eslint" is started as eslint
        program, *rest = rest
    for words in effects(str(data.get("command", "")))[1] if name == "Bash" else ():
        first = os.path.basename(words[0])
        if first in SHELLS | OTHER_CODE or PYTHON.match(first):
            first = os.path.basename(next((w for w in words[1:] if not w.startswith("-")), "")) if program.endswith((".py", ".sh", ".js", ".mjs")) else first
        if first == program and all(w in words for w in (*rest, *also)) and "--selftest" not in words:
            return True
    return False


def ran(log, script, *also):
    return any(e[0] == "tool" and starts(e[1], e[2], script, *also) for e in log)


def passed(log, script, mark):
    """Did a run of `script` print `mark`?"""
    ids = {e[3] for e in log if ran([e], script)}
    return any(e[0] == "result" and e[1] in ids and mark.search(e[2]) for e in log)


def last_plan(log):
    """What build_plan.py printed for the last plan that passed."""
    ids = {e[3] for e in log if ran([e], "build_plan.py")}
    return next((e[2] for e in reversed(log) if e[0] == "result" and e[1] in ids and PLAN_PASSED.search(e[2])), "")


def unseen(plan, log, conf):
    """How the plan solves the problem and what it marks as the assistant's own, as far as the assistant has not written them to the person.
    With reply_parts it is the whole part of the plan: what looks different, before and after, is where a wrong problem shows."""
    whole = found([plan]).get("plan") if conf.get("reply_parts") else None
    if whole:
        return lacks({"plan": whole}, "\n".join(e[1] for e in log if e[0] == "wrote"))
    wrote = squash(" ".join(e[1] for e in log if e[0] == "wrote"))
    return [s for s in SOLUTION.findall(plan) + OWN_CHOICE.findall(plan) if squash(s) not in wrote]


def printed_by_script(e):
    """A program that ran may print a part; a file that was only read may hold one too, and that is not a part for this person."""
    for words in effects(str(e[2].get("command", "")))[1] if e[0] == "tool" and e[1] == "Bash" else ():
        first = os.path.basename(words[0])
        if (first in SHELLS | OTHER_CODE or PYTHON.match(first) or "/" in words[0]) and "--selftest" not in words:
            return True
    return False


def not_shown(log, conf):
    """The parts printed in this turn that did not reach the person, as sentences."""
    now, ids, kit, printed, cut, start = since(log, 1), set(), set(), [], False, None
    for i, e in enumerate(now):
        if printed_by_script(e):
            ids.add(e[3])
            kit |= {e[3]} if any(ran([e], t) for t in PRINTS_PART) else set()
        elif e[0] == "result" and e[1] in ids and PART.search(e[2]):
            printed.append(e[2])
            cut, start = False, i if start is None else start
        elif e[0] == "result" and e[1] in kit and ("[end of part]" in e[2] or "[for the person: " in e[2] or PLAN_PASSED.search(e[2]) and not printed):
            cut = True          # head, tail or grep left the part out, so nobody has read it
    parts = found(printed)
    told = {s for s in parts if step_told({"step": s}, now, conf)}
    lost = ["the part for the person was cut off by head, tail or grep; run the tool again and read all of its output"] if cut else []
    return lost + (lacks(parts, "\n".join(e[1] for e in now[start:] if e[0] == "wrote"), told) if parts else [])


def other_problem(log):
    """(the problem that was defined, the problem of the plan) when the first plan after it is about another one."""
    wide, plan, kind = "", "", {}
    for e in log:
        if e[0] == "tool":
            kind[e[3]] = "wide" if ran([e], "direction_compare.py") else "plan" if ran([e], "build_plan.py") else ""
        elif e[0] == "result" and kind.get(e[1]) and PLAN_PASSED.search(e[2]) and PROBLEM.search(e[2]):
            text = PROBLEM.search(e[2]).group(1)
            if kind[e[1]] == "wide":
                wide, plan = text, ""
            elif squash(text) == squash(wide):
                wide, plan = "", ""         # the plan follows from it; what comes later is another matter
            else:
                plan = text
    return (wide, plan) if wide and plan else None


def outside(plan, files):
    """Those of `files` that the plan does not name. `*` stays inside one folder, `**` does not; a folder stands for what is in it."""
    patterns = [p.strip().rstrip("/") for line in PLAN_FILES.findall(plan) for p in line.split(",") if p.strip()]
    names = [re.escape(p).replace(r"\*\*", ".*").replace(r"\*", "[^/]*").replace(r"\?", "[^/]") + r"(?:/.*)?" for p in patterns]
    return sorted(f for f in files if names and not any(re.fullmatch(n, f.replace(os.sep, "/")) for n in names))


def unverified(log, conf):
    """Number of files edited for this request, if a document was written or the limit passed and build_plan.py --verify has not run since the last edit."""
    now = since(log, 1)
    calls = [(i, e[1], e[2]) for i, e in enumerate(now) if e[0] == "tool"]
    edits = [(i, files) for i, files in ((i, results(n, d, conf)) for i, n, d in calls) if files]
    code = set().union(*(product_files(n, d, conf["product_files"]) for _, n, d in calls)) if conf.get("product_files") else set()
    count = len(set().union(*(files for _, files in edits)))
    if len(code) <= conf.get("file_limit", FILE_LIMIT) and not any(started(n, d, conf) for _, n, d in calls if n == "Write"):
        return 0
    return 0 if ran(now[edits[-1][0]:], "build_plan.py", "--verify") else count


def skills_used(log):
    return {str(e[2].get("skill", "")).split(":")[-1] for e in log if e[0] == "tool" and e[1] == "Skill"}


def step_done(step, log):
    runs = step["run"] if isinstance(step["run"], list) else [step["run"]]
    return any(passed(log, r, re.compile(step.get("passed") or r"\b0 problems")) for r in runs)


def step_told(step, log, conf):
    """Did the assistant tell the person that it leaves this step out, with a reason?"""
    names = "|".join(re.escape(n) for n in (step["step"], words().get(step["step"])) if n)
    line = re.compile(rf"{re.escape(conf.get('left_out') or LEFT_OUT)}\W+(?:{names})\W+\w.{{7,}}", re.I)
    return any(e[0] == "wrote" and line.search(e[1]) for e in log)


def describe_step(step):
    runs = step["run"] if isinstance(step["run"], list) else [step["run"]]
    return f"{step['step']} ({' or '.join(runs)}, until it prints what matches '{step.get('passed') or '0 problems'}')"


def steps_left(log, conf):
    """The "after" steps neither done since the last edit of this turn nor mentioned to the person."""
    now, out = since(log, 1), []
    for rule in conf.get("skill_steps") or []:
        edits = [i for i, e in enumerate(now) if e[0] == "tool" and product_files(e[1], e[2], rule["files"])]
        out += [(rule, s) for s in rule.get("after") or [] if edits and not step_done(s, now[edits[-1]:]) and not step_told(s, now, conf)]
    return out


MISSING = ("When none of them makes or checks what is needed, make the tool before the work: extend the closest one, or write a new one with a selftest into a folder of the registry, "
           "run tool_registry.py so that it is listed, then name it and use it.")


def registry_text():
    """(name of the registry file, its text); the text is empty when there is none."""
    path = os.path.join(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(), tool_registry.settings()["path"])
    if not os.path.isfile(path):
        return os.path.basename(path), ""
    with open(path, encoding="utf-8", errors="replace") as f:
        return os.path.basename(path), unicodedata.normalize("NFC", f.read())


def named_tools(log, rule):
    """Names in the "Tools:" lines written for this request."""
    names, head = [], re.compile(rf"^\W*{re.escape(rule.get('word') or 'Tools')}\W*:[\s*]*(\S.*)$", re.M | re.I)
    for text in (m.group(1) for e in since(log, 1) if e[0] == "wrote" for m in head.finditer(unicodedata.normalize("NFC", e[1]))):
        names += re.findall(r"`([^`]+)`", text) or [re.sub(r"\(.*", "", p) for p in re.split(r"[,·]", re.sub(r"\([^)]*\)", "", text))]
    return [n for n in (re.sub(r"\.\w+$", "", os.path.basename(n.strip(" *`.").split(" ")[0])) for n in names) if n]


def searched(log, file):
    """Was the registry opened or searched since the person's last message?"""
    return any(e[0] == "tool" and (file in unicodedata.normalize("NFC", json.dumps(e[2], ensure_ascii=False)) or ran([e], "tool_registry.py")) for e in since(log, 1))


def result_files(name, data, rule, conf):
    """The files of a result that a tool call writes, as `rule` names them or else as the other rules do."""
    return product_files(name, data, rule["files"]) if rule.get("files") else results(name, data, conf).union(*(product_files(name, data, r["files"]) for r in conf.get("skill_steps") or []))


def tools_unnamed(name, data, log, conf):
    """Why this call has to wait until the assistant said which tools it uses for this request, or None."""
    rule = conf.get("tools_named")
    if not isinstance(rule, dict):
        return None
    made = result_files(name, data, rule, conf)
    file, listed = registry_text() if made else ("", "")
    if not listed:
        return None
    names = named_tools(log, rule)
    strange = [n for n in names if not re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", listed)]
    opened = searched(log, file)
    if opened and names and not strange:
        return None
    word = rule.get("word") or "Tools"
    why = (f"{', '.join(strange)}: not in {file}. " if strange else f"{file} was not searched for this message, so what the line names is from memory. " if names
           else f"This is the first file made for this request, and nobody was told which tools it is made with. ")
    return (f"{', '.join(sorted(made))}: {why}Search {file} by what each step has to produce (python3 \"{KIT}/tools/tool_registry.py\" --find <output>): what decides the content, what makes it, what checks it. "
            f"Then write to the person \"{word}: `<name>`, `<name>`\" and start with the first. {MISSING}")


def tools_reminder(conf):
    """What comes with every message of the person when the rule is on."""
    rule = conf.get("tools_named")
    file, listed = registry_text() if isinstance(rule, dict) else ("", "")
    word = (rule or {}).get("word") or "Tools"
    return (f"[planning gate] For this message too: before you work or answer with a judgment of your own, search {file} by what has to come out of each step (python3 \"{KIT}/tools/tool_registry.py\" --find <output>), "
            f"write \"{word}: `<name>`\" to the person and run it. {MISSING} This holds for criteria, tables and wording in a reply as well as for files. A plain fact or a yes needs none.") if listed else None


def unsearched(log, conf):
    """True when the last turn was work (more than WORK_CALLS tool calls) and the registry was not searched in it."""
    now, file = since(log, 1), registry_text()[0]
    return isinstance(conf.get("tools_named"), dict) and bool(registry_text()[1]) and sum(e[0] == "tool" for e in now) > WORK_CALLS and not searched(now, file)


def tools_not_run(log, conf):
    """Tools that were named for this request and neither ran nor were invoked, when something was made."""
    rule, now = conf.get("tools_named"), since(log, 1)
    if not isinstance(rule, dict) or not any(e[0] == "tool" and tools_unnamed(e[1], e[2], [("said", "")], conf) for e in now):
        return []
    started = {re.sub(r"\.\w+$", "", os.path.basename(w)) for e in now if e[0] == "tool" and e[1] == "Bash" for ws in effects(str(e[2].get("command", "")))[1] for w in ws[:4]}
    return sorted({n for n in named_tools(log, rule)} - started - skills_used(now))


def corrected(log, conf):
    """The sentence with which the last message corrects something that was made before it in this session, or ""."""
    import decision_notice          # here and not above: it imports this file
    rule, now = conf.get("fix_tool_first"), since(log, 1)
    sentence = decision_notice.correcting(now[0][1], decision_notice.options({}).get("correction")) if isinstance(rule, dict) and now and now[0][0] == "said" else ""
    before = log[:len(log) - len(now)] if sentence else []
    return sentence if any(e[0] == "tool" and result_files(e[1], e[2], rule, conf) for e in reversed(before)) else ""


def tools_changed(log, rule):
    """[(where in the log, path)] of the scripts in the folders of the registry that were written, results left out."""
    root = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    folders = [os.path.realpath(f if os.path.isabs(f) else os.path.join(root, f)) for d in tool_registry.folders_of(registry_text()[1])
               for f in tool_registry.expand([d if d.startswith(("~", "/")) else os.path.join(root, d)])]
    out = []
    for i, e in enumerate(log):
        for p in written(e[1], e[2]) if e[0] == "tool" else ():
            real = os.path.realpath(p if os.path.isabs(p) else os.path.join(root, p))
            if os.path.splitext(real)[1] in TOOL_FILES and any(real.startswith(f + os.sep) for f in folders) and not (rule.get("files") and re.search(rule["files"], real)):
                out.append((i, real))
    return out


def tool_first(name, data, log, conf):
    """Why this edit of a result has to wait until the tool that let the corrected thing through was changed, or None."""
    rule = conf.get("fix_tool_first")
    made = result_files(name, data, rule, conf) if isinstance(rule, dict) else set()
    sentence = corrected(log, conf) if made and registry_text()[1] else ""
    if not sentence:
        return None
    now, fine, propose = since(log, 1), rule.get("fine") or FINE, rule.get("propose") or PROPOSE
    line = re.compile(rf"^\W*(?:{re.escape(fine)}|{re.escape(propose)})\W*:\s*\S.{{{REASON_CHARS - 1},}}", re.M | re.I)
    if any(e[0] == "wrote" and line.search(e[1]) for e in now):
        return None
    changed, flag, good = tools_changed(now, rule), re.compile(rule.get("selftest") or SELFTEST), re.compile(rule.get("passed") or SELFTEST_PASSED, re.I)
    for i, path in changed:
        runs = {e[3] for e in now[i:] if e[0] == "tool" and e[1] == "Bash" and ("selftest_all" in str(e[2].get("command")) or os.path.basename(path) in str(e[2].get("command")) and flag.search(str(e[2].get("command"))))}
        if any(e[0] == "result" and e[1] in runs and good.search(e[2]) for e in now[i:]):
            return None
    state = f"{', '.join(sorted({os.path.basename(p) for _, p in changed}))} was changed and its selftest has not passed since. " if changed else ""
    return (f"{', '.join(sorted(made))}: the person corrected what was made: \"{sentence}\". {state}The tool that let it through comes before the result. Say which one made or checked this, "
            f"add the missed case to its selftest, change it until it catches the case, and run the selftest; then edit. If none was there to catch it, make one. "
            f"A rule, a skill or a hook changes only after the person agrees: write \"{propose}: `<name>` - <what>\" and ask at the end. When no tool could have caught it: \"{fine}: <reason>\".")


def by_hand(log, conf):
    """Files of a result that one-off scripts wrote in the last turn, when no tool was changed in it."""
    rule, now, out = conf.get("fix_tool_first"), since(log, 1), set()
    if not isinstance(rule, dict) or not registry_text()[1] or tools_changed(now, rule):
        return []
    for e in now:
        if e[0] == "tool" and e[1] == "Bash":
            command = str(e[2].get("command", ""))
            runs = [w for w in effects(command)[1] if PYTHON.match(os.path.basename(w[0])) or os.path.basename(w[0]) in SHELLS | OTHER_CODE]
            if runs and ("<<" in command or any(temporary(os.path.expanduser(p)) for w in runs for p in w[1:])):
                out |= result_files(e[1], e[2], rule, conf)
    return sorted(out)


def reminder(text, log, conf):
    if not conf.get("new_problem") or not text:
        return None
    first = sum(e[0] == "said" for e in log) < 2          # the log ends with this message
    if not first and (len(text) < conf.get("long_message", LONG_MESSAGE) or not re.search(conf["new_problem"], text, re.I)):
        return None
    if STAGE_SKILLS & skills_used(since(log, RECENT_MESSAGES)):
        return None
    other = "" if first else "If it is a different problem from the one this session is about, ask first whether to open a new session for it. "
    return ("[planning gate] This looks like a new problem or a question of direction. " + other + "Say which stage it is in and use the skill of that name: "
            "discover (what goes wrong is not clear yet), define (which part comes first, and what outcome is meant), develop (the problem is settled, the answer is not), deliver (something is good and has to be measured and finished). "
            "Do not offer a solution before the problem and the intended outcome are settled. If the person asked to build one thing they already settled, "
            "start with build_plan.py. Ignore this for a small fix or a factual question.")


def ask_first(conf):
    return [*(conf.get("ask_first") or []), *(conf.get("paid_commands") or [])]


def before_commit(conf):
    """[(regex of the files it looks at, or None for all results; script)]"""
    return [(s.get("files"), s["run"]) if isinstance(s, dict) else (None, s) for s in conf.get("before_commit") or []]


def coverage(conf, root):
    """What each rule covers in this project. A rule that covers nothing looks switched on and never acts."""
    files = []
    for folder, subdirs, names in os.walk(root):
        subdirs[:] = [d for d in subdirs if not d.startswith(".") and d != "node_modules"]
        files += [os.path.relpath(os.path.join(folder, n), root) for n in names]

    def matched(pattern):
        n = sum(bool(re.search(pattern, f)) for f in files)
        return f"{n} files" + ("" if n else " - NOTHING: this rule never acts here")
    out = [f"{k}: {matched(conf[k])}" if conf.get(k) else f"{k}: off (no plan is asked for)" for k in ("documents", "product_files")]
    if isinstance(conf.get("tools_named"), dict):
        own, (file, listed) = conf["tools_named"], registry_text()
        out.append(f"tools_named: {matched(own['files']) if own.get('files') else 'documents, product files and skill steps'}" + ("" if listed else f" - OFF: {file} does not exist"))
    if isinstance(conf.get("fix_tool_first"), dict):
        import decision_notice
        own = conf["fix_tool_first"]
        out.append(f"fix_tool_first: {matched(own['files']) if own.get('files') else 'documents, product files and skill steps'}; corrections in English" + (" and as in decisions.correction" if decision_notice.options({}).get("correction") else " only"))
    out += [f"skill_first {r['files']}: {matched(r['files'])}" for r in conf.get("skill_first") or []]
    out += [f"skill_steps {r['files']}: {matched(r['files'])}; before: {', '.join(s['step'] for s in r.get('before') or []) or '-'}; after: {', '.join(s['step'] for s in r.get('after') or []) or '-'}"
            for r in conf.get("skill_steps") or []]
    out += [f"before_commit {s}: {'found' if any(os.path.basename(f) == s for f in files) else 'NOT FOUND in the project'}" + (f", for {matched(p)}" if p else "") for p, s in before_commit(conf)]
    out += [f"content of {r['tool']}: on" for r in conf.get("content") or []]
    out += [f"new_problem: {'on' if conf.get('new_problem') else 'off'}", f"verify_on_stop: {'on' if conf.get('verify_on_stop') else 'off'}", f"reply_parts: {'on' if conf.get('reply_parts') else 'off'}", "ask_first: " + (", ".join(ask_first(conf)) or "off")]
    return "\n".join(out)


def refusal(name, data, log, conf):
    listed = next((p for p in ask_first(conf) if starts(name, data, p)), None)
    if listed:
        m = APPROVED.search(str(data.get("command", "")))
        words = (m.group(1) or m.group(2)) if m else ""
        skill = words[6:].strip() if words.startswith("skill:") else ""
        by_person = not skill and len(squash(words)) > 1 and any(squash(words) in squash(e[1]) for e in log if e[0] == "said")
        if not by_person and not (skill and skill in skills_used(log)):
            return (f"'{listed}' is on this project's ask-first list (it costs money, reaches other people or cannot be undone) and nobody approved it. Tell the person what it will do and ask. Once approved, put APPROVED_BY=\"<their exact words>\" "
                    "in front, or APPROVED_BY=\"skill:<name>\" when a skill invoked in this session prescribes the run.")
    waits = tool_first(name, data, log, conf) or tools_unnamed(name, data, log, conf)
    if waits:
        return waits
    for rule in conf.get("skill_first") or []:
        files, missing = product_files(name, data, rule["files"]), [k for k in rule["skills"] if k not in skills_used(log)]
        if files and missing:
            return f"{', '.join(sorted(files))}: invoke {' and '.join(missing)} before editing this file. It has not been used in this session."
    for rule in conf.get("skill_steps") or []:
        files = product_files(name, data, rule["files"]) if rule.get("before") else set()
        missing = [s for s in rule.get("before") or [] if files and not step_done(s, log) and not step_told(s, since(log, RECENT_MESSAGES), conf)]
        if missing:
            return (f"{', '.join(sorted(files))}: a step of {rule['skill']} comes before this edit and was not done in this session: {'; '.join(map(describe_step, missing))}. "
                    f"Do it, or tell the person why not in a line \"{conf.get('left_out') or LEFT_OUT}: {missing[0]['step']} - <reason>\". If the check itself fails to run, that is a reason too; say so.")
    for rule in conf.get("content") or []:
        text = str(data.get(rule["field"]) or "")
        if re.search(rule["tool"], name) and re.search(rule["when"], text) and not any(re.search(p, text) for p in rule["one_of"]):
            return rule["say"]
    if not conf.get("documents") and not conf.get("product_files"):
        return None
    if starts(name, data, "git commit"):
        for files, script in before_commit(conf):
            edits = [i for i, e in enumerate(log) if e[0] == "tool" and (product_files(e[1], e[2], files) if files else results(e[1], e[2], conf))]
            if edits and not ran(log[edits[-1]:], script):
                return f"Run {script} after the last product edit and before this commit, and put what it lists as the assistant's own choices in the report."
    now, new = results(name, data, conf), started(name, data, conf)
    if not now:
        return None
    edited = set()
    for tool, given in [(name, data)] + [(e[1], e[2]) for e in since(log, 1) if e[0] == "tool"]:
        edited |= product_files(tool, given, conf["product_files"]) if conf.get("product_files") else set()
    recent = since(log, RECENT_MESSAGES)
    if (new or len(edited) > conf.get("file_limit", FILE_LIMIT)) and not passed(recent, "build_plan.py", PLAN_PASSED):
        what = f"{', '.join(sorted(new))} is a result on its own" if new else f"This is product file number {len(edited)} for one request"
        return (f"{what} and no plan has passed. Write the plan JSON (the problem and how this solves it, the files it may touch, "
                f"every choice with the person's decision or 'assistant: <reason>', and a verdict for every agreed step) and run {BUILD_PLAN} <plan.json> until it prints '0 problems'.")
    plan = last_plan(recent)
    moved = other_problem(log) if conf.get("reply_parts") and plan else None
    if moved and not step_told({"step": "define"}, log, conf):
        return (f"This plan is about \"{moved[1]}\", but the problem that was defined is \"{moved[0]}\". If it is the same problem, use the same sentence. If you went back to the problem, define the "
                f"new one first, or tell the person why that is not needed in a line \"{conf.get('left_out') or LEFT_OUT}: define - <reason>\".")
    beyond, hidden = outside(plan, now), unseen(plan, recent, conf)
    if beyond:
        return (f"{', '.join(beyond)}: outside the files this plan may touch ({', '.join(PLAN_FILES.findall(plan))}). If the problem can be solved without it, leave it and mention it "
                "at the end. If it cannot, add it to the plan, run it again and tell the person why.")
    if hidden:
        return ("The plan passed, but the person has not seen how it solves the problem or what you chose on your own:\n" + "\n".join(f"- {s}" for s in hidden)
                + "\nWrite these to the person, worded as in the plan, before you build. Ask about any that is hard to undo.")
    return None


def decide(event, conf):
    if not conf:
        return None
    kind = event.get("hook_event_name", "")
    if kind == "UserPromptSubmit":
        text = person_text({"type": "user", "message": {"content": event.get("prompt", "")}})
        log = events(event["transcript_path"], conf)
        log = log if log and log[-1] == ("said", text) else log + [("said", text)]
        sentence = corrected(log, conf) if text else ""
        first = (f"[planning gate] This sounds like a correction of something made here: \"{sentence}\". Before you touch the result, find the tool that let it through, add this case to its selftest and "
                 "change it until it catches the case. If this corrects nothing, ignore this." if sentence else None)
        note = "\n\n".join(n for n in (reminder(text, log, conf), first, tools_reminder(conf) if text else None) if n)
        return {"hookSpecificOutput": {"hookEventName": kind, "additionalContext": note}} if note else None
    if kind == "Stop":
        log = events(event["transcript_path"], conf)
        if event.get("last_assistant_message") and not any(e[0] == "wrote" and squash(e[1]) == squash(event["last_assistant_message"]) for e in log[-3:]):
            log.append(("wrote", event["last_assistant_message"]))       # the transcript may not hold the last message yet
        left, hidden = steps_left(log, conf) if conf.get("skill_steps") else [], not_shown(log, conf) if conf.get("reply_parts") else []
        line, notes = f"\"{conf.get('left_out') or LEFT_OUT}: %s - <reason>\"", []
        if left:
            notes.append("The last turn edited files that " + ", ".join(sorted({r["skill"] for r, _ in left})) + " covers, and a step is missing since the last edit: "
                         + "; ".join(describe_step(s) for _, s in left) + ". Do it and fix what it finds, or tell the person why not in a line " + line % left[0][1]["step"] + ".")
        if unsearched(log, conf):
            notes.append(f"The last turn was work and {registry_text()[0]} was not searched in it. Before going on, search it for what that turn made, and say which existing tool would have done or checked it.")
        idle = tools_not_run(log, conf)
        if idle:
            notes.append(f"You told the person that you use {', '.join(idle)}, and it did not run in the last turn. Run it now, or tell the person that it was not used and why.")
        hand = by_hand(log, conf)
        if hand:
            notes.append(f"A one-off script wrote {', '.join(hand)} in the last turn, so a tool was missing something. Put that step into the closest tool before you do it again, or make it one.")
        count = unverified(log, conf) if conf.get("verify_on_stop") and (conf.get("documents") or conf.get("product_files")) else 0
        if count:
            notes.append(f"{count} file{'s were' if count > 1 else ' was'} written and not compared with what was agreed. Run {BUILD_PLAN} <plan.json> --verify, then report "
                         "how many agreed steps are built as agreed and which are not checked.")
        if hidden:
            notes.append("The tools printed parts of the reply that did not arrive in it:\n" + "\n".join(f"- {h}" for h in hidden) + "\nTell the person what of it still helps them, in words they know, "
                         "the widest step first. For a part that does not, say so in a line " + line % "<step>" + ".")
        return {"later": "\n\n".join(notes)} if notes else None
    name = event.get("tool_name", "")
    why = refusal(name, event.get("tool_input") or {}, events(event["transcript_path"], conf), conf)
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}} if why else None


def selftest():
    conf = {"new_problem": r"problem|direction", "documents": r"proposals/", "product_files": r"\.swift$", "before_commit": ["decision_check.py"], "verify_on_stop": True, "ask_first": ["reader.py", "terraform destroy"],
            "paid_commands": ["claude -p"], "skill_first": [{"files": r"spec\.md$", "skills": ["write-spec"]}],
            "skill_steps": [{"files": r"\.css$", "skill": "screens", "before": [{"step": "screen plan", "run": "screen_plan.py"}], "after": [{"step": "finish", "run": ["press.mjs --finish", "finish.py"]}]}]}

    def said(text):
        return {"type": "user", "message": {"content": text}}

    def used(name, **data):
        return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": data}]}}

    def sh(command):
        return used("Bash", command=command)
    a, b, third = used("Edit", file_path="/app/A.swift"), used("Edit", file_path="/app/B.swift"), {"file_path": "/app/C.swift"}
    long, verify = "The direction is unclear to me. " * 6, sh("python3 tools/build_plan.py plan.json --verify")

    def plan(result="3 choices; 0 problems"):
        call = sh("python3 tools/build_plan.py plan.json")
        call["message"]["content"][0]["id"] = "t1"
        return call, {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": result}]}]}}

    def wrote(text):
        return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}

    def step(command, result="0 problems"):
        call = sh(command)
        call["message"]["content"][0]["id"] = command
        return call, {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": command, "content": result}]}}
    css, planned, finished = {"file_path": "/app/a.css"}, step("python3 screen_plan.py plan.json"), step("node tools/press.mjs plan.json --finish")
    styled = used("Edit", **css)
    own = "| Kind | What | Basis |\n|---|---|---|\n| number | Code expires after 10 minutes | assistant: no number was given |\n| screen | Sign-up | D-0007 |\n\n2 choices, 1 made by the assistant; 0 problems"
    scoped = "Problem: people cannot undo a delete\nSolution: A delete can be taken back\nFiles: /app/*.swift\n\n1 choices, 0 made by the assistant; 0 problems"
    swift = [("tool", "Edit", {"file_path": "/app/A.swift"}, "1")]
    drawn = {"content": [{"tool": "show_widget$", "field": "widget_code", "when": r"^\s*<svg", "one_of": ["made by draw.py", r"by hand:\s*\S"], "say": "Draw it with draw.py."}]}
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
        old, project = os.path.join(d, "proposals", "old.md"), os.environ.get("CLAUDE_PROJECT_DIR")
        os.makedirs(os.path.dirname(old))
        open(old, "w").close()
        os.environ["CLAUDE_PROJECT_DIR"] = d
        scratch = tempfile.mkdtemp()
        for file, text in (("t.py", "open('/app/C.swift', 'w').write('x')"), ("run.py", "import sys\nprint(open('/app/C.swift').read())")):
            with open(os.path.join(scratch, file), "w") as f:
                f.write(text)
        with open(os.path.join(d, "TOOLS.md"), "w") as f:
            f.write("Folders: `kit`\n\n| count | script |\n| press | script |\n")

        def named(*log):
            with_rule = {**conf, "tools_named": {}}
            return bool(tools_unnamed("Edit", {"file_path": "/app/C.swift"}, list(log), with_rule)), tools_not_run(list(log), with_rule)
        os.makedirs(os.path.join(d, "kit"))
        fixing, edited = {**conf, "fix_tool_first": {}}, ("tool", "Edit", {"file_path": os.path.join(d, "kit", "count.py")}, "7")

        def tested(result):
            return ("tool", "Bash", {"command": "python3 kit/count.py --selftest"}, "8"), ("result", "8", result)

        def fix(message, *log):
            return bool(tool_first("Edit", {"file_path": "/app/A.swift"}, [("said", "build"), *swift, ("said", message), *log], fixing))
        first_fix = bool(tool_first("Edit", {"file_path": "/app/A.swift"}, [("said", "that's wrong")], fixing))
        cases = [
            ("third product file without a plan", tool("Edit", third, said("build"), a, b), True),
            ("same file again", tool("Edit", {"file_path": "/app/B.swift"}, said("build"), a, b), False),
            ("plan passed before 'go'", tool("Edit", third, said("build"), *plan(), said("go"), a, b), False),
            ("the assistant's own choice, not shown", tool("Edit", third, said("build"), *plan(own), a, b), True),
            ("the same, shown to the person", tool("Edit", third, said("build"), *plan(own), wrote("I chose this myself: **Code expires after 10 minutes**."), a, b), False),
            ("the same before the first file", tool("Edit", third, said("build"), *plan(own)), True),
            ("how the problem is solved, not shown", tool("Edit", third, said("build"), *plan(scoped), a, b), True),
            ("the same, shown to the person", tool("Edit", third, said("build"), *plan(scoped), wrote("A delete can be taken back."), a, b), False),
            ("a file the plan does not name", tool("Edit", {"file_path": "/app/billing/D.swift"}, said("build"), *plan(scoped), wrote("A delete can be taken back.")), True),
            ("a document started without a plan", tool("Write", {"file_path": "/app/proposals/a.md"}, said("write it")), True),
            ("the same from the shell", bash("echo x > proposals/a.md", said("write it")), True),
            ("the same after a plan the person saw", tool("Write", {"file_path": "/app/proposals/a.md"}, said("write it"), *plan()), False),
            ("a pattern that starts at the project's root", bool(product_files("Write", {"file_path": old}, "^proposals/")), True),
            ("a small edit of a document that exists", tool("Edit", {"file_path": old}, said("fix the typo")), False),
            ("the same document written anew", tool("Write", {"file_path": old}, said("redo it")), True),
            ("a document written and not compared", stop(said("write it"), used("Write", file_path="/app/proposals/a.md")), True),
            ("a document compared", stop(said("write it"), used("Write", file_path="/app/proposals/a.md"), verify), False),
            ("a plan that still lists problems", tool("Edit", third, said("build"), *plan("3 choices; 10 problems"), a, b), True),
            ("many edits and no verification", stop(said("build"), a, b, used("Edit", **third)), True),
            ("verified after the last edit", stop(said("build"), a, b, used("Edit", **third), verify), False),
            ("edited again after verifying", stop(said("build"), a, b, used("Edit", **third), verify, a), True),
            ("edits of an earlier request", stop(said("build"), a, b, used("Edit", **third), said("why?")), False),
            ("a selftest is not a plan", tool("Edit", third, said("build"), sh("python3 build_plan.py --selftest"), a, b), True),
            ("a summary is not the person", tool("Edit", third, said("build"), a, b, said("This session is being continued from")), True),
            ("edits through the shell count", bash("sed -i s/a/b/ C.swift", said("build"), a, b), True),
            ("reading does not count", bash("grep -n x C.swift 2>/dev/null", said("build"), a, b), False),
            ("a new product file written by the shell counts", bash("cat > C.swift <<'E'\nlet a = 1\nE", said("build"), a, b), True),
            ("names inside a new script do not count", bash("cat > t.py <<'E'\na = 'C.swift'\nE", said("build"), a, b), False),
            ("a new script that writes one, run at once", bash("D=/tmp/x; cat > $D/t.py <<'E'\nopen('C.swift', 'w').write('x')\nE\npython3 $D/t.py", said("build"), a, b), True),
            ("a new script that writes one, not run", bash("cat > /tmp/x/t.py <<'E'\nopen('C.swift', 'w').write('x')\nE", said("build"), a, b), False),
            ("a new script that only reads one", bash("cat > /tmp/x/t.py <<'E'\nprint(open('C.swift').read())\nE\npython3 /tmp/x/t.py", said("build"), a, b), False),
            ("Python that writes into a new temporary folder", bash("python3 - <<'E'\nimport tempfile\nwith tempfile.TemporaryDirectory() as d:\n    open(d + '/C.swift', 'w').write('x')\nE", said("build"), a, b), False),
            ("Python that copies one from a new temporary folder", bash("python3 - <<'E'\nimport shutil, tempfile\nd = tempfile.mkdtemp()\nshutil.copy(d + '/C.swift', 'app/C.swift')\nE", said("build"), a, b), True),
            ("a file written after moving to the temporary folder", bash("cd /tmp/x && cat > C.swift <<'E'\nlet a = 1\nE", said("build"), a, b), False),
            ("a file only named in quoted text", bash("git log --grep 'fix C.swift'; echo C.swift", said("build"), a, b), False),
            ("a heredoc plan that names product files", bash("cat > plan.json <<'E'\n{\"what\": \"C.swift\"}\nE", said("build"), a, b), False),
            ("Python that writes a product file", bash("cd app && python3 - <<'E'\nfor n in ('C',):\n    p = f'{n}.swift'\n    open(p, 'w').write('x')\nE", said("build"), a, b), True),
            ("Python that only reads one", bash("python3 - <<'E'\nprint(open('C.swift').read())\nE", said("build"), a, b), False),
            ("a copy into a folder", bash("cp new/C.swift app/", said("build"), a, b), True),
            ("a copy out of the product", bash("cp C.swift notes.txt", said("build"), a, b), False),
            ("a target the command does not give", bash("grep -l x C.swift | while read f; do sed -i s/a/b/ \"$f\"; done", said("build"), a, b), True),
            ("a scratch copy in the temporary folder", bash(f"cp C.swift {tempfile.gettempdir()}/other/C.swift", said("build"), a, b), False),
            ("a file that needs a skill first", tool("Edit", {"file_path": "/app/spec.md"}, said("write it")), True),
            ("the same file after the skill", tool("Edit", {"file_path": "/app/spec.md"}, said("write it"), used("Skill", skill="kit:write-spec")), False),
            ("reading a file that needs a skill", bash("cat spec.md", said("write it")), False),
            ("a screen file before the skill's first step", tool("Edit", css, said("style it"), used("Skill", skill="screens")), True),
            ("the same after the step", tool("Edit", css, said("style it"), *planned), False),
            ("the step ran and found problems", tool("Edit", css, said("style it"), *step("python3 screen_plan.py plan.json", "2 problems")), True),
            ("the step left out, with a reason", tool("Edit", css, said("style it"), wrote("**Left out: screen plan** - only a colour changes.")), False),
            ("the step left out without a reason", tool("Edit", css, said("style it"), wrote("Left out: screen plan")), True),
            ("a turn that ends without the last step", stop(said("style it"), *planned, styled), True),
            ("the same with the step", stop(said("style it"), *planned, styled, *finished), False),
            ("the step without the word that makes it one", stop(said("style it"), *planned, styled, *step("node tools/press.mjs plan.json")), True),
            ("another script that counts as the step", stop(said("style it"), *planned, styled, *step("python3 finish.py")), False),
            ("edited again after the step", stop(said("style it"), *planned, styled, *finished, styled), True),
            ("a turn that left the step out and said so", stop(said("style it"), *planned, styled, wrote("Left out: finish - the server does not start here.")), False),
            ("a turn that touched no screen", stop(said("why?")), False),
            ("commit without the check", bash("git commit -m x", said("go"), a), True),
            ("commit after the check", bash("git commit -m x", said("go"), a, sh("python3 decision_check.py")), False),
            ("check before the last edit does not count", bash("git commit -m x", said("go"), sh("python3 decision_check.py"), a), True),
            ("commit without product edits", bash("git commit -m x", said("go")), False),
            ("commit after an edit a check does not look at", refusal("Bash", {"command": "git commit -m x"}, swift, {**conf, "before_commit": [{"files": r"\.sql$", "run": "decision_check.py"}]}) is None, True),
            ("commit after an edit it does look at", refusal("Bash", {"command": "git commit -m x"}, swift, {**conf, "before_commit": [{"files": r"A\.swift$", "run": "decision_check.py"}]}) is None, False),
            ("a drawing by hand, by the script, with a reason, and no drawing", [bool(refusal("mcp__visualize__show_widget", {"widget_code": c}, [], drawn)) for c in ("<svg><g/></svg>", "<svg><!-- made by draw.py --></svg>", "<svg><!-- by hand: a face --></svg>", "<p>x</p>")], [True, False, False, False]),
            ("a file made before the tools were named", named(("said", "make it"))[0], True),
            ("the same with a tool of the registry", named(("said", "make it"), ("tool", "Bash", {"command": "python3 tool_registry.py --find x"}, "0"), ("wrote", "Found it.\n**Tools:** `count.py`(numbers), `press`"))[0], False),
            ("a tool of the registry named from memory", named(("said", "make it"), ("wrote", "Tools: `press`"))[0], True),
            ("a search for the message before this one", named(("said", "make it"), ("tool", "Bash", {"command": "python3 tool_registry.py --find x"}, "0"), ("wrote", "Tools: `press`"), ("said", "again"), ("wrote", "Tools: `press`"))[0], True),
            ("the reminder with every message", [bool(tools_reminder({"tools_named": {}})), tools_reminder({})], [True, None]),
            ("a turn of work without a search", [unsearched([("said", "x"), *[("tool", "Bash", {"command": c}, "1") for c in w]], {"tools_named": {}}) for w in (["ls"] * 5, ["ls"], ["ls"] * 5 + ["python3 tool_registry.py --find x"])], [True, False, False]),
            ("a name that is not in the registry", named(("said", "make it"), ("tool", "Bash", {"command": "python3 tool_registry.py --find x"}, "0"), ("wrote", "Tools: `magic.py`"))[0], True),
            ("tools named for the request before this one", named(("said", "make it"), ("wrote", "Tools: `press`"), ("said", "again"))[0], True),
            ("no tool, with a reason", named(("said", "make it"), ("tool", "Bash", {"command": "python3 tool_registry.py --find x"}, "0"), ("wrote", "Tools: none - it is one word"))[0], True),
            ("a named tool that did not run", named(("said", "make it"), ("wrote", "Tools: `count`, `press`"), ("tool", "Bash", {"command": "node tools/press.mjs a"}, "1"), ("tool", "Edit", {"file_path": "/app/C.swift"}, "2"))[1], ["count"]),
            ("nothing made, so nothing to run", named(("said", "why"), ("wrote", "Tools: `count`"))[1], []),
            ("a correction of a result", fix("no, that's wrong"), True),
            ("the first message about something else", fix("make the button blue"), False),
            ("a correction when nothing was made here", first_fix, False),
            ("the tool was changed and not tested", fix("that's wrong", edited), True),
            ("the tool was changed and its selftest passed", fix("that's wrong", edited, *tested("selftest: pass")), False),
            ("the selftest failed", fix("that's wrong", edited, *tested("selftest: 1 failed")), True),
            ("the selftest ran before the change", fix("that's wrong", *tested("selftest: pass"), edited), True),
            ("no tool could have caught it", fix("that's wrong", ("wrote", "**Not the tool:** you changed your mind about the color")), False),
            ("a line without a reason", fix("that's wrong", ("wrote", "Not the tool: no")), True),
            ("a rule the person has to agree to", fix("that's wrong", ("wrote", "Tool to change: `screens` - a rule about one color")), False),
            ("the reason was given for the message before", fix("that's wrong", ("wrote", "Not the tool: you changed your mind"), ("said", "that's still wrong")), True),
            ("written by a one-off script", [by_hand([("said", "go"), ("tool", "Bash", {"command": c}, "1"), *more], fixing) for c, more in (
                (f"python3 {scratch}/t.py", ()), (f"python3 {scratch}/t.py", (edited,)), ("cp a.swift /app/C.swift", ()), ("python3 - <<'E'\nopen('/app/C.swift','w')\nE", ()))],
             [["/app/C.swift"], [], [], ["/app/C.swift"]]),
            ("a scratch script on disk that writes a product file", bash(f"cd {scratch} && python3 t.py", said("build"), a, b), True),
            ("the same given to a runner", bash(f"python3 {scratch}/run.py {scratch}/t.py", said("build"), a, b), True),
            ("a scratch script that only reads one", bash(f"python3 {scratch}/run.py", said("build"), a, b), False),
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
            ("a paid command inside a search", bash("grep -rn 'claude -p' . | head", said("go")), False),
            ("reading a paid tool is free", bash("sed -n 1,9p reader.py", said("go")), False),
            ("a command that cannot be undone", bash("cd infra && terraform destroy -auto-approve", said("clean up")), True),
            ("the same program doing something else", bash("terraform plan", said("clean up")), False),
            ("new problem gets a reminder", prompt(long, said("before")), True),
            ("no reminder right after defining", prompt(long, said("before"), used("Skill", skill="define")), False),
            ("no reminder right after discovering", prompt(long, said("before"), used("Skill", skill="kit:discover")), False),
            ("no reminder for a message another program sent", prompt(f"<task-notification>{long}</task-notification>", said("before")), False),
            ("no reminder for a short answer", prompt("no problem", said("before")), False),
            ("the first message of a session, whatever its words", prompt("Why did churn rise?"), True),
            ("files with the same name in different folders", tool("Edit", {"file_path": "/app/c/A.swift"}, said("build"), a, used("Edit", file_path="/app/b/A.swift")), True),
            ("one file named in two ways", bash("cd /app && sed -i s/a/b/ B.swift", said("build"), a, b), False),
            ("a removed file counts", bash("rm C.swift", said("build"), a, b), True),
            ("a formatter told to write", bash("prettier --write C.swift", said("build"), a, b), True),
            ("the same flag on a program that only reads", bash("grep -w x C.swift", said("build"), a, b), False),
            ("a listed check started through npx", starts("Bash", {"command": "npx eslint src"}, "npx eslint"), True),
        ]
        path = os.path.join(d, "t.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(r) for r in (said("style it"), *planned, styled)))
        kept = decide({"transcript_path": path, "hook_event_name": "Stop"}, conf) or {}
        cases.append(("a step left out is kept for the next message", (list(kept), "finish" in kept.get("later", "")), (["later"], True)))
        shown = [said("plan it"), *plan("Problem: people leave\n0 problems" + part("plan", ["Problem: people leave", "Solution: a call"])), wrote("Done.")]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(map(json.dumps, shown)))
        ends = {"transcript_path": path, "hook_event_name": "Stop"}
        cases.append(("a reply without its part is kept for the next message", list(decide(ends, {"reply_parts": True}) or {}), ["later"]))
        cases.append(("the last message counts before the transcript has it", decide({**ends, "last_assistant_message": "people leave; a call"}, {"reply_parts": True}), None))
        cases.append(("without the setting nothing is kept", decide(ends, {"new_problem": "x"}), None))
        with open(os.path.join(d, "workflow.json"), "w", encoding="utf-8") as f:
            json.dump({"planning_gate": {"reply_parts": True}}, f)
        env = {**os.environ, "WORKFLOW_CONFIG": os.path.join(d, "workflow.json"), "WORKFLOW_LATER": os.path.join(d, "later")}

        def program(script, **event):
            return subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), script)], input=json.dumps({"session_id": "s1", **event}), capture_output=True, text=True, env=env).stdout.strip()
        cases.append(("the end of a turn is never refused", program("planning_gate.py", **ends), ""))
        cases.append(("and the next message brings what was open", "people leave" in program("later.py", hook_event_name="UserPromptSubmit"), True))
        long_one = os.path.join(d, "long.jsonl")
        with open(long_one, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(r) for r in (said("write it"), used("Skill", skill="write-spec"), *planned, *[wrote("x" * 1024)] * (TAIL_BYTES // 1024 + 64), said("go on"))))
        cases.append(("a skill invoked before the part that is read", skills_used(events(long_one)), {"write-spec"}))
        cases.append(("a step passed before the part that is read", step_done(conf["skill_steps"][0]["before"][0], events(long_one, conf)), True))
        between = os.path.join(d, "between.jsonl")
        with open(between, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps({"type": "assistant", "uuid": t, BETWEEN: seen, "message": {"content": [{"type": "thinking", "thinking": t}]}}) for t, seen in (("Left out: define - the problem is the same", True), ("private", False))))
        cases.append(("what was said between two calls counts, thinking does not", ([e[1] for e in events(between)], step_told({"step": "define"}, events(between), {})), (["Left out: define - the problem is the same"], True)))
        settings, os.environ["WORKFLOW_CONFIG"] = os.environ.get("WORKFLOW_CONFIG"), os.path.join(d, "w.json")
        with open(os.environ["WORKFLOW_CONFIG"], "w", encoding="utf-8") as f:
            json.dump({"reply": {"words": {"define": "definir"}}}, f)
        cases.append(("a stage left out under its name in the person's language", step_told({"step": "define"}, [("wrote", "Left out: definir - ya lo decidiste")], {}), True))
        os.environ.pop("WORKFLOW_CONFIG") if settings is None else os.environ.update(WORKFLOW_CONFIG=settings)
        os.environ.pop("CLAUDE_PROJECT_DIR") if project is None else os.environ.update(CLAUDE_PROJECT_DIR=project)
    cases += [("programs written into a command", inline_programs("x=$(python3 - <<'E'\na = 1\nE\n); python3 -c 'b = 2'; python3 t.py - <<'E'\ndata\nE"), ["a = 1", "b = 2"])]
    log = [("said", "before"), ("said", long)]
    named = "Files: src/signup/**, docs, *.md, tests/test_*.py"
    cases += [("files a plan names", outside(named, {"src/signup/a/b.ts", "docs/x/y.md", "README.md", "tests/test_a.py"}), []),
              ("files it does not name", outside(named, {"src/signup2/a.ts", "sub/README.md", "tests/helper.py"}), ["src/signup2/a.ts", "sub/README.md", "tests/helper.py"]),
              ("a plan of an earlier version", outside("3 choices; 0 problems", {"a.ts"}), []),
              ("a later problem is offered its own session", "new session" in reminder(long, log, conf), True),
              ("the first one is not", "new session" in reminder(long, log[1:], conf), False),
              ("yq -i writes the file, not its expression", {os.path.basename(p) for p in written("Bash", {"command": "yq -i '.jobs.test = 1' .github/ci.yml"})}, {"ci.yml"})]
    on = {**conf, "reply_parts": True}

    def shell(command, result, i="p"):
        return [("tool", "Bash", {"command": command}, i), ("result", i, result)]
    plan_a, result_a = part("plan", ["Problem: people leave", "Solution: a call on day two"]), part("result", ["Problem: people leave", "Now: they stay"])
    ask = part("question", ["Which day?"])
    turn = [("said", "go on"), *shell("python3 tools/build_plan.py p.json", "Problem: people leave\nFiles: a\n0 problems" + plan_a)]
    done = [*turn, *shell("python3 tools/build_plan.py p.json --verify", "0 problems" + result_a, "q"), *shell("python3 tools/next_question.py q.json", ask, "r")]
    wide, late = shell("python3 tools/direction_compare.py c.json", "Problem: people leave\n0 problems", "w"), shell("python3 tools/build_plan.py p.json", "Problem: people never come\n0 problems", "z")
    cases += [("a part that did not reach the person", len(not_shown(turn, on)), 1),
              ("a part in the reply, with other labels", not_shown([*turn, ("wrote", "**Who is it for?** people leave\n\nSo: a call on day two")], on), []),
              ("a part cut off by tail", len(not_shown([("said", "x"), *shell("python3 tools/build_plan.py p.json | tail -3", "Not included: a bin\n[end of part]")], on)), 1),
              ("a part cut off by grep", len(not_shown([("said", "x"), *shell("python3 tools/build_plan.py p.json | grep problems", "3 choices; 0 problems")], on)), 1),
              ("read once, then only checked against a draft", not_shown([*turn, *shell("python3 tools/build_plan.py p.json > o.txt && python3 tools/reply.py --check d.md o.txt", "0 problems", "k"), ("wrote", "people leave, a call on day two")], on), []),
              ("cut off once, then read", not_shown([("said", "x"), *shell("python3 tools/build_plan.py p.json | tail -3", "[end of part]"), *turn[1:], ("wrote", "people leave, a call on day two")], on), []),
              ("a plan that still lists problems prints none", not_shown([("said", "x"), *shell("python3 tools/build_plan.py p.json", "3 problems")], on), []),
              ("written before the tool ran", len(not_shown([turn[0], ("wrote", "people leave, a call on day two"), *turn[1:]], on)), 1),
              ("several steps in one reply", not_shown([*done, ("wrote", "people leave. they stay. Which day?")], on), []),
              ("the question before the result", len(not_shown([*done, ("wrote", "Which day? people leave. they stay.")], on)), 1),
              ("a part left out with a reason", not_shown([*done, ("wrote", "people leave. they stay.\nLeft out: question - you settled the day already")], on), []),
              ("a part of an earlier turn", not_shown([*turn, ("said", "thanks")], on), []),
              ("a file that only shows a part", not_shown([("said", "x"), *shell("cat notes/example.txt", plan_a)], on), []),
              ("a part a script of the project printed", len(not_shown([("said", "x"), *shell("node tools/release.mjs", part("release", ["Version: 2"]))], on)), 1),
              ("the whole plan is shown before building", (len(unseen(turn[2][2], [("wrote", "a call on day two")], on)), unseen(turn[2][2], [("wrote", "people leave, a call on day two")], on)), (1, [])),
              ("a plan for the problem that was defined", other_problem([*wide, *turn]), None),
              ("a plan for another problem", other_problem([*wide, *late]), ("people leave", "people never come")),
              ("another matter after the plan that followed", other_problem([*wide, *turn, *late]), None),
              ("defined again for the new problem", other_problem([*wide, *late, *shell("python3 tools/direction_compare.py c.json", "Problem: people never come\n0 problems", "v"), *late]), None)]
    failed = [name for name, got, want in cases if got != want]
    if decide({"hook_event_name": "PreToolUse", "tool_name": "Edit", "tool_input": third}, {}) is not None:
        failed.append("no settings means no gate")
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "main.go"), "w").close()
        seen = coverage({"product_files": r"\.swift$", "before_commit": ["check.py"]}, d), coverage({"product_files": r"\.go$"}, d)
        if "NOTHING" not in seen[0] or "NOT FOUND" not in seen[0] or "product_files: 1 files" not in seen[1]:
            failed.append("--check names a rule that matches nothing")
        before, os.environ["WORKFLOW_CONFIG"] = os.environ.get("WORKFLOW_CONFIG"), os.path.join(d, "workflow.json")
        with open(os.environ["WORKFLOW_CONFIG"], "w") as f:
            f.write('{"planning_gate": {"product_files": "\\.swift$"}}')       # a single backslash is not valid JSON
        if not broken_settings({"hook_event_name": "UserPromptSubmit"}) or broken_settings({"hook_event_name": "PreToolUse"}):
            failed.append("broken settings are reported once per message and block nothing")
        os.environ.pop("WORKFLOW_CONFIG") if before is None else os.environ.update(WORKFLOW_CONFIG=before)
    for name in failed:
        print("FAIL:", name)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main():
    if "--selftest" in sys.argv:
        return selftest()
    if "--check" in sys.argv:
        print(coverage(settings(), os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()))
        return 0
    try:
        event = json.load(sys.stdin)
        result = broken_settings(event) or decide(event, settings())
        if event.get("hook_event_name") == "Stop":          # the reply is on the screen: nothing is refused any more
            later.keep(event, "planning_gate", (result or {}).get("later", ""))
            return 0
    except Exception as e:  # never block the work on the gate's own failure
        print(f"planning_gate skipped: {e!r}", file=sys.stderr)
        return 0
    if result:
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
