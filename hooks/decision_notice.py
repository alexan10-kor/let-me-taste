#!/usr/bin/env python3
# input: decision files (decisions/*.md with front matter), a Claude Code hook JSON on stdin and the session transcript
# output: active decisions for a file; added to the assistant's context, required before an edit, asked for when an answer was not saved; the person's earlier corrections when another one comes; broken decision links with --check
"""Keep what the person decided, and put it in front of the assistant before it changes a file the decision governs.

Rework often starts when an assistant redoes something that was already decided,
or follows a decision that was later replaced. Each decision is one small file:

    ---
    id: D-0003
    title: Specs are written before tasks are opened
    status: active            # active | superseded | retired
    date: 2026-03-02
    decided_by: product owner # a role, not a name
    applies_to: [specs/**, tasks/**]    # files; "npm publish*" (with a space) for a command; "**" for the whole problem
    supersedes: D-0001
    superseded_by:
    superseded_because:       # missed context | misunderstood | new information | changed mind
    ---
    Why, what it rules out, where it came from.

What the hook does, in a project that has a decisions folder:
  save    When the person answers a question the assistant asked (a line that starts with "Situation:", the decision-request format, or the
          AskUserQuestion tool) and the turn ends without a decision file or a line "No decision to save: <reason>", the assistant is told
          so with the next message (later.py). The reply is never held back for it.
  show    Decisions about the whole problem (who it is for, what is left out) are added to the context with the first message, so they hold
          in a conversation that opens no file. Opening a file adds its active decisions, once per decision. Replaced decisions are not
          shown as rules; the active one names what it replaced.
  hold    An edit of a file, or a command, whose active decisions were not shown yet is refused once, with those decisions in the refusal.
          Edits made through the shell count. After the conversation is compacted the decisions are shown again.
  correct From the second message in a session that sounds like a correction, the earlier ones are put next to it, with the question how far
          it reaches: this result, this project, or other tasks too. That decides what is fixed. Nothing is blocked. It goes by phrases,
          so it misses some and is wrong about others; whether two corrections are the same kind is the assistant's to judge. It does not
          look into earlier sessions.
It cannot tell whether an edit follows a decision; build_plan.py --verify compares the result with what was agreed.

Settings (.claude/settings.json): see hooks/hooks.json. UserPromptSubmit and Stop without a matcher, SessionStart with "compact|clear",
PreToolUse with "Edit|Write|MultiEdit|NotebookEdit|Bash", PostToolUse with "Read|Edit|Write".
Optional, in workflow.json at the project root, for questions written in another format or language:
  {"decisions": {"question": "<regex of a line in your questions>", "nothing_to_save": "<regex of the line that says so>",
                 "said": "<regex; a message that matches is pointed out as a possible decision, and nothing is blocked>",
                 "correction": "<regex; phrases of your language with which you correct something, added to the English ones>"}}
and for decision files that a project keeps in its own place and shape:
  {"decisions": {"files": "<glob from the project root>", "fields": {"id": "<name in your files>", "status": "state.-1.value"},
                 "words": {"<your word for a status>": "active | superseded | retired"}}}
A field is a name, or a path into lists and objects; "<path> ~ <regex>" takes the first group that matches in it. The head of a file is the
front matter above, or one JSON object.
A project that finds its decisions with a search of its own (a database, links between records) names the command; it gets the path of the file and
prints what was decided about it, or nothing. That is added to the context once per folder:
  {"decisions": {"lookup": ["python3", "tools/search.py", "--about"]}}
Environment: DECISIONS_DIR (default decisions, relative to the project root).

    python3 decision_notice.py --path specs/login.md   # list decisions for a path
    python3 decision_notice.py --check                 # broken links, missing fields (exit 1 if any)
    python3 decision_notice.py --selftest
"""
import fnmatch
import glob
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import later  # noqa: E402
import planning_gate as gate  # noqa: E402  reads the transcript and finds the files a shell command writes

REQUIRED = ("id", "title", "status", "date", "applies_to")
STATUSES = ("active", "superseded", "retired")
OTHER_STATUS = {"accepted": "active", "deprecated": "retired"}      # words other decision records use
REASONS = ("missed context", "misunderstood", "new information", "changed mind")
QUESTION = r"^[\s>*-]*\**Situation:"
NOTHING_TO_SAVE = r"No decision to save:\s*\S"
LOOKUP_SECONDS = 10
TAIL_BYTES = 8 * 1024 * 1024      # one turn and the question before it
CORRECTION = re.compile(r"start over|from scratch|\bredo\b|\brevert\b|roll ?back|undo (?:that|this|it)|throw (?:it|this) away|we already decided"
                        r"|(?:that|this|it)(?:'s| is| was) (?:still )?(?:wrong|not (?:right|what|how))|not (?:what|how) (?:i|we) (?:asked|meant|said|want)"
                        r"|\b(?:i|we) (?:already |just )?(?:said|told you|asked you)\b|\byou (?:still |again )?(?:forgot|missed|ignored|misunderstood|didn'?t|did not|keep)\b"
                        r"|\bstill (?:wrong|missing|broken|not|doesn'?t|isn'?t)\b|\bwrong again\b", re.I)
CORRECTION_CHARS = 600     # a correction is said early in a message; what follows may be pasted text


def parse(path):
    """Front matter as a dict. Lists may be [a, b] or '- item' lines."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if not text.startswith("---"):
        return None
    head, _, body = text[3:].partition("\n---")
    if head.lstrip().startswith("{"):
        try:
            return {**json.loads(head), "_body": body.strip(), "_path": path}
        except ValueError:
            return None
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


def field(d, path):
    """The value at "a.-1.b" in a decision, or what "path ~ regex" finds in it."""
    path, _, pattern = (x.strip() for x in path.partition(" ~ "))
    for key in path.split("."):
        try:
            d = d[int(key)] if isinstance(d, list) else d[key]
        except (KeyError, IndexError, ValueError, TypeError):
            return None
    m = re.search(pattern, str(d)) if pattern else None
    return (m.group(1) if m else None) if pattern else d


def load(root, conf=None):
    out, conf = [], options({"cwd": root}) if conf is None else conf
    for p in sorted(glob.glob(os.path.join(root, conf.get("files") or os.path.join(folder(), "*.md")))):
        d = parse(p)
        if d:
            d.update({ours: field(d, theirs) for ours, theirs in (conf.get("fields") or {}).items()})
            d["status"] = (conf.get("words") or {}).get(d.get("status"), d.get("status"))
            d["status"] = OTHER_STATUS.get(str(d.get("status") or "").lower(), d.get("status"))
            if isinstance(d.get("applies_to"), str):
                d["applies_to"] = [d["applies_to"]] if d["applies_to"] else []
            out.append(d)
    return out


def matching(decisions, target, command=False):
    """Active decisions that apply to a path, or to a command (patterns with a space in them)."""
    target = target if command else target.replace(os.sep, "/")
    return [d for d in decisions if d.get("status") == "active"
            and any(fnmatch.fnmatch(target, pat) for pat in d.get("applies_to", []) if not command or " " in pat)]


def about_everything(decisions):
    """Active decisions about the whole problem, not about particular files."""
    return [d for d in decisions if d.get("status") == "active" and {"*", "**"} & set(d.get("applies_to", []))]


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
        if d.get("superseded_because") and d["superseded_because"].strip().lower() not in REASONS:
            problems.append(f"{name}: superseded_because must be one of {', '.join(REASONS)}")
        prev = d.get("supersedes")
        if prev and prev not in ids:
            problems.append(f"{name}: supersedes {prev}, which does not exist")
        elif prev and by_id[prev].get("status") == "active":
            problems.append(f"{name}: supersedes {prev}, which is still active")
    return problems


def describe(d):
    extra = f" (replaces {d['supersedes']})" if d.get("supersedes") else ""
    return f"- {d['id']} {d['title']}{extra} [{d.get('date', '')}] - {os.path.relpath(d['_path'])}"


def root_of(event):
    return os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()


def folder():
    return os.environ.get("DECISIONS_DIR", "decisions")


def inside(path, event):
    """The path from the project root, or None for a file outside the project."""
    rel = os.path.relpath(os.path.join(event.get("cwd") or root_of(event), path), root_of(event))
    return None if rel.startswith("..") else rel.replace(os.sep, "/")


def state_path(event):
    return os.path.join(tempfile.gettempdir(), f"decision_notice_{event.get('session_id', 'none')}{event.get('agent_id') or ''}.json")


def shown_before(event):
    try:
        with open(state_path(event)) as f:
            return set(json.load(f))
    except (OSError, ValueError):
        return set()


def not_shown(paths, event, commands=(), everything=False):
    """Active decisions for these files and commands that this session has not seen; they count as seen from now on."""
    ds, shown = load(root_of(event)), shown_before(event)
    found = [d for p in paths for d in matching(ds, p)] + [d for c in commands for d in matching(ds, c, True)] + (about_everything(ds) if everything else [])
    new = {d["id"]: d for d in found if d.get("id") and d["id"] not in shown}
    if new:
        with open(state_path(event), "w") as f:
            json.dump(sorted(shown | set(new)), f)
    return list(new.values())


def looked_up(rel, event):
    """What the project's own search says about a file, the first time a file of that folder is opened in this session."""
    command, mark = options(event).get("lookup"), "folder:" + os.path.dirname(rel)
    shown = shown_before(event)
    if not command or mark in shown:
        return ""
    with open(state_path(event), "w") as f:
        json.dump(sorted(shown | {mark}), f)
    r = subprocess.run([*command, rel], cwd=root_of(event), capture_output=True, text=True, timeout=LOOKUP_SECONDS)
    return r.stdout.strip() if r.returncode == 0 else ""


def edited(event):
    """Project files a tool call writes. When the command does not give a name, every project file it mentions counts."""
    data = event.get("tool_input") or {}
    paths = gate.written(event.get("tool_name", ""), data)
    if any(p.endswith(gate.UNKNOWN) for p in paths):
        paths = paths | set(re.findall(r"[^\s'\"=:(),\[\]]+\.\w+", str(data.get("command", ""))))
    found = (inside(p, event) for p in paths if p and not p.endswith(gate.UNKNOWN))
    return sorted({p for p in found if p and not p.startswith(folder() + "/")})


def commands_run(event):
    """The programs a shell command starts, each as one line of text."""
    if event.get("tool_name") != "Bash":
        return []
    return [" ".join([os.path.basename(words[0]), *words[1:]]) for words in gate.effects(str((event.get("tool_input") or {}).get("command", "")))[1] if words]


def options(event):
    """The "decisions" part of workflow.json; empty when the file is missing or broken (planning_gate.py reports a broken one)."""
    try:
        with open(os.environ.get("WORKFLOW_CONFIG") or os.path.join(root_of(event), "workflow.json"), encoding="utf-8") as f:
            return json.load(f).get("decisions") or {}
    except (OSError, ValueError):
        return {}


def last_exchange(event, conf):
    """(does the person's last message answer a question?, was a decision file written since?, what the assistant wrote since)."""
    with open(event["transcript_path"], "rb") as f:
        f.seek(0, os.SEEK_END)
        f.seek(max(0, f.tell() - TAIL_BYTES))
        lines = f.read().split(b"\n")
    wrote, answered, saved, question = "", False, False, re.compile(conf.get("question") or QUESTION, re.M)
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("isSidechain"):
            continue
        if gate.person_text(row):
            answered, saved, wrote = bool(question.search(wrote)), False, ""
        elif row.get("type") == "assistant":
            for b in (row.get("message") or {}).get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text":
                    wrote += "\n" + b.get("text", "")
                elif b.get("type") == "tool_use" and b.get("name") == "AskUserQuestion":
                    answered, saved, wrote = True, False, ""
                elif b.get("type") == "tool_use":
                    paths = (inside(p, event) for p in gate.written(b.get("name", ""), b.get("input") or {}) if p and not p.endswith(gate.UNKNOWN))
                    saved = saved or any(p and p.startswith(folder() + "/") for p in paths)
    return answered, saved, wrote


def correcting(text, more=None):
    """The sentence with which the person corrects something, or "" when nothing sounds like it. `more` is the project's own regex."""
    for sentence in re.split(r"(?<=[.!?])\s+|\n", text[:CORRECTION_CHARS]):
        if CORRECTION.search(sentence) or more and re.search(more, sentence, re.I):
            return sentence.strip()[:200]
    return ""


def corrected_before(event, conf):
    """Earlier corrections in this session, when this message is one too."""
    if not correcting(event.get("prompt", ""), conf.get("correction")):
        return []
    messages = [e[1] for e in gate.events(event["transcript_path"]) if e[0] == "said"]
    if messages and messages[-1].strip() == event["prompt"].strip():       # this message, when the transcript has it already
        messages.pop()
    return [s for s in (correcting(m, conf.get("correction")) for m in messages) if s]


def how_to_save():
    return (f"If it settles something later work has to follow, write {folder()}/<id>.md with the person's words and what it applies to (applies_to), no wider than "
            "those words reach: an answer about one case is not a rule for every case. Mark the decision it replaces. If it settles nothing, say \"No decision to save: <reason>\" in the reply.")


def hook(event):
    root, kind = root_of(event), event.get("hook_event_name") or "PostToolUse"
    if kind == "SessionStart":
        if os.path.exists(state_path(event)):
            os.remove(state_path(event))
        return None
    if not os.path.isdir(os.path.join(root, folder())) and not (kind == "PostToolUse" and options(event).get("lookup")):
        return None
    if kind == "UserPromptSubmit":
        conf, text = options(event), event.get("prompt", "")
        if not gate.person_text({"type": "user", "message": {"content": text}}):
            return None
        asked = re.search(conf.get("question") or QUESTION, last_exchange(event, conf)[2], re.M)
        standing, notes = not_shown([], event, everything=True), []
        if standing:
            notes.append("Active decisions about the whole problem (follow them, or ask before going against one):\n" + "\n".join(map(describe, standing)))
        if asked or conf.get("said") and re.search(conf["said"], text, re.I):
            notes.append("[decisions] This message may decide something. " + how_to_save())
        earlier = [] if gate.pick.options() else corrected_before(event, conf)          # the reader brings the earlier ones of the same kind
        if earlier:
            notes.append("[decisions] This sounds like a correction, and the person corrected something earlier in this session:\n" + "\n".join(f'- "{s}"' for s in earlier[-3:])
                         + "\nIf it is the same kind, do not start by redoing the result; something let it through twice. Say how far the correction reaches and fix it there: "
                         "only this result - the result; this project from now on - a decision or a setting; another kind of task too, which you can name - the tool, skill or "
                         "rule, after the person approves the change. If it is a different kind, or no correction, ignore this.")
        return {"hookSpecificOutput": {"hookEventName": kind, "additionalContext": "\n\n".join(notes)}} if notes else None
    if kind == "Stop":
        conf = options(event)
        answered, saved, wrote = last_exchange(event, conf)
        if not answered or saved or re.search(conf.get("nothing_to_save") or NOTHING_TO_SAVE, wrote):
            return None
        return {"later": "In the last turn the person answered your question and no decision was saved. " + how_to_save()}
    if kind == "PreToolUse":
        paths, commands = edited(event), commands_run(event)
        new = not_shown(paths, event, commands) if paths or commands else []
        if not new:
            return None
        return {"hookSpecificOutput": {"hookEventName": kind, "permissionDecision": "deny", "permissionDecisionReason":
                f"Active decisions govern {', '.join(paths[:3]) or 'this command'} and were not shown yet:\n" + "\n".join(map(describe, new))
                + "\nRepeat the call if it follows them. Ask the person before going against one."}}
    data = event.get("tool_input") or {}
    path = data.get("file_path") or data.get("notebook_path")
    rel = inside(path, event) if path else None
    if not rel:
        return None
    if rel.startswith(folder() + "/"):          # the assistant has just read or written this decision itself
        own = parse(os.path.join(root, rel)) if rel.endswith(".md") and os.path.isfile(os.path.join(root, rel)) else None
        if own and own.get("id"):
            with open(state_path(event), "w") as f:
                json.dump(sorted(shown_before(event) | {own["id"]}), f)
        return None
    new = not_shown([rel], event)
    text = "\n\n".join(filter(None, [new and f"Active decisions for {rel} (follow them, or ask before going against one):\n" + "\n".join(map(describe, new)), looked_up(rel, event)]))
    if not text:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}


def selftest():
    for name in ("CLAUDE_PROJECT_DIR", "WORKFLOW_CONFIG", "TOOLS_REGISTRY"):     # run from inside a session, the settings of a real project would take part
        os.environ.pop(name, None)
    failed = []
    with tempfile.TemporaryDirectory() as root:
        os.makedirs(os.path.join(root, "decisions"))
        files = {
            "D-0001.md": "---\nid: D-0001\ntitle: Old rule\nstatus: superseded\ndate: 2026-01-01\napplies_to: [specs/**]\nsuperseded_by: D-0002\n---\nold\n",
            "D-0002.md": "---\nid: D-0002\ntitle: New rule\nstatus: active\ndate: 2026-02-01\napplies_to:\n  - specs/**\nsupersedes: D-0001\n---\nnew\n",
            "D-0003.md": "---\nid: D-0003\ntitle: Broken\nstatus: active\ndate: 2026-02-02\napplies_to: [app/*]\nsuperseded_by: D-0009\nsuperseded_because: bad luck\n---\n",
        }
        for name, text in files.items():
            open(os.path.join(root, "decisions", name), "w").write(text)
        ds = load(root)
        hits = [d["id"] for d in matching(ds, "specs/login/flow.md")]
        if hits != ["D-0002"]:
            failed.append(f"matching returned {hits}")
        problems = check(ds)
        if len(problems) != 3 or not all("D-0003" in p for p in problems):
            failed.append(f"check returned {problems}")
        event = {"session_id": "selftest-" + str(os.getpid()), "cwd": root,
                 "tool_input": {"file_path": os.path.join(root, "specs", "a.md")}}
        first, second = hook(event), hook(event)
        if not first or "D-0002" not in first["hookSpecificOutput"]["additionalContext"]:
            failed.append("hook did not report D-0002")
        if second is not None:
            failed.append("hook repeated a decision in the same session")

        def tool(kind, name, **data):
            return hook({**event, "hook_event_name": kind, "tool_name": name, "tool_input": data}) is not None

        def fresh():
            hook({**event, "hook_event_name": "SessionStart"})

        def said(text):
            return {"type": "user", "message": {"content": text}}

        def did(*parts):
            return {"type": "assistant", "message": {"content": [{"type": "text", "text": p} if isinstance(p, str) else {"type": "tool_use", "name": p[0], "input": p[1]} for p in parts]}}

        def turn(kind, *rows, **more):
            log = os.path.join(root, "t.jsonl")
            with open(log, "w", encoding="utf-8") as f:
                f.write("\n".join(json.dumps(r) for r in rows) + "\n{broken")
            return hook({**event, "hook_event_name": kind, "transcript_path": log, **more}) is not None
        spec = os.path.join(root, "specs", "a.md")
        fresh()
        cases = [
            ("an edit before the decision was shown", tool("PreToolUse", "Edit", file_path=spec), True),
            ("the same edit after the refusal showed it", tool("PreToolUse", "Edit", file_path=spec), False),
            ("a file no decision governs", tool("PreToolUse", "Edit", file_path=os.path.join(root, "notes.md")), False)]
        fresh()
        cases += [
            ("after compaction the decision is shown again", tool("PreToolUse", "Bash", command="cd specs && sed -i s/a/b/ a.md"), True)]
        fresh()
        cases += [
            ("reading through the shell is not an edit", tool("PreToolUse", "Bash", command="cat specs/a.md"), False),
            ("a decision the assistant wrote itself", tool("PostToolUse", "Write", file_path=os.path.join(root, "decisions", "D-0002.md")), False),
            ("is not held back later", tool("PreToolUse", "Edit", file_path=spec), False)]
        ask, answer = did("Situation: two layouts.\nA. one page B. three pages"), said("B, but keep the title")
        save = did(("Write", {"file_path": os.path.join(root, "decisions", "D-0010.md")}))
        cases += [
            ("an answer that was not saved", turn("Stop", ask, answer, did("Done.")), True),
            ("an answer that was saved", turn("Stop", ask, answer, save, did("Done.")), False),
            ("an answer saved through the shell", turn("Stop", ask, answer, did(("Bash", {"command": "cat > decisions/D-0010.md <<'E'\nx\nE"}))), False),
            ("reading a decision is not saving", turn("Stop", ask, answer, did(("Read", {"file_path": os.path.join(root, "decisions", "D-0002.md")}))), True),
            ("the reply says there is nothing to save", turn("Stop", ask, answer, did("No decision to save: the answer was a question back.")), False),
            ("no question was asked", turn("Stop", did("Done."), said("thanks"), did("Bye.")), False),
            ("an earlier question, already answered", turn("Stop", ask, answer, save, did("Done."), said("thanks"), did("Bye.")), False),
            ("the question tool", turn("Stop", said("go"), did(("AskUserQuestion", {})), did("Done.")), True),
            ("a note when the answer arrives", turn("UserPromptSubmit", said("go"), ask, prompt="B"), True),
            ("no note for another message", turn("UserPromptSubmit", said("go"), did("Done."), prompt="thanks"), False),
            ("no note for a system notice", turn("UserPromptSubmit", ask, prompt="<task-notification>x</task-notification>"), False)]
        with open(os.path.join(root, "decisions", "D-0011.md"), "w") as f:
            f.write("---\nid: D-0011\ntitle: Production keeps two replicas\nstatus: active\ndate: 2026-02-03\napplies_to: [infra/**, \"terraform apply*\"]\n---\n")
        with open(os.path.join(root, "decisions", "D-0012.md"), "w") as f:
            f.write("---\nid: D-0012\ntitle: It is for people who already pay\nstatus: accepted\ndate: 2026-02-03\napplies_to: [\"**\"]\n---\n")
        cases += [
            ("a command no decision governs", tool("PreToolUse", "Bash", command="terraform plan"), False),
            ("a command a decision governs", tool("PreToolUse", "Bash", command="cd infra && terraform apply -auto-approve"), True),
            ("the same command after it was shown", tool("PreToolUse", "Bash", command="cd infra && terraform apply -auto-approve"), False),
            ("a decision about the whole problem comes with the first message", turn("UserPromptSubmit", did("Done."), prompt="What should the summary say?"), True),
            ("and not with the next one", turn("UserPromptSubmit", did("Done."), prompt="And the title?"), False)]
        os.remove(os.path.join(root, "decisions", "D-0012.md"))
        wrong = said("That's not what I asked. Keep the order.")
        cases += [
            ("the first correction", turn("UserPromptSubmit", said("go"), did("Done."), prompt="You forgot the title again."), False),
            ("the second correction", turn("UserPromptSubmit", wrong, did("Done."), prompt="You forgot the title again."), True),
            ("the first one, already in the transcript", turn("UserPromptSubmit", said("go"), did("Done."), wrong, prompt="That's not what I asked. Keep the order."), False),
            ("a request after a correction", turn("UserPromptSubmit", wrong, did("Done."), prompt="Good. Now run it again for May."), False),
            ("a correction in pasted text further down", turn("UserPromptSubmit", wrong, did("Done."), prompt="Summarize this. " + "x " * 400 + "That is wrong."), False)]
        with open(os.path.join(root, "workflow.json"), "w") as f:
            json.dump({"decisions": {"question": "^Context:", "said": "from now on", "correction": "schon wieder"}}, f)
        cases += [
            ("a question in the project's own format", turn("Stop", did("Context: x"), answer, did("Done.")), True),
            ("words that decide without a question", turn("UserPromptSubmit", did("Done."), prompt="From now on no pop-ups."), True),
            ("a correction in the project's own language", turn("UserPromptSubmit", wrong, did("Done."), prompt="Schon wieder ohne Titel."), True)]
        fresh()
        failed += [name for name, got, want in cases if got != want]
    with tempfile.TemporaryDirectory() as root:        # a project without decision files, with a search of its own
        os.environ["CLAUDE_PROJECT_DIR"] = root
        with open(os.path.join(root, "search.py"), "w") as f:
            f.write("import sys\nprint('D-7 about ' + sys.argv[1] if 'shop' in sys.argv[1] else '')\n")
        with open(os.path.join(root, "workflow.json"), "w") as f:
            json.dump({"decisions": {"lookup": [sys.executable, "search.py"]}}, f)
        opened = {"hook_event_name": "PostToolUse", "tool_name": "Read", "session_id": f"selftest-lookup-{os.getpid()}", "cwd": root}
        said = [hook({**opened, "tool_input": {"file_path": os.path.join(root, p)}}) for p in ("shop/a.py", "shop/b.py", "docs/a.md", "../out.md")]
        os.remove(state_path(opened))
        if "D-7 about shop/a.py" not in json.dumps(said[0]) or any(said[1:]):
            failed.append(f"the project's own search, once per folder: {said}")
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
        result = hook(event)
        if event.get("hook_event_name") == "Stop":          # the reply is on the screen: nothing is refused any more
            later.keep(event, "decision_notice", (result or {}).get("later", ""))
            return 0
    except Exception as e:  # never block the work on the hook's own failure
        print(f"decision_notice skipped: {e!r}", file=sys.stderr)
        return 0
    if result:
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
