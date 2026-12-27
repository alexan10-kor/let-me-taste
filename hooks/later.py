#!/usr/bin/env python3
# input: UserPromptSubmit event without an argument; or Stop event and the command of another project's Stop hook as the one argument
# output: nothing when a turn ends; with the next message what was still open, as context for the assistant
"""Never answer twice: what is still open when a turn ends reaches the assistant with the person's next message.

When a turn ends, the reply is already on the screen and cannot be taken back. A hook that stops the turn there brings a second reply under the
first one, and the person has to work out which of the two counts. In one week of real sessions this happened 83 times in 1,328 messages, and
after most of them the second reply said that nothing had changed.

So no hook of this kit refuses the end of a turn. It gives what it found to keep(), and this script hands it over with the next message. The
price: when the person never writes again in that session, what was left open stays open. A check that must not be missed belongs in a PreToolUse
hook, before the act it guards.

    "UserPromptSubmit": python3 later.py                                one entry in all, needed by the hooks of this kit
    "Stop":             python3 later.py 'python3 my_stop_hook.py'      only for Stop hooks of your own that would hold the reply back

    python3 later.py --selftest
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time

STORE = os.environ.get("WORKFLOW_LATER") or os.path.join(os.path.expanduser("~"), ".cache", "let-me-taste", "later")
KEEP_DAYS = 14          # a session nobody returned to for this long is over (assistant judgment)
INTRO = ("When the last turn ended, these checks still had something open. The person was not told and need not be. Do what still applies before this turn ends, and mention it only if it changes "
         "something they were told. Do not answer the last message again: where a line below asks for that reply to be rewritten, leave it and see to it that this one is complete.")


def folder(event):
    session = str(event.get("session_id") or "")
    return os.path.join(STORE, session) if re.fullmatch(r"[\w-]+", session) else ""


def held(result):
    """What a hook wants to stop the turn for; empty when it lets the turn end."""
    if result.returncode == 2:
        return result.stderr.strip()
    try:
        out = json.loads(result.stdout)
    except ValueError:
        return ""
    if not isinstance(out, dict):
        return ""
    more = (out.get("hookSpecificOutput") or {}).get("additionalContext")          # this keeps the turn going as well
    return "\n".join(t for t in (out.get("reason") or "stopped without a reason" if out.get("decision") == "block" else "", more or "") if t)


def tidy():
    for root, _, files in os.walk(STORE, topdown=False):
        for name in files:
            path = os.path.join(root, name)
            if time.time() - os.path.getmtime(path) > KEEP_DAYS * 86400:
                os.remove(path)
        if root != STORE and not os.listdir(root):
            os.rmdir(root)


def keep(event, source, reason):
    """Keep what source found open at the end of this turn; an empty reason clears what it kept before."""
    place = folder(event)
    path = os.path.join(place, hashlib.sha256(source.encode()).hexdigest()[:12] + ".txt")
    if reason and place:
        os.makedirs(place, mode=0o700, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(reason)
        tidy()
    elif place and os.path.exists(path):
        os.remove(path)          # settled since the last time


def stop(event, raw, command):
    """Run a hook that would hold the reply back, keep what it says, let the turn end. Returns its exit code when it broke, so that a broken hook does not stay silent."""
    result = subprocess.run(command, shell=True, input=raw, capture_output=True, text=True)
    reason = held(result)
    keep(event, command, reason)
    if not reason:
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
    return 0 if reason else result.returncode


def next_message(event):
    """The held reminders of this session, once."""
    place, texts = folder(event), []
    for name in sorted(os.listdir(place)) if place and os.path.isdir(place) else []:
        path = os.path.join(place, name)
        with open(path, encoding="utf-8") as f:
            texts.append(f.read())
        os.remove(path)
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": INTRO + "\n\n" + "\n\n".join(texts)}} if texts else None


def selftest():
    failed = []
    with tempfile.TemporaryDirectory() as d:
        def call(event, *command):
            r = subprocess.run([sys.executable, os.path.abspath(__file__), *command], input=json.dumps({"session_id": "s1", **event}), capture_output=True, text=True, env={**os.environ, "WORKFLOW_LATER": d})
            return r.returncode, r.stdout.strip(), r.stderr.strip()

        def context(session="s1"):
            out = call({"hook_event_name": "UserPromptSubmit", "session_id": session})[1]
            return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""
        end = {"hook_event_name": "Stop"}
        says = lambda **k: "echo '" + json.dumps(k) + "'"
        silent = (0, "", "")
        first = call(end, says(decision="block", reason="run the tests"))
        second = call(end, "echo 'write the log' >&2; exit 2")
        other = context("s2")
        got = context()
        cases = [
            ("a hook that would stop the turn lets it end", (first, second), (silent, silent)),
            ("another session hears nothing", other, ""),
            ("the next message brings both", ("run the tests" in got, "write the log" in got, got.startswith(INTRO)), (True, True, True)),
            ("only once", context(), ""),
            ("more to do is held too", (call(end, says(hookSpecificOutput={"additionalContext": "one more"})), "one more" in context()), (silent, True)),
            ("the hook gets the event", (call(end, "grep -q s1 && " + says(decision="block", reason="seen")), "seen" in context()), (silent, True)),
        ]
        twice = "test -f %s/done || " % d + says(decision="block", reason="not yet")
        call(end, twice)
        open(os.path.join(d, "done"), "w").close()
        cases += [
            ("settled before the next message", (call(end, twice), context()), (silent, "")),
            ("a notice passes", json.loads(call(end, says(systemMessage="hi"))[1]), {"systemMessage": "hi"}),
            ("a broken hook is not silent", call(end, "echo broken >&2; exit 1"), (1, "", "broken")),
            ("an event without a session", call({**end, "session_id": "../x"}, says(decision="block", reason="r")), silent),
        ]
        failed = [f"{name}: got {got!r}, expected {want!r}" for name, got, want in cases if got != want]
    for text in failed:
        print("FAIL:", text)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main(argv):
    if argv == ["--selftest"]:
        return selftest()
    raw = sys.stdin.read()
    event = json.loads(raw)
    if event.get("hook_event_name") == "Stop" and len(argv) == 1:
        return stop(event, raw, argv[0])
    out = next_message(event) if event.get("hook_event_name") == "UserPromptSubmit" else None
    if out:
        print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
