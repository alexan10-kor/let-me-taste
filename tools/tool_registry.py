#!/usr/bin/env python3
# input: folders that hold scripts (.py .sh .js .ts .rb .pl .r .sql ...) and skills (SKILL.md)
# output: tool registry; TOOLS.md grouped by output kind, plus a count of tools with no declared output
"""Build a registry of small tools grouped by what they output.

A tool is a script or a skill that produces one kind of output on its own.
Each script declares, in its first 40 lines (with the comment sign of its language):

    # input: <what it reads>
    # output: <what it produces>

Each skill declares `output:` in its SKILL.md front matter (optional `input:`).
Four more lines are optional; pick.py reads them to find the tool for a message and check_result.py to run it:

    # when: <the situation that calls for it, in one sentence>
    # origin: <where the original is, when this is a copy or a link>
    # used_by: <the projects that use this file>
    # check: <arguments that check one result, {file} stands for it; exit code 0 means it passes>

One `# feature: {...}` line for each thing a tool can do is run by checks.py; what each of them makes is listed and found here too.

The registry lets an assistant find a tool by the output it needs before it
writes a new one. Tools with no declared output are listed separately and
counted, with the first line they say about themselves, because a tool nobody
can find by its output gets rewritten.

Usage:
    python3 tool_registry.py [DIR ...] [--out TOOLS.md] [--find WORD] [--strict]
    python3 tool_registry.py --selftest

A project that keeps its tools in its own way says so in workflow.json; every part is optional, and only the path may stand there as well:
  {"registry": {"path": "docs/tools.md", "folders": ["tools", "*/scripts", "~/.claude/skills"], "skip": ["*/archive/*"],
                "fields": {"input": "<your word>", "output": "<your word>", "closest": "<your word>", "none": "<your word>"},
                "not_tools": "<regex of a line in the head of a script that is no tool of its own>",
                "skills": {"files": "records/skills/*.md", "name": "<field>", "input": "<field>", "output": "<field>"}}}
The English words are always read. "skills" is for a project that keeps what its skills take and give in records of their own (see decision_notice.py
for how a field is named). DIR may be a file, a pattern, or start with "~".

Defaults: DIR = "folders", or tools .claude/hooks .claude/skills (those that exist).
The registry names the folders it was built from, so that tools_first.py can rebuild it when a tool was added, changed or removed.
Exit code: 0, or 1 with --strict when any tool has no declared output.
"""
import argparse
import fnmatch
import glob
import json
import os
import re
import sys
import tempfile

SCRIPT_EXT = (".py", ".sh", ".js", ".mjs", ".ts", ".rb", ".pl", ".r", ".R", ".sql", ".ps1")
HEAD_LINES = 40
SAYS = 200              # characters of what a tool says about itself
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
FIELD = re.compile(r"^\s*(?:#|//|--|\*|\"\"\"|''')?\s*(input|output)\s*:\s*(.+?)\s*$", re.I)
MORE = ("when", "origin", "used_by", "check")
MAKES = re.compile(r'^(?:#|//|--| ?\*)\s*feature\s*:.*?"makes"\s*:\s*"((?:[^"\\]|\\.)*)"', re.I)
MORE_FIELD = re.compile(r"^\s*(?:#|//|--|\*)\s*(" + "|".join(MORE) + r")\s*:\s*(.+?)\s*$", re.I)
DEFAULT_DIRS = ("tools", ".claude/hooks", ".claude/skills")
FOLDERS = re.compile(r"^Folders: (.+)$", re.M)


def settings():
    """The "registry" part of workflow.json as an object with at least the path of the registry."""
    path, own = os.environ.get("WORKFLOW_CONFIG") or os.path.join(os.environ.get("CLAUDE_PROJECT_DIR") or ".", "workflow.json"), {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            own = json.load(f).get("registry") or {}
    own = {"path": own} if isinstance(own, str) else own
    return {**own, "path": os.environ.get("TOOLS_REGISTRY") or own.get("path") or "TOOLS.md"}


def pick_on():
    """Does a reader choose the tools in this project (see pick.py)?"""
    import pick
    return bool(pick.options())


def field_names(own=None):
    """{word: "input" or "output"}: the English words and the project's own."""
    own = (settings() if own is None else own).get("fields") or {}
    return {"input": "input", "output": "output", **{word.lower(): name for name, word in own.items() if name in ("input", "output")}}


def expand(dirs):
    """The files and folders that are there: "~" and patterns filled in."""
    out = [p for d in dirs for p in (sorted(glob.glob(os.path.expanduser(d))) if glob.has_magic(d) else [os.path.expanduser(d)]) if os.path.exists(p)]
    return list(dict.fromkeys(out))


def short(path):
    """A path as the registry writes it: the home folder as "~"."""
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home + os.sep) else path


def field_pattern(names):
    return re.compile(FIELD.pattern.replace("input|output", "|".join(map(re.escape, names))), re.I)


def about(lines):
    """The first line a script says about itself, without its comment sign."""
    for line in lines:
        text = re.sub(r"^\s*(?:#(?!!)|//|--|/?\*+|\"\"\"|\'\'\')\s*", "", line).strip().strip("\"'")
        if text != line.strip() and re.search(r"\w{2}.*\s", text) and not text.startswith("-*-"):
            return text[:SAYS]
    return ""


def script_fields(path, conf=None):
    """Return {'input': ..., 'output': ...} from the head of a script, and in 'about' what it says about itself. None for one that is no tool of its own."""
    conf = settings() if conf is None else conf
    found, names = {}, field_names(conf)
    pattern = field_pattern(names)
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            head = [line for _, line in zip(range(HEAD_LINES), f)]
        if conf.get("not_tools") and any(re.search(conf["not_tools"], line) for line in head):
            return None
        for line in head:
            m = pattern.match(line)
            if MAKES.match(line):
                found["makes"] = "; ".join(filter(None, [found.get("makes"), MAKES.match(line).group(1)]))
            elif m:
                found.setdefault(names[m.group(1).lower()], m.group(2))
            elif MORE_FIELD.match(line):
                found.setdefault(MORE_FIELD.match(line).group(1).lower(), MORE_FIELD.match(line).group(2))
        closest = re.compile(r"^\s*(?:#|//|--|\*)\s*(?:closest|%s)\s*:" % re.escape(str((conf.get("fields") or {}).get("closest") or "closest")), re.I)
        found["about"] = about(line for line in head if not any(p.match(line) for p in (pattern, MORE_FIELD, closest, MAKES)))
    except OSError as e:
        print(f"WARN: cannot read {path}: {e}", file=sys.stderr)
    return found


def skill_fields(path):
    """Return name/description/input/output from SKILL.md front matter."""
    found = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    if not m:
        return found
    for line in m.group(1).splitlines():
        k, sep, v = line.partition(":")
        if sep and k.strip().lower() in ("name", "description", "input", "output", *MORE):
            found[k.strip().lower()] = v.strip()
    return found


def skill_records(conf):
    """{skill name: {"input", "output"}} from the records a project keeps about its skills."""
    own = conf.get("skills") or {}
    if not own.get("files"):
        return {}
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hooks"))
    import decision_notice as records
    found = [d for d in map(records.parse, sorted(glob.glob(own["files"]))) if d]

    def text(d, name):
        value = records.field(d, own[name]) if own.get(name) else ""
        return ", ".join(map(str, value)) if isinstance(value, list) else str(value or "")
    return {text(d, "name"): {"input": text(d, "input"), "output": text(d, "output")} for d in found}


def files(dirs, conf):
    """The path of every file in these folders, without what the project skips."""
    seen, skip = set(), conf.get("skip") or []
    for base in expand(dirs):
        if os.path.isfile(base):
            walk = [(os.path.dirname(base), [], [os.path.basename(base)])]
        else:
            walk = os.walk(base, followlinks=True)      # a skill may be a link to another repository
        for folder, subdirs, names in walk:
            subdirs[:] = sorted(d for d in subdirs if d not in SKIP_DIRS and os.path.realpath(os.path.join(folder, d)) not in seen
                                and not any(fnmatch.fnmatch(os.path.join(folder, d, ""), p) for p in skip))
            seen.update(os.path.realpath(os.path.join(folder, d)) for d in subdirs)
            for path in (os.path.join(folder, name) for name in sorted(names)):
                if os.path.realpath(path) not in seen and not any(fnmatch.fnmatch(path, p) for p in skip):
                    seen.add(os.path.realpath(path))
                    yield path


def collect(dirs, conf=None):
    conf = settings() if conf is None else conf
    tools, records = [], skill_records(conf)
    for path in files(dirs, conf):
        name = os.path.basename(path)
        if name == "SKILL.md":
            f, skill = skill_fields(path), os.path.basename(os.path.dirname(os.path.abspath(path)))      # a skill is called by its folder
            own = records.get(skill) or {}
            tools.append({"name": skill, "kind": "skill", "input": f.get("input") or own.get("input", ""), "output": f.get("output") or own.get("output", ""),
                          "about": f.get("description", "")[:SAYS], "path": short(path), **{k: f[k] for k in MORE if f.get(k)}})
        elif name.endswith(SCRIPT_EXT) and (f := script_fields(path, conf)) is not None:
            tools.append({"name": os.path.splitext(name)[0], "kind": "script",
                          "input": f.get("input", ""), "output": f.get("output", ""), "about": f.get("about", ""), "path": short(path), **{k: f[k] for k in (*MORE, "makes") if f.get(k)}})
    return tools


def render(tools, dirs=()):
    declared = [t for t in tools if t["output"]]
    missing = [t for t in tools if not t["output"]]
    out = ["# Tools", "",
           "Generated by `tool_registry.py`. Do not edit by hand. Find the output you need, then combine tools.", "",
           f"{len(tools)} tools - {len(missing)} with no declared output", ""]
    out += ["Folders: " + ", ".join(f"`{d}`" for d in dirs), ""] if dirs else []
    groups = {}
    for t in declared:
        groups.setdefault(re.split(r"[;,(]| [-\u2013\u2014] ", t["output"])[0].strip().lower(), []).append(t)
    for key in sorted(groups):
        out += [f"## {key}", "", "| Tool | Kind | Input | Output | Path |", "|---|---|---|---|---|"]
        for t in groups[key]:
            out.append(f"| {t['name']} | {t['kind']} | {t['input'] or '-'} | {t['output']}{' - ' + t['makes'].replace('|', '/') if t.get('makes') else ''} | `{t['path']}` |")
        out.append("")
    if missing:
        out += ["## No declared output", "", "| Tool | Kind | Says | Path |", "|---|---|---|---|"]
        out += [f"| {t['name']} | {t['kind']} | {t.get('about', '').replace('|', '/') or '-'} | `{t['path']}` |" for t in missing]
        out.append("")
    return "\n".join(out), len(missing)


def folders_of(registry):
    """The folders a registry text was built from; empty for one that does not say."""
    m = FOLDERS.search(registry)
    return re.findall(r"`([^`]+)`", m.group(1)) if m else []


def rebuild(path):
    """Build the registry at `path` again from the folders it names. True when it changed."""
    with open(path, encoding="utf-8") as f:
        old = f.read()
    dirs, here, home = folders_of(old), os.getcwd(), os.path.dirname(os.path.abspath(path))
    above = [home, *(home[:i] for i in range(len(home) - 1, 0, -1) if home[i] == os.sep)]
    # the paths count from the project, which is the folder of the registry or one above it
    os.chdir(next((a for a in above if any(not os.path.isabs(d) and os.path.exists(os.path.join(a, d)) for d in dirs)), home))
    try:
        new = render(collect(dirs), dirs)[0] + "\n" if dirs else old
    finally:
        os.chdir(here)
    if new != old:
        with open(path, "w", encoding="utf-8") as f:
            f.write(new)
    return new != old


def find(tools, word):
    w = word.lower()
    return [t for t in tools if w in " ".join([t["output"], t["input"], t["name"], t.get("about", ""), t.get("makes", "")]).lower()]


def selftest():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "tools"))
        os.makedirs(os.path.join(d, "skills", "scope"))
        open(os.path.join(d, "tools", "a.py"), "w").write("#!/usr/bin/env python3\n# input: csv file\n# output: summary table\n")
        open(os.path.join(d, "tools", "b.sh"), "w").write("#!/bin/sh\n# says hi | loudly\necho hi\n")
        open(os.path.join(d, "skills", "scope", "SKILL.md"), "w").write(
            "---\nname: scope\ndescription: narrow scope\noutput: agreed scope\n---\nbody\n")
        os.symlink(os.path.join(d, "skills"), os.path.join(d, "skills", "loop"))
        os.makedirs(os.path.join(d, "elsewhere", "linked"))
        tools = collect([os.path.join(d, "tools"), os.path.join(d, "skills")])
        open(os.path.join(d, "elsewhere", "linked", "SKILL.md"), "w").write("---\nname: linked\noutput: x\n---\n")
        os.symlink(os.path.join(d, "elsewhere", "linked"), os.path.join(d, "skills", "linked"))
        linked = [t["name"] for t in collect([os.path.join(d, "skills")])]
        text, missing = render(tools)
        open(os.path.join(d, "elsewhere", "f.py"), "w").write('# input: a page\n# output: faults\n# feature: {"name": "a", "makes": "links that lead nowhere"}\n# feature: {"name": "b", "makes": "empty | pages"}\n')
        able = collect([os.path.join(d, "elsewhere", "f.py")])
        checks = [
            ([t["name"] for t in find(able, "nowhere")] == ["f"] and "faults - links that lead nowhere; empty / pages |" in render(able)[0], "what each feature makes is listed and found"),
            (len(tools) == 3, "three tools found"),
            (missing == 1, "one tool without output"),
            ("## summary table" in text, "script grouped by output"),
            ("## agreed scope" in text, "skill grouped by output"),
            ("b | script" in text, "missing tool listed"),
            (sorted(set(linked)) == ["linked", "scope"], "a skill that is a link"),
            ([t["name"] for t in find(tools, "csv")] == ["a"], "find by input word"),
            (script_fields(os.path.join(d, "tools", "a.py"), {}).get("when") is None and "when" not in tools[0], "no situation said"),
            ("| b | script | says hi / loudly |" in text and [t["name"] for t in find(tools, "loudly")] == ["b"], "a tool without output is listed with what it says"),
        ]
        for name, text_ in (("tools/c.py", "# entrada: um texto\n# saida: mesa \u2014 de contas\n# when: a bill has to be split\n# check: --only {file}\n"), ("tools/old.py", "# moved to c.py\n"), ("tools/archive/d.py", "# output: x\n"),
                            ("records/1.md", '---\n{"called": "plain", "gives": ["agreed", "scope"]}\n---\n'), ("skills/plain/SKILL.md", "---\nname: plain\n---\n")):
            os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
            open(os.path.join(d, name), "w", encoding="utf-8").write(text_)
        own = {"fields": {"input": "entrada", "output": "saida"}, "skip": ["*/archive/*"], "not_tools": "^# moved to",
               "skills": {"files": os.path.join(d, "records", "*.md"), "name": "called", "output": "gives"}}
        mine = {t["name"]: t for t in collect([os.path.join(d, "too*"), os.path.join(d, "skills", "plain")], own)}
        checks += [(sorted(mine) == ["a", "b", "c", "plain"], "the project's own folders, without what it skips"), (mine.get("c", {}).get("input") == "um texto", "the project's own word for a field"),
                   ((mine.get("c", {}).get("when"), mine.get("c", {}).get("check"), mine.get("c", {}).get("about")) == ("a bill has to be split", "--only {file}", ""), "the situation and the check of a tool"),
                   ("## mesa\n" in render(mine.values())[0], "the kind of output ends at a dash"), (mine.get("plain", {}).get("output") == "agreed, scope", "what a record says about a skill"),
                   (short(os.path.join(os.path.expanduser("~"), "x")) == "~/x" and expand(["~/no such folder"]) == [], "the home folder")]
        registry = os.path.join(d, "TOOLS.md")
        with open(registry, "w") as f:
            f.write(render([], ["tools", "gone"])[0] + "\n")
        below = os.path.join(d, "docs", "list.md")
        os.makedirs(os.path.dirname(below))
        with open(below, "w") as f:
            f.write(render([], ["tools"])[0] + "\n")
        checks += [(rebuild(registry) and "a | script" in open(registry).read(), "rebuilt from the folders it names"),
                   (not rebuild(registry), "nothing to rebuild the second time"),
                   (rebuild(below) and "a | script" in open(below).read(), "a registry in a folder of its own"),
                   (folders_of("# Tools") == [], "a registry that names no folders is left alone")]
    failed = [msg for ok, msg in checks if not ok]
    for msg in failed:
        print("FAIL:", msg)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dirs", nargs="*")
    ap.add_argument("--out")
    ap.add_argument("--find")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    conf = settings()
    dirs, a.out = a.dirs or conf.get("folders") or [d for d in DEFAULT_DIRS if os.path.exists(d)], a.out or conf["path"]
    if not dirs:
        print("No folders to scan. Pass folders as arguments.", file=sys.stderr)
        return 1
    tools = collect(dirs)
    if a.find:
        for t in find(tools, a.find):
            print(f"{t['name']}\t{t['kind']}\t{t['input'] or '-'} -> {t['output'] or '(none)'}\t{t['path']}")
        return 0
    text, missing = render(tools, dirs)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    print(f"{a.out}: {len(tools)} tools, {missing} with no declared output")
    return 1 if (a.strict and missing) else 0


if __name__ == "__main__":
    sys.exit(main())
