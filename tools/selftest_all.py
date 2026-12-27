#!/usr/bin/env python3
# input: folders holding scripts (default tools and hooks)
# output: selftest results; a table of pass / fail / none per script, exit 1 if any selftest fails
"""Run every script's --selftest in one go.

Every tool is expected to carry a `--selftest` that checks its core judgment on
synthetic input. This runner finds the scripts that mention `--selftest`, runs each,
and lists the ones without a selftest so they can be added. Run it before reporting
a task done.

Usage:
    python3 tools/selftest_all.py [DIR ...] [--strict] [--timeout 120] [--brief]
    python3 tools/selftest_all.py --selftest

--strict also fails when a script has no selftest. --brief prints only what did not pass, and the totals.
DIR may be a file. The folders and what to skip come from "registry" in workflow.json (see tool_registry.py) when it is there. A project that
has its own way of writing tests says so next to it: {"selftests": {"flag": "--check-self", "beside": "_test"}}. "flag" is looked for besides
--selftest; a script tested by a file next to it (report.py by report_test.py) counts as tested by that file.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tool_registry  # noqa: E402

EXT = {".py": [sys.executable], ".sh": ["sh"], ".js": ["node"], ".mjs": ["node"]}
SELF = os.path.abspath(__file__)
AT_ONCE = 4             # selftests that run side by side


def settings():
    path, own = os.environ.get("WORKFLOW_CONFIG") or os.path.join(os.environ.get("CLAUDE_PROJECT_DIR") or ".", "workflow.json"), {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            own = json.load(f).get("selftests") or {}
    return {**tool_registry.settings(), **own}


def scripts(dirs, conf):
    return [p for p in map(os.path.abspath, tool_registry.files(dirs, conf)) if os.path.splitext(p)[1] in EXT and p != SELF]


def how(path, conf):
    """("run", arguments) | ("beside", None) when a file next to it tests it | ("none", None) | ("not a tool", None)"""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    (stem, ext), mark = os.path.splitext(path), conf.get("beside")
    if mark and stem.endswith(mark) and os.path.isfile(stem[:-len(mark)] + ext):
        return "run", []
    if conf.get("not_tools") and re.search(conf["not_tools"], "\n".join(text.splitlines()[:tool_registry.HEAD_LINES]), re.M):
        return "not a tool", None
    flag = next((x for x in ("--selftest", conf.get("flag")) if x and x in text), None)
    if flag:
        return "run", [flag]
    return ("beside" if mark and os.path.isfile(stem + mark + ".py") else "none"), None


def run_all(dirs, timeout, conf=None):
    """[(path, "pass" | "fail" | "beside" | "none", output, seconds)]"""
    conf = conf or {}

    def one(path):
        kind, args = how(path, conf)
        if args is None:
            return path, kind, "", 0.0
        start = time.time()
        try:
            proc = subprocess.run(EXT[os.path.splitext(path)[1]] + [path, *args], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
            return path, "pass" if proc.returncode == 0 else "fail", (proc.stdout + proc.stderr).strip(), time.time() - start
        except subprocess.TimeoutExpired:
            return path, "fail", f"timed out after {timeout}s", time.time() - start
    with ThreadPoolExecutor(AT_ONCE) as pool:
        return [row for row in pool.map(one, scripts(dirs, conf)) if row[1] != "not a tool"]


def called(path):
    rel = os.path.relpath(path)
    return tool_registry.short(path) if rel.startswith("..") else rel


def selftest():
    failed = []
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "ok.py"), "w").write("import sys\nsys.exit(0 if '--selftest' in sys.argv else 2)\n")
        open(os.path.join(d, "bad.py"), "w").write("import sys\nif '--selftest' in sys.argv: sys.exit(1)\n")
        open(os.path.join(d, "plain.py"), "w").write("print('no test here')\n")
        got = {os.path.basename(p): s for p, s, *_ in run_all([d], 30)}
        if got != {"ok.py": "pass", "bad.py": "fail", "plain.py": "none"}:
            failed.append(f"results: {got}")
        for name, text in (("own.py", "import sys\nsys.exit(0 if sys.argv[1:] == ['--check-self'] else 2)\n"), ("sums.py", "print('adds up')\n"),
                           ("sums_test.py", "import sys\nsys.exit(len(sys.argv) - 1)\n"), ("old.py", "# replaced by: own.py\nimport sys\nsys.exit('--selftest' in sys.argv)\n"), ("skipped.py", "")):
            open(os.path.join(d, name), "w").write(text)
        conf = {"flag": "--check-self", "beside": "_test", "not_tools": "^# replaced by:", "skip": ["*/skipped.py", "*/bad.py"]}
        got = {os.path.basename(p): s for p, s, *_ in run_all([d, os.path.join(d, "own.py")], 30, conf)}
        if got != {"ok.py": "pass", "plain.py": "none", "own.py": "pass", "sums.py": "beside", "sums_test.py": "pass"}:
            failed.append(f"the project's own way: {got}")
    for f in failed:
        print("FAIL:", f)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dirs", nargs="*")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--brief", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    conf = settings()
    dirs = a.dirs or conf.get("folders") or [d for d in ("tools", "hooks") if os.path.isdir(d)]
    rows = run_all(dirs, a.timeout, conf)
    print("| Script | Selftest | Seconds |\n|---|---|---|")
    for path, status, _, seconds in rows:
        if not a.brief or status in ("fail", "none"):
            print(f"| {called(path)} | {status} | {seconds:.1f} |")
    for path, status, output, _ in rows:
        if status == "fail":
            print(f"\n--- {called(path)}\n" + "\n".join(output.splitlines()[-20:]))
    print("\n" + ", ".join(f"{sum(r[1] == s for r in rows)} {s}" for s in ("pass", "fail", "beside", "none")))
    bad = [r for r in rows if r[1] == "fail" or (a.strict and r[1] == "none")]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
