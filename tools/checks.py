#!/usr/bin/env python3
# input: the files of a result, the "feature:" lines in the heads of the project's tools, "checks" in workflow.json
# output: which checks a file did not pass as it is now, after running them; the command that hands it over, held until they passed; faults in what a tool says about itself; decisions tied to a file; the problem a session settled
# closest: selftest_all, it runs the tests of the tools themselves and this runs the tools on a result
"""Nobody has to remember a check. A program finds the checks that take a file, runs them, and keeps what they said together with what the file held.

A tool says what it does in lines that are run, not only read. One line for each thing it can do, in its first 40 lines:
  # feature: {"name": "flow", "takes": "web page", "makes": "sentences that do not follow the one before", "files": "site/.*html$", "check": true, "run": "python3 {tool} flow {file}"}
  name, takes, makes   takes uses the words of the "makes" it comes from, so that one tool leads to the next
  files                regex of the paths it takes. With "check": true it has to pass on every file it matches before that file is handed over
  run                  {tool} {file} {root}, {tmp} an empty folder, {url} the address of the file on a server that lives as long as the run. "&&" joins steps
  parts                a list: the run is done once for each with {part} in its place, several at once, and all have to pass. For a check that takes minutes
  passed               regex its output has to match as well; without it exit code 0 is enough
  with                 globs from the project's root: other files the answer depends on. When one changes, the check runs again
  reads                "37 of 60": a model reads the text, and how many known faults it found when it was tried. Said next to its result: a pass is no proof
What is not in such a line cannot be run from here, and a feature the code has and no line names is a fault.

    python3 checks.py FILE...                    run what did not pass on these files as they are now
    python3 checks.py --waiting FILE...          only say what did not
    python3 checks.py --for FILE...              every feature that takes the file, and what it makes; none: a tool is missing
    python3 checks.py --guard PATH... -- CMD...  run CMD only when everything in these files and folders passed; for a deploy by hand or in CI
    python3 checks.py --leave CHECK FILE --said "<the person's words>"     do without this check for what the file holds now
    python3 checks.py --settle problem.json --said "<the person's words>"  the problem and the outcome this session works on (direction_compare.py, stage define)
    python3 checks.py --faults [TOOL...]         what is wrong with what tools say about themselves
    python3 checks.py --selftest
In workflow.json: {"checks": {"record": ".claude/logs/checks.json", "seconds": 180, "features": [{"tool": "<path>", ...}], "forms": ["table"], "ties": {"<glob>": [{"id", "says"}]},
"results": "<word>", "problem": true, "same": "<words>", "at_once": 4, "handover_seconds": 300}}. "features" is for tools whose head is not yours to change. "ties" may name a JSON file.
"handover_seconds" has to stay well under the timeout your settings give the hook: a hook that is cut off lets the work through.
planning_gate.py runs the checks before a commit, a deploy or a file that is sent, and holds the edits that need a settled problem.
Exit code: 0, 1 when something did not pass or is missing, 2 when the call is wrong.
"""
import ast
import concurrent.futures
import contextlib
import datetime
import difflib
import fnmatch
import functools
import glob
import hashlib
import http.server
import io
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tool_registry  # noqa: E402

LINE = re.compile(r"^(?:#|//|--| ?\*)\s*feature\s*:\s*(\{.*\})\s*$")
OPTIONS = re.compile(r"^\s*(?:#|//|--|\*)\s*options\s*:\s*(.+)$", re.M)       # options that only change how a feature runs
FORMS = {"table", "list", "report", "file", "files", "result", "results", "output", "document", "json", "text", "data", "image"}
SECONDS, AT_ONCE, SAYS = 180, 4, 1500
ALWAYS = {"--selftest", "--help"}


def nfc(text):
    return unicodedata.normalize("NFC", text)


def root():
    return os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())


def settings():
    path = os.environ.get("WORKFLOW_CONFIG") or os.path.join(root(), "workflow.json")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f).get("checks") or {}


def full(path):
    return os.path.join(root(), os.path.expanduser(path))


def short(path):
    """How a file is named in the record: from the root, or in full when it is outside."""
    real = os.path.realpath(full(path))
    return nfc(os.path.relpath(real, root()) if real.startswith(root() + os.sep) else real)


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def head(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return [line for _, line in zip(range(tool_registry.HEAD_LINES), f)]


def declared(path):
    """(features in the head of one tool, lines that cannot be read)"""
    good, bad = [], []
    for line in head(path):
        m = LINE.match(line)
        if m:
            try:
                good.append({**json.loads(m.group(1)), "tool": path})
            except ValueError as e:
                bad.append(f"a feature line is not valid JSON ({e})")
    return good, bad


def tool_files():
    here, own = os.getcwd(), tool_registry.settings()
    os.chdir(root())                     # the folders in the settings count from the root
    try:
        return list(dict.fromkeys(full(t["path"]) for t in tool_registry.collect(own.get("folders") or tool_registry.DEFAULT_DIRS, own) if t["kind"] == "script"))
    finally:
        os.chdir(here)


def features(conf):
    found = [f for p in tool_files() if os.path.isfile(p) for f in declared(p)[0]]
    return [f for f in found + [{**f, "tool": full(f["tool"])} for f in conf.get("features") or []] if f.get("run") and f.get("name")]


def name_of(f):
    return nfc(f"{os.path.splitext(os.path.basename(f['tool']))[0]} {f['name']}")


def taking(path, known, checks=True):
    return [f for f in known if f.get("files") and (f.get("check") or not checks) and re.search(nfc(f["files"]), short(path))]


def digest(*parts):
    h = hashlib.sha256()
    for p in parts:
        h.update(p if isinstance(p, bytes) else p.encode())
        h.update(b"\0")
    return h.hexdigest()


def content(path):
    with open(path, "rb") as f:
        return f.read()


def state(path, f):
    """What an answer holds for: the file, the other files it depends on, the tool and how it is called."""
    others = sorted({p for g in f.get("with") or [] for p in glob.glob(full(g), recursive=True) if os.path.isfile(p)})
    called = json.dumps({k: v for k, v in f.items() if k != "tool"}, sort_keys=True)
    return digest(content(full(path)), *(x for p in others for x in (short(p), content(p))), content(f["tool"]) if os.path.isfile(f["tool"]) else "gone", called)


def record_path(conf):
    return full(conf.get("record") or ".claude/logs/checks.json")


def record(conf):
    try:
        with open(record_path(conf), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(conf, rows):
    """Two sessions may write at once: read again under a lock, then replace the file as a whole."""
    import fcntl
    path = record_path(conf)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        kept = record(conf)
        for file, check, row in rows:
            kept.setdefault(file, {})[check] = row
        with open(path + ".new", "w", encoding="utf-8") as f:
            json.dump(kept, f, ensure_ascii=False, indent=1)
        os.replace(path + ".new", path)


def waiting(paths, conf, known=None):
    """[(file, feature)]: checks without a pass for what the file holds now."""
    known, kept, out = features(conf) if known is None else known, record(conf), []
    for p in dict.fromkeys(map(short, paths)):
        for f in taking(p, known) if os.path.isfile(full(p)) else ():
            row = kept.get(p, {}).get(name_of(f)) or {}
            if row.get("state") != state(p, f) or not (row.get("passed") or row.get("left")):
                out.append((p, f))
    return out


@contextlib.contextmanager
def served(path):
    """The address of a file, on a server that stops with the check."""
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=os.path.dirname(path))) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/{quote(os.path.basename(path))}"
        finally:
            server.shutdown()


RUNNING, STARTING, STOPPED = set(), threading.RLock(), threading.Event()          # the commands that run now, one start at a time, nothing starts any more


def end_all(pid):
    """End a command and all it started, also what runs in a group of its own, as a server does. Each is held still first, so that
    none starts another while they are looked up. Out of reach: one in a group of its own whose starter has ended already."""
    found, new = set(), {pid}
    while new:
        for p in new:
            with contextlib.suppress(OSError):
                os.kill(p, signal.SIGSTOP)
        found |= new
        listed = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,pgid="], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.split(b"\n")
        rows = [tuple(map(int, line.split())) for line in listed if line.strip()]
        new = {p for p, parent, group in rows if parent in found or group == pid} - found
    for p in found:
        with contextlib.suppress(OSError):
            os.kill(p, signal.SIGKILL)


@contextlib.contextmanager
def ending_with_us():
    """While checks run, a signal that ends this program ends first what they started. A signal somebody set aside stays as it is."""
    def stop(number, _):
        with STARTING:
            STOPPED.set()
        for pid in list(RUNNING):
            end_all(pid)
        signal.signal(number, signal.SIG_DFL)
        os.kill(os.getpid(), number)
    here = threading.current_thread() is threading.main_thread()
    old = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)} if here else {}
    old = {s: how for s, how in old.items() if how in (signal.SIG_DFL, signal.default_int_handler)}
    for s in old:
        signal.signal(s, stop)
    try:
        yield
    finally:
        for s, how in old.items():
            signal.signal(s, how)


def call(command, seconds):
    """(did it end well, what it printed). What it started ends with it when it takes too long."""
    late = f"it did not end in {max(seconds, 0):.0f} seconds"
    with STARTING:
        if STOPPED.is_set():
            return False, late
        try:
            p = subprocess.Popen(command, cwd=root(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as e:
            return False, f"could not run: {e}"
        RUNNING.add(p.pid)
    try:
        out, _ = p.communicate(timeout=max(seconds, 0))
        return p.returncode == 0, out.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        end_all(p.pid)
        p.communicate()
        return False, late
    finally:
        RUNNING.discard(p.pid)


LATE = re.compile(r"^it did not end in \d+ seconds$", re.M)


def both_ends(text):
    """What is kept of a long answer. Some tools name the fault first and the sum last, so neither end may go."""
    return text if len(text) <= SAYS else f"{text[:SAYS // 2]}\n...\n{text[-SAYS // 2:]}"


def run_part(path, f, part, seconds, until):
    said, good = "", True
    with tempfile.TemporaryDirectory() as tmp, (served(full(path)) if "{url}" in f["run"] else contextlib.nullcontext("")) as url:
        places = {"{tool}": f["tool"], "{file}": full(path), "{root}": root(), "{tmp}": tmp, "{url}": url, "{part}": part}
        for step in f["run"].split("&&"):
            good, text = call([functools.reduce(lambda w, k: w.replace(k, places[k]), places, word) for word in shlex.split(step)], min(seconds, until - time.time()))
            said += text
            if not good:
                break
    return good and bool(re.search(f.get("passed") or "", said)), said


def run_one(path, f, before, conf, pool, until, shared):
    """The row for the record. The file is read before and after: an answer about something that changed meanwhile counts for nothing.
    A command that names neither the file nor its address looks at the whole project, so one run answers for every file."""
    def start():
        return [pool.submit(run_part, path, f, str(part), conf.get("seconds", SECONDS), until) for part in f.get("parts") or [""]]
    waits = start() if re.search(r"\{(file|url)\}", f["run"]) else shared.get(name_of(f)) or shared.setdefault(name_of(f), start())

    def row():
        got = [w.result() for w in waits]
        good, said = all(g for g, _ in got), "\n".join(both_ends(s.strip()) for g, s in got if not g or len(got) == 1)
        if state(path, f) != before:
            good, said = False, said + "\nit changed while it was checked"
        return {"state": before, "passed": good, "said": said.strip(), "at": now()}
    return row


def run(paths, conf, within=float("inf")):
    """Run what waits. [(file, feature, row)]. What is not done `within` so many seconds did not pass."""
    wait, until = waiting(paths, conf), time.time() + within
    with ending_with_us(), concurrent.futures.ThreadPoolExecutor(conf.get("at_once", AT_ONCE)) as pool:
        held, shared = [state(p, f) for p, f in wait], {}
        rows = [r() for r in [run_one(p, f, s, conf, pool, until, shared) for (p, f), s in zip(wait, held)]]
    kept = record(conf)
    for i, (p, f) in enumerate(wait):          # a run that was cut off says less than the fault an earlier run found in the same content
        before = kept.get(p, {}).get(name_of(f)) or {}
        if LATE.search(rows[i]["said"]) and before.get("state") == rows[i]["state"] and not LATE.search(before.get("said", "")):
            rows[i] = before
    if rows:
        save(conf, [(p, name_of(f), r) for (p, f), r in zip(wait, rows)])
    return [(p, f, r) for (p, f), r in zip(wait, rows)]


def no_check(paths, conf):
    """Files that no check takes: nothing would notice a fault in them."""
    known = features(conf)
    return [p for p in dict.fromkeys(map(short, paths)) if not taking(p, known)]


def told(rows):
    out = []
    for p, f, r in rows:
        line = f"{'pass' if r['passed'] else 'FAIL'}  {p}  {name_of(f)}: {f.get('makes', '')}"
        line += f" (a model reads this; it found {f['reads']} known faults)" if f.get("reads") else ""
        out.append(line if r["passed"] else line + "\n" + r["said"])
    return "\n".join(out)


def ties(path, conf):
    """Decisions that hold for a file, whatever any model thinks of them."""
    given = conf.get("ties") or {}
    if isinstance(given, str):
        try:
            with open(full(given), encoding="utf-8") as f:
                given = json.load(f)
        except (OSError, ValueError) as e:
            return [{"id": "ties", "says": f"{conf['ties']} cannot be read ({e}), so no decision shows up"}]
    names = {short(path), nfc(os.path.realpath(full(path)))}
    found = [d for g, ds in given.items() for d in ds if any(fnmatch.fnmatch(n, nfc(os.path.expanduser(g))) for n in names)]
    return list({d["id"]: d for d in found}.values())


def in_code(path):
    """What can be asked of a tool according to its code: subcommands and options."""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    if not path.endswith(".py"):
        return set(re.findall(r"""["'](--[^\W\d][\w-]*)["']""", text))
    try:
        calls = [n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
    except SyntaxError:
        return set()
    return {a.value for n in calls if n.func.attr in ("add_parser", "add_argument") for a in n.args[:2]
            if isinstance(a, ast.Constant) and isinstance(a.value, str) and (n.func.attr == "add_parser" or a.value.startswith("--"))}


def faults(path, conf):
    """What is wrong with what a tool says about itself. What it says in words can still be untrue; running it shows that."""
    good, out = declared(path)
    if not good and not out:
        return ["no feature line: say what it takes, what it makes and how it is run"]
    forms = FORMS | {w.lower() for w in conf.get("forms") or []}
    for f in good:
        out += [f"{f.get('name') or 'a feature'}: no \"{k}\"" for k in ("name", "takes", "makes", "run") if not f.get(k)]
        words = re.findall(r"\w+", str(f.get("makes", "")).lower())
        if words and all(w in forms for w in words):
            out.append(f"{f.get('name')}: \"{f['makes']}\" names a form. Say what one knows or has afterwards")
        if f.get("check") and not f.get("files"):
            out.append(f"{f.get('name')}: a check without \"files\" never runs")
    named = " ".join([json.dumps(good, ensure_ascii=False), *OPTIONS.findall("".join(head(path)))])
    out += [f"the code has {x} and no feature or options line names it" for x in sorted(in_code(path) - ALWAYS) if not re.search(rf"(?<![\w-]){re.escape(x)}(?![\w-])", named)]
    return out


def unlinked(known):
    """takes that no feature makes, next to the closest one that is made: two names for one thing break the chain."""
    made = {f["makes"] for f in known if f.get("makes")}
    near = {t: difflib.get_close_matches(t, made, 1, 0.75) for t in sorted({f["takes"] for f in known if f.get("takes")} - made)}
    return [(t, n[0]) for t, n in near.items() if n]


def settle(path, said):
    """The problem a session works on. direction_compare.py says whether it is complete; the person's words say that it is theirs."""
    with open(path, encoding="utf-8") as f:
        p = json.load(f)
    if p.get("stage") != "define":
        return 1, "not settled: the stage of this file is not define"
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "direction_compare.py"), path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = r.stdout.decode("utf-8", "replace")
    if r.returncode or not re.search(r"\b0 problems", out) or not p.get("problem") or not (p.get("outcome") or {}).get("change"):
        return 1, "not settled: " + out.strip()[-SAYS:]
    return 0, f"Settled problem: {p['problem']}\nOutcome: {p['outcome']['change']}\nThe person: {said}"


def every(paths):
    return [q for p in paths for q in ([os.path.join(d, n) for d, _, ns in os.walk(full(p)) for n in ns] if os.path.isdir(full(p)) else [p])]


def main(argv):
    conf, said = settings(), None
    if argv == ["--selftest"]:
        return selftest()
    if "--said" in argv[:-1] and "--" not in argv:
        i = argv.index("--said")
        said, argv = argv[i + 1], argv[:i] + argv[i + 2:]
    what = argv[0] if argv and argv[0].startswith("--") else ""
    rest = argv[1:] if what else argv
    if what == "--faults":
        found = [(p, x) for p in rest or tool_files() for x in faults(full(p), conf)]
        print("\n".join([f"{short(p)}: {x}" for p, x in found] + [f"\"{a}\" is taken and \"{b}\" is made: one name for both?" for a, b in unlinked(features(conf))] + [f"{len(found)} faults"]))
        return int(bool(found))
    if not rest or what not in ("", "--waiting", "--for", "--guard", "--leave", "--settle"):
        print(__doc__)
        return 2
    if what == "--for":
        known = features(conf)
        found = [(p, f) for p in rest for f in taking(p, known, checks=False)]
        print("\n".join(f"{short(p)}  {'check' if f.get('check') else 'tool'}  {name_of(f)} -> {f.get('makes', '')}" for p, f in found) or "nothing takes this: a tool is missing")
        return int(not found)
    if what == "--settle":
        code, text = settle(rest[0], said) if said else (2, "whose words settle it? --said \"<the person's words>\"")
        print(text)
        return code
    if what == "--leave":
        hit = [f for f in taking(rest[1], features(conf)) if name_of(f) == nfc(rest[0])] if len(rest) == 2 and said else []
        if not hit:
            print("--leave \"<tool feature>\" FILE --said \"<the person's words>\", with a check that takes this file")
            return 2
        save(conf, [(short(rest[1]), name_of(hit[0]), {"state": state(rest[1], hit[0]), "passed": False, "left": said, "at": now()})])
        print(f"left out for what {short(rest[1])} holds now: {name_of(hit[0])}")
        return 0
    command = []
    if what == "--guard":
        if "--" not in rest[1:-1]:
            print("--guard PATH... -- COMMAND...")
            return 2
        i, known = rest.index("--"), features(conf)
        rest, command = every(rest[:i]), rest[i + 1:]
        gone = [p for p in rest if not os.path.isfile(full(p))]
        if gone or not any(taking(p, known) for p in rest):
            print(f"not handed over: {', '.join(gone) + ' is not there' if gone else 'no check takes any of these files, so nothing would be checked'}")
            return 1
    if what == "--waiting":
        wait = waiting(rest, conf)
        print("\n".join([f"{p}  {name_of(f)}" for p, f in wait] + [f"{len(wait)} waiting"]))
        return int(bool(wait))
    rows = run(rest, conf)
    bare = [] if command else no_check(rest, conf)
    failed = sum(not r["passed"] for *_, r in rows)
    print("\n".join(x for x in (told(rows), *(f"no check takes {p}: nothing would notice a fault in it" for p in bare), f"{failed} failed, {len(rows)} run") if x), flush=True)
    return 1 if failed else subprocess.run(command).returncode if command else 0


def selftest():
    keys = ("CLAUDE_PROJECT_DIR", "WORKFLOW_CONFIG", "TOOLS_REGISTRY")
    old = {k: os.environ.pop(k, None) for k in keys}
    with tempfile.TemporaryDirectory() as d:
        def put(name, text):
            os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
            with open(os.path.join(d, name), "w") as f:
                f.write(text)

        def ask(*argv):
            with contextlib.redirect_stdout(io.StringIO()) as s:
                code = main(list(argv))
            return code, s.getvalue()

        def says(**fields):
            return "# feature: " + json.dumps({**feature, **fields}) + "\n"
        feature = {"name": "grey", "takes": "letter", "makes": "words that are not grey", "files": r"letters/.*\.txt$", "check": True, "run": "python3 {tool} {file}", "with": ["colours.txt"]}
        count, sent = os.path.join(d, "count"), os.path.join(d, "sent")
        body = f"import sys\nopen({count!r}, 'a').write('x')\nsys.exit('white' in open(sys.argv[1]).read())\n"
        put("tools/grey.py", says() + body)
        put("letters/a.txt", "white")
        put("colours.txt", "1")
        put("workflow.json", json.dumps({"checks": {"ties": {"letters/*": [{"id": "D-1", "says": "grey only"}]}}}))
        os.environ["CLAUDE_PROJECT_DIR"] = d
        a, guard = "letters/a.txt", ("--guard", "letters", "--", "touch", sent)
        try:
            out = [("never checked", ask("--waiting", a)[0], 1), ("a fault", ask(a)[0], 1), ("still waits after it failed", ask("--waiting", a)[0], 1),
                   ("held", (ask(*guard)[0], os.path.exists(sent)), (1, False))]
            put(a, "grey")
            out += [("passes", ask(a)[0], 0), ("handed over", (ask(*guard)[0], os.path.exists(sent)), (0, True))]
            runs = len(content(count))
            out += [("not run again for the same content", (ask(a)[0], len(content(count))), (0, runs))]
            put(a, "grey again")
            out += [("changed after the check", ask("--waiting", a)[0], 1)]
            put(a, "grey")
            out += [("changed back: the answer still holds", ask("--waiting", a)[0], 0)]
            put("colours.txt", "2")
            out += [("something it depends on changed", ask("--waiting", a)[0], 1), ("again", ask(a)[0], 0)]
            put("tools/grey.py", says() + "# better\n" + body)
            out += [("the check changed", ask("--waiting", a)[0], 1), ("and again", ask(a)[0], 0)]
            put("tools/blue.py", says(name="blue", makes="blue words", passed="fine") + "print('no')\n")
            out += [("a new tool is a new check, and nobody wrote it anywhere", ask("--waiting", a)[1].splitlines()[0], f"{a}  blue blue"), ("exit 0 without the words it has to print", ask(a)[0], 1),
                    ("left out without the person's words", ask("--leave", "blue blue", a)[0], 2), ("left out", ask("--leave", "blue blue", a, "--said", "skip blue")[0], 0),
                    ("and then nothing waits", ask("--waiting", a)[0], 0)]
            put(a, "grey, later")
            out += [("only for what it held", "blue" in ask("--waiting", a)[1], True)]
            os.remove(os.path.join(d, "tools", "blue.py"))
            put("tools/late.py", says(name="late") + "import sys\nopen(sys.argv[1], 'a').write('.')\n")
            out += [("a file that changes while it is checked", "it changed while" in ask(a)[1], True)]
            put("tools/late.py", says(name="late", run="python3 {tool} {url}", passed="grey") + "import sys, urllib.request\nprint(urllib.request.urlopen(sys.argv[1]).read())\n")
            out += [("a check that needs an address", ask(a)[0], 0),
                    ("no check", ("nothing would notice" in ask("colours.txt")[1], ask("--guard", "colours.txt", "--", "true")[0], ask("--for", "colours.txt")[0]), (True, 1, 1)),
                    ("what takes a file", "grey grey -> words that are not grey" in ask("--for", a)[1], True),
                    ("a decision tied to it", [x["id"] for x in ties(os.path.join(d, a), settings())], ["D-1"]), ("and to no other", ties("colours.txt", settings()), [])]
            put("tools/late.py", says(name="late", run="python3 {tool} {part}", parts=["1", "2"]) + "import sys\nsys.exit(sys.argv[1] == '2' and 'part two')\n")
            out += [("one part of a check fails", "part two" in ask(a)[1], True)]
            put("tools/late.py", says(name="late", run="python3 {tool}") + "print('x' * 2000 + ' the end')\nopen('whole.txt', 'a').write('.')\nimport sys\nsys.exit('the fault' if 0 else 1)\n")
            put("letters/b.txt", "grey")
            both = [r["said"] for _, f, r in run([a, "letters/b.txt"], settings()) if f["name"] == "late"]
            out += [("a check of the whole project runs once for all files", (len(both), len(content(os.path.join(d, "whole.txt")))), (2, 1)),
                    ("both ends of a long answer are kept", [s.startswith("xxx") and s.endswith("the end") and len(s) < 1600 for s in both], [True, True])]
            os.remove(os.path.join(d, "letters", "b.txt"))
            child = os.path.join(d, "child")          # written by what the check started: one in its group of programs, one in a group apart, as a server is
            put("tools/late.py", says(name="late", run="python3 {tool} {file} " + child) + "import subprocess, sys, time\nfor apart in (False, True):\n"
                "    subprocess.Popen(['sh', '-c', 'sleep 3; touch ' + sys.argv[2] + str(apart)], start_new_session=apart)\nopen(sys.argv[2] + 'started', 'w')\ntime.sleep(9)\n")
            slow = [r["said"] for _, _, r in run([a], settings(), 1)]
            os.remove(child + "started")
            stopped, until = subprocess.Popen([sys.executable, os.path.abspath(__file__), a], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL), time.time() + 20
            while not os.path.exists(child + "started") and time.time() < until:
                time.sleep(0.05)
            stopped.terminate()
            code = stopped.wait(20)
            time.sleep(3.5)
            out += [("a check that takes too long did not pass", (slow, ask("--waiting", a)[0]), (["it did not end in 1 seconds"], 1)),
                    ("nothing that a check started goes on, neither when it takes too long nor when it is stopped", (code, glob.glob(child + "*e")), (-signal.SIGTERM, []))]
            put("tools/late.py", says(name="late") + "import os, sys, time\ntime.sleep(3 if os.path.exists('slow') else 0)\nsys.exit('the real fault')\n")
            first = [r["said"] for _, _, r in run([a], settings())]
            put("slow", "")
            out += [("a run that is cut off keeps the fault found before", (first, [r["said"] for _, _, r in run([a], settings(), 1)]), (["the real fault"], ["the real fault"]))]
            put(a, "grey, and new")
            out += [("but not for new content", "did not end in" in " ".join(r["said"] for _, _, r in run([a], settings(), 1)), True)]
            put(a, "grey")
            put("tools/late.py", "\"\"\"How to write one:\n\n  " + says(name="shown") + "\"\"\"\n")
            put("tools/late.js", "/**\n * feature: " + json.dumps({**feature, "name": "starred"}) + "\n */\n")
            names = [f["name"] for f in features(settings())]
            out += [("an example that is set in is no check, a line in a comment block is one", ("shown" in names, "starred" in names), (False, True))]
            os.remove(os.path.join(d, "tools", "late.js"))
            put("tools/late.py", "print(1)\n")
            put("tools/form.py", says(name="count", makes="result table", run="python3 {tool} count") + "# options: --fast\nimport argparse\np = argparse.ArgumentParser()\ns = p.add_subparsers()\n"
                "s.add_parser('count').add_argument('--fast')\ns.add_parser('flow')\np.add_argument('--selftest')\n")
            put("tools/bad.py", "# feature: {\"name\": }\n")
            found = ask("--faults")[1]
            out += [("what tools do not say", [x in found for x in ("late.py: no feature line", "names a form", "the code has flow", "bad.py: a feature line is not valid", "the code has --fast", "--selftest", "grey.py")], [True] * 4 + [False] * 3)]
            whole = {"stage": "define", "problem": "letters are white", "who": "the post office", "given": "\"make them grey\"", "outside": [{"what": "envelopes", "why": "nobody sees them"}], "outcome": {
                "change": "people keep the letters", "seen_by": "kept letters", "today": "unknown", "enough": "one in two", "other_way": "better paper", "by": "\"make them grey\""}}
            put("p.json", json.dumps(whole))
            put("q.json", json.dumps({"stage": "define", "problem": "letters are white"}))
            p, q = os.path.join(d, "p.json"), os.path.join(d, "q.json")
            out += [("a problem with its outcome", ask("--settle", p, "--said", "make them grey"), (0, "Settled problem: letters are white\nOutcome: people keep the letters\nThe person: make them grey\n")),
                    ("a problem without one", ask("--settle", q, "--said", "yes")[0], 1), ("nobody's words", ask("--settle", p)[0], 2), ("no file", ask()[0], 2)]
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.update({k: v})
    wrong = [x for x in out if x[1] != x[2]]
    for n, got, want in wrong:
        print(f"FAIL {n}: {got!r}, not {want!r}")
    print(f"selftest {'fail' if wrong else 'pass'}: {len(out) - len(wrong)} of {len(out)}")
    return int(bool(wrong))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
