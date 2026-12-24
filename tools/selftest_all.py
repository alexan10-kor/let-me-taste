#!/usr/bin/env python3
# input: folders holding scripts (default tools and hooks)
# output: selftest results; a table of pass / fail / none per script, exit 1 if any selftest fails
"""Run every script's --selftest in one go.

Every tool is expected to carry a `--selftest` that checks its core judgment on
synthetic input. This runner finds the scripts that mention `--selftest`, runs each,
and lists the ones without a selftest so they can be added. Run it before reporting
a task done.

Usage:
    python3 tools/selftest_all.py [DIR ...] [--strict] [--timeout 120]
    python3 tools/selftest_all.py --selftest

--strict also fails when a script has no selftest.
"""
import argparse
import os
import subprocess
import sys
import tempfile

EXT = {".py": [sys.executable], ".sh": ["sh"], ".js": ["node"], ".mjs": ["node"]}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
SELF = os.path.abspath(__file__)


def scripts(dirs):
    for base in dirs:
        for folder, subdirs, files in os.walk(base):
            subdirs[:] = sorted(d for d in subdirs if d not in SKIP_DIRS)
            for name in sorted(files):
                path = os.path.abspath(os.path.join(folder, name))
                if os.path.splitext(name)[1] in EXT and path != SELF:
                    yield path


def run_all(dirs, timeout):
    rows = []
    for path in scripts(dirs):
        with open(path, encoding="utf-8", errors="replace") as f:
            if "--selftest" not in f.read():
                rows.append((path, "none", ""))
                continue
        try:
            proc = subprocess.run(EXT[os.path.splitext(path)[1]] + [path, "--selftest"],
                                  capture_output=True, text=True, timeout=timeout)
            rows.append((path, "pass" if proc.returncode == 0 else "fail", (proc.stdout + proc.stderr).strip()))
        except subprocess.TimeoutExpired:
            rows.append((path, "fail", f"timed out after {timeout}s"))
    return rows


def selftest():
    failed = []
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "ok.py"), "w").write("import sys\nsys.exit(0 if '--selftest' in sys.argv else 2)\n")
        open(os.path.join(d, "bad.py"), "w").write("import sys\nif '--selftest' in sys.argv: sys.exit(1)\n")
        open(os.path.join(d, "plain.py"), "w").write("print('no test here')\n")
        got = {os.path.basename(p): s for p, s, _ in run_all([d], 30)}
        if got != {"ok.py": "pass", "bad.py": "fail", "plain.py": "none"}:
            failed.append(f"results: {got}")
    for f in failed:
        print("FAIL:", f)
    print("selftest:", "pass" if not failed else f"{len(failed)} failed")
    return 1 if failed else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dirs", nargs="*")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    dirs = a.dirs or [d for d in ("tools", "hooks") if os.path.isdir(d)]
    rows = run_all(dirs, a.timeout)
    print("| Script | Selftest |\n|---|---|")
    for path, status, _ in rows:
        print(f"| {os.path.relpath(path)} | {status} |")
    for path, status, output in rows:
        if status == "fail":
            print(f"\n--- {os.path.relpath(path)}\n" + "\n".join(output.splitlines()[-20:]))
    bad = [r for r in rows if r[1] == "fail" or (a.strict and r[1] == "none")]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
