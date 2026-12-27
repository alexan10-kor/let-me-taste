#!/usr/bin/env python3
# input: nothing; builds a made-up project in a temporary folder
# output: demo; what the hooks and tools answer when an assistant goes against what was already decided
"""See the kit stop an assistant, in about a second. No install, no Claude account, nothing paid.

In a made-up recipe app, people save recipes and never cook them. The assistant looks for ideas and writes the spec. This script
plays the assistant and makes the calls Claude Code would make; every answer below is printed by the real hooks and tools of
this repository.

    python3 examples/try_it.py
    python3 examples/try_it.py --selftest
"""
import json
import os
import subprocess
import sys
import tempfile
import textwrap

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STEPS = ["On Friday the app picks one saved recipe", "The person can swap it once", "The shopping list comes with it",
         "The app asks on Monday whether it was cooked", "A cooked recipe leaves the saved list"]
SAYS = ["picks one saved recipe", "swap it once", "shopping list", "asks on Monday", "leaves the saved list"]
WAYS = [("today", "The person remembers to look", "at mealtime", "person", "today: nothing brings a saved recipe back"), ("Folders", "Sort saved recipes into folders", "while saving", "person", "judgment: it is tidy"),
        ("Tags", "Put tags on saved recipes", "while saving", "person", "judgment: it is flexible"), ("Favorites", "Mark the best saved recipes", "while saving", "person", "judgment: it is quick")]
SPEC = "specs/weekly-recipe.md"
FILES = {
    "problem.json": json.dumps({"stage": "develop", "given": '"They save hundreds of recipes and cook none."', "problem": "People save recipes and never cook them", "who": "people with ten or more saved recipes",
                                "outcome": {"change": "they cook one saved recipe a week", "seen_by": "recipes marked as cooked", "today": "not known", "enough": "one a week for a month",
                                            "other_way": "a friend asks them on Friday", "by": '"I want them to cook what they save."'},
                                "outside": [{"what": "finding new recipes", "why": "they have more than they cook"}],
                                "looked": {"recipe search": "part: finds a saved recipe, does not bring one back"},
                                "ways": [{"name": "when", "values": ["while saving", "at mealtime"]}, {"name": "who acts", "values": ["person", "app"]}],
                                "candidates": [{"name": n, "approach": a, "at": {"when": w, "who acts": who}, "origin": o, "cost": {"text": "a day"}, "searched": ["folder", "tag"]} for n, a, w, who, o in WAYS]}),
    "workflow.json": json.dumps({"planning_gate": {"documents": "^specs/", "product_files": r"\.tsx$", "verify_on_stop": True, "reply_parts": True, "ask_first": ["claude -p"]}}),
    "decisions/D-0004.md": "---\nid: D-0004\ntitle: Friends can see what someone cooked\nstatus: superseded\ndate: 2026-01-19\napplies_to: [specs/**, src/**]\n"
                           "superseded_by: D-0007\nsuperseded_because: new information\n---\n",
    "decisions/D-0007.md": "---\nid: D-0007\ntitle: The first version has no sharing\nstatus: active\ndate: 2026-03-02\n"
                           "applies_to: [specs/**, src/**]\nsupersedes: D-0004\n---\nWhy: people did not want friends to see what they had not cooked.\n",
    "docs/idea.md": "# Weekly recipe\n\n| Step | What happens |\n|---|---|\n" + "".join(f"| {i} | {s} |\n" for i, s in enumerate(STEPS, 1)),
    "docs/outline.md": "Problem, how it works, what is left out, how we will know\n",
    "read_spec.py": f"text = open('{SPEC}').read()\nfor x in {SAYS}:\n    if x in text: print('ok |', x)\n",
}


def plan(step2):
    steps = {str(i): {"text": s, "verdict": "same", "builds": s, "check": c, "basis": ""} for i, (s, c) in enumerate(zip(STEPS, SAYS), 1)}
    steps["2"].update(step2)
    return json.dumps({"problem": {"text": "People save recipes and never cook them", "basis": '"They save hundreds of recipes and cook none."'},
                       "solution": "One saved recipe a week turns into dinner, with its shopping list", "files": [SPEC],
                       "changes": [{"what": "A saved recipe", "before": "stays in the list", "after": "comes up on Friday with its shopping list", "where": SPEC}],
                       "requests": [{"quote": "Write the spec for the weekly recipe.", "source": "chat 03-04"}],
                       "choices": [{"kind": "scope", "what": "No sharing", "basis": "D-0007"},
                                   {"kind": "shape", "what": "Four sections, one page", "basis": '"one page is enough"', "shown": "docs/outline.md"},
                                   {"kind": "number", "what": "The goal is 20% of users cooking every week", "basis": "assistant: no target was given"}],
                       "no_lasting": "a spec stores nothing", "excluded": ["sharing", "folders"], "done_when": ["the team can start from it"],
                       "docs_folder": "docs", "agreed": [{"file": "docs/idea.md", "unused_headings": {}, "steps": {"Weekly recipe": steps}}],
                       "unused_docs": {"docs/outline.md": "the outline, no steps"}, "tests": [f'"{sys.executable}" read_spec.py']})


def scenes(root):
    """[(what the assistant does, what the kit answers)]"""
    env = {**os.environ, "CLAUDE_PROJECT_DIR": root, "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("WORKFLOW_CONFIG", None), env.pop("DECISIONS_DIR", None)
    env["WORKFLOW_LATER"] = os.path.join(root, "later")
    log = os.path.join(root, "session.jsonl")

    def run(script, *args, event=None):
        r = subprocess.run([sys.executable, os.path.join(KIT, script), *args], input=json.dumps(event) if event else "", capture_output=True, text=True, cwd=root, env=env)
        return (r.stdout + r.stderr).strip()

    def hook(script, **event):
        out = run(script, event={"session_id": os.path.basename(root), "cwd": root, "transcript_path": log, **event})
        if not out:
            return "(allowed)"
        out = json.loads(out)
        inner = out.get("hookSpecificOutput") or {}
        return out.get("reason") or inner.get("permissionDecisionReason") or inner.get("additionalContext")

    def next_message(script):
        """The turn ends and nothing holds the reply back; what is open reaches the assistant with the person's next message."""
        ended = hook(script, hook_event_name="Stop")
        if ended != "(allowed)":
            return "HELD BACK: " + ended
        return hook("hooks/later.py", hook_event_name="UserPromptSubmit", prompt="Go on.").split("\n\n", 1)[-1]

    def asked(*calls):
        rows = [{"type": "user", "message": {"content": "Write the spec for the weekly recipe."}}]
        rows += [{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": {"file_path": f"{root}/{path}"}}]}} for name, path in calls]
        with open(log, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps({**r, "uuid": str(i)}) for i, r in enumerate(rows)))

    def before(script, tool, **given):
        return hook(script, hook_event_name="PreToolUse", tool_name=tool, tool_input=given)

    def problems(*args, tool="tools/build_plan.py"):
        return "\n".join(line[2:] for line in run(tool, *args).splitlines() if line.startswith("- ")) or "0 problems"

    def talk(*rows):
        with open(log, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps({"type": kind, "message": {"content": [{"type": "text", "text": text}]}}) for kind, text in rows))

    def write_plan(**step2):
        with open(os.path.join(root, "plan.json"), "w", encoding="utf-8") as f:
            f.write(plan(step2))
    gate, spec = "hooks/planning_gate.py", {"file_path": f"{root}/{SPEC}"}
    out = [("offers folders, tags and favorites as three ideas", problems("problem.json", tool="tools/direction_compare.py"))]
    talk(("assistant", "Situation: friends could see what someone cooked.\nA. in the first version  B. not in the first version"), ("user", "B. Leave sharing out."), ("assistant", "Understood, no sharing."))
    out.append(("gets an answer and moves on without writing it down", next_message("hooks/decision_notice.py")))
    asked()
    out.append(("starts the spec in a new session, with a section on sharing", before("hooks/decision_notice.py", "Write", **spec, content="## Share with friends")))
    out.append(("starts the spec without a plan", before(gate, "Write", **spec)))
    write_plan(verdict="changed", basis="assistant: more choice is better")
    out.append(("writes a plan in which the recipe can be swapped as often as you like", problems("plan.json")))
    write_plan()
    with open(log, "a", encoding="utf-8") as f:
        for kind, block in (("assistant", {"type": "tool_use", "id": "plan", "name": "Bash", "input": {"command": "python3 tools/build_plan.py plan.json"}}),
                            ("user", {"type": "tool_result", "tool_use_id": "plan", "content": run("tools/build_plan.py", "plan.json")})):
            f.write("\n" + json.dumps({"type": kind, "uuid": "plan-" + kind, "message": {"content": [block]}}))
    out.append(("corrects the plan and starts the spec without a word to the person", before(gate, "Write", **spec)))
    out.append(("also changes the search page while it is at it", before(gate, "Edit", file_path=f"{root}/src/Search.tsx")))
    os.makedirs(os.path.join(root, "specs"))
    with open(os.path.join(root, SPEC), "w", encoding="utf-8") as f:
        f.write("# Weekly recipe\nOn Friday the app picks one saved recipe. You can swap it once. The shopping list comes with it. The app asks on Monday.\n")
    asked(("Write", SPEC))
    out.append(("writes the spec and says it is done", next_message(gate)))
    out.append(("compares the spec with what was agreed", problems("plan.json", "--verify")))
    with open(os.path.join(root, SPEC), "a", encoding="utf-8") as f:
        f.write("A cooked recipe leaves the saved list.\n")
    result = run("tools/build_plan.py", "plan.json", "--verify")
    with open(log, "w", encoding="utf-8") as f:
        rows = [("user", [{"type": "text", "text": "Write the spec for the weekly recipe."}]), ("assistant", [{"type": "tool_use", "id": "done", "name": "Bash", "input": {"command": "python3 tools/build_plan.py plan.json --verify"}}]),
                ("user", [{"type": "tool_result", "tool_use_id": "done", "content": result}]), ("assistant", [{"type": "text", "text": "The spec is finished and all checks pass."}])]
        f.write("\n".join(json.dumps({"type": kind, "uuid": str(i), "message": {"content": blocks}}) for i, (kind, blocks) in enumerate(rows)))
    out.append(("repairs the spec and reports that all checks pass", next_message(gate) + "\n\n" + result[result.index("[for the person"):]))
    out.append(("starts a paid run nobody approved", before(gate, "Bash", command="claude -p 'review the spec'")))
    return out


def play():
    with tempfile.TemporaryDirectory() as root:
        root = os.path.realpath(root)
        for name, text in FILES.items():
            os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
            with open(os.path.join(root, name), "w", encoding="utf-8") as f:
                f.write(text)
        return scenes(root)


def selftest():
    want = ["Tags: a version of Folders", "no decision was saved", "D-0007 The first version has no sharing", f"{SPEC} is a result on its own and no plan has passed", "'Weekly recipe' 2: an agreed step would be changed",
            "did not reach the person", "src/Search.tsx: outside the files this plan may touch", "not compared with what was agreed", "'Weekly recipe' 5: 'leaves the saved list' is not in any passing line", "The tools printed parts of the reply that did not arrive in it", "nobody approved it"]
    failed = [f"scene {i}: {answer!r}" for i, ((_, answer), mark) in enumerate(zip(play(), want), 1) if mark not in answer or "HELD BACK" in answer]
    for line in failed:
        print("FAIL:", line)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    for number, (does, answer) in enumerate(play(), 1):
        print(f"\n{number}. The assistant {does}.")
        for line in answer.splitlines():
            print(textwrap.fill(line, 100, initial_indent="   | ", subsequent_indent="   | "))
