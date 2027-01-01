#!/usr/bin/env python3
# input: rule files (markdown cards or numbered rules) and a sources ledger (sources.md); with --decisions, any markdown and the project's decision files
# output: rule source report; one row per rule with backed / assistant judgment / missing / unknown id, or one row per line that still follows a replaced decision; exit 1 on broken links
"""Check that every rule says where it came from.

Rules written by an assistant drift: a rule the assistant inferred gets cited to
something the person said about a different matter, and later sessions follow it
as if the person had asked for it. This tool keeps the link checkable.

A rule is either
  - a card: a `### name` heading followed by `- rule:` and other `- field:` lines, or
  - a numbered list item (`1. ...`) in a rule file.
Each rule carries a source:
  - card:      `- source: Q12, Q15`   or   `- source: assistant judgment`
  - list item: `... [source: Q12]`    or   `... [source: assistant judgment]`
The ledger (default sources.md) is a markdown table whose first column is the id and
which has a `quote` column holding the person's words verbatim:

    | id | date | quote | context |
    |---|---|---|---|
    | Q12 | 2026-01-05 | "put the legend next to the shape" | review of page 4 |

What it checks: every rule has a source; every cited id exists in the ledger; every
cited ledger row has a non-empty quote. Rules marked assistant judgment are counted
and listed, not failed. A file that says `rule-sources: exempt` in its first lines
(front matter, or an HTML comment) holds rules that need no source, such as rules
that ship with a kit; its rules are counted as exempt. Whether a quote actually supports its rule is a reading
question; `--pairs` prints each rule beside its quotes so the person or the assistant
can read them side by side. A rule whose quote does not say what the rule says is
relabelled assistant judgment or deleted.

A rule can also go stale: it cites a decision that was right when the rule was written and was replaced since. `--decisions ROOT` reads the
decisions of the project at ROOT the way hooks/decision_notice.py does (its "decisions" settings in workflow.json included) and lists every
line that cites a replaced one. A line that names the replacement too is history, not a rule, and is left alone. An id written
"project:D-0003" is found as "D-0003" as well, unless another project's name stands in front of it.

Usage:
    python3 tools/rule_sources.py RULE_FILE_OR_DIR ... [--sources sources.md] [--pairs]
    python3 tools/rule_sources.py RULE_FILE_OR_DIR ... --decisions ROOT
    python3 tools/rule_sources.py --selftest

Exit code: 1 when a rule has no source, cites an unknown id, or cites a row with no quote; with --decisions, when a line follows a replaced decision.
"""
import argparse
import contextlib
import io
import os
import re
import sys
import tempfile

JUDGMENT = "assistant judgment"
CARD_HEAD = re.compile(r"^###\s+(.+?)\s*$")
FIELD = re.compile(r"^-\s+(\w[\w ]*?):\s*(.*)$")
NUMBERED = re.compile(r"^\s*\d+\.\s+(.+)$")
INLINE_SOURCE = re.compile(r"\[source:\s*([^\]]+)\]", re.I)
SEP_ROW = re.compile(r"^\|[-:| ]+\|$")
SKIP_DIRS = {".git", "node_modules", "__pycache__"}
EXEMPT = re.compile(r"rule-sources:\s*exempt", re.I)
EXEMPT_LINES = 15


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def read_ledger(path):
    """Return {id: quote} from the first table that has a `quote` column."""
    ledger = {}
    if not os.path.exists(path):
        return ledger
    lines = open(path, encoding="utf-8").read().splitlines()
    for i, line in enumerate(lines[:-1]):
        if line.startswith("|") and SEP_ROW.match(lines[i + 1].strip()):
            head = [h.lower() for h in cells(line)]
            if "quote" not in head:
                continue
            q = head.index("quote")
            for row in lines[i + 2:]:
                if not row.startswith("|"):
                    break
                c = cells(row)
                if c and c[0]:
                    ledger[c[0]] = c[q] if q < len(c) else ""
    return ledger


def is_exempt(path):
    """A file whose first lines say `rule-sources: exempt` holds rules that need no source."""
    with open(path, encoding="utf-8") as f:
        head = [next(f, "") for _ in range(EXEMPT_LINES)]
    return any(EXEMPT.search(line) for line in head)


def rules_in(path):
    """Yield (line, name, text, source or None) for each rule in a markdown file."""
    lines = open(path, encoding="utf-8").read().splitlines()
    i, in_code = 0, False
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            in_code = not in_code
        m = CARD_HEAD.match(line) if not in_code else None
        if m:
            fields, j = {}, i + 1
            while j < len(lines) and lines[j].startswith("- "):
                f = FIELD.match(lines[j])
                if f:
                    fields[f.group(1).strip().lower()] = f.group(2).strip()
                j += 1
            if "rule" in fields:
                yield i + 1, m.group(1), fields["rule"], fields.get("source")
            i = j
            continue
        n = NUMBERED.match(line) if not in_code else None
        if n:
            s = INLINE_SOURCE.search(line)
            text = INLINE_SOURCE.sub("", n.group(1)).strip()
            yield i + 1, text[:40], text, s.group(1).strip() if s else None
        i += 1


def rule_files(targets):
    for t in targets:
        if os.path.isdir(t):
            for folder, subdirs, files in os.walk(t):
                subdirs[:] = sorted(d for d in subdirs if d not in SKIP_DIRS)
                for name in sorted(files):
                    if name.endswith(".md"):
                        yield os.path.join(folder, name)
        else:
            yield t


def check(targets, ledger_path):
    ledger = read_ledger(ledger_path)
    rows = []
    for path in rule_files(targets):
        if os.path.abspath(path) == os.path.abspath(ledger_path):
            continue
        exempt = is_exempt(path)
        for line, name, text, source in rules_in(path):
            where = f"{path}:{line}"
            if exempt:
                rows.append((where, name, source or "", "exempt", text, []))
                continue
            if not source:
                rows.append((where, name, "", "missing", text, []))
                continue
            if source.lower().startswith(JUDGMENT):
                rows.append((where, name, source, "assistant judgment", text, []))
                continue
            ids = [s.strip() for s in re.split(r"[,;]", source) if s.strip()]
            unknown = [s for s in ids if s not in ledger]
            empty = [s for s in ids if s in ledger and not ledger[s].strip('"“” ')]
            status = ("unknown id: " + ", ".join(unknown)) if unknown else \
                     ("no quote: " + ", ".join(empty)) if empty else "backed"
            rows.append((where, name, source, status, text, [(s, ledger.get(s, "")) for s in ids]))
    return rows


def stale(targets, root):
    """[(where, cited id, what replaced it, line)] for lines that cite a decision no longer active."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hooks"))
    import decision_notice
    known = {str(d.get("id")): d for d in decision_notice.load(root) if d.get("id")}
    heads = {re.sub(r"\d+$", "", i.split(":")[-1]) for i in known}
    if not heads:
        sys.exit(f"no decisions found for {root}; check \"decisions\" in its workflow.json")
    cited = re.compile(r"(?:([\w-]+):)?((?:" + "|".join(map(re.escape, sorted(heads, key=len, reverse=True))) + r")\d+)")
    short, out = {i.split(":")[-1]: i for i in known}, []
    for path in rule_files(targets):
        for n, line in enumerate(open(path, encoding="utf-8"), 1):
            for project, name in cited.findall(line):
                d = known.get(f"{project}:{name}" if f"{project}:{name}" in known or project else short.get(name, name))
                new = str((d or {}).get("superseded_by") or "")
                if d and d.get("status") == "superseded" and not (new and new.split(":")[-1] in line):
                    out.append((f"{path}:{n}", name, new or "not recorded", line.strip()))
    return out


def report(rows, pairs):
    counts = {}
    for r in rows:
        key = r[3].split(":")[0]
        counts[key] = counts.get(key, 0) + 1
    print("| where | rule | source | status |\n|---|---|---|---|")
    for where, name, source, status, text, quotes in rows:
        if status not in ("backed", "exempt") or pairs:
            print(f"| {where} | {name} | {source or '-'} | {status} |")
    print("\n" + " · ".join(f"{k} {v}" for k, v in sorted(counts.items())) + f" · total {len(rows)}")
    if pairs:
        print()
        for where, name, source, status, text, quotes in rows:
            if quotes:
                print(f"- {where} {name}\n  rule:  {text}")
                for sid, q in quotes:
                    print(f"  {sid}: {q}")
    return 1 if any(r[3] not in ("backed", "assistant judgment", "exempt") for r in rows) else 0


def selftest():
    for name in ("CLAUDE_PROJECT_DIR", "WORKFLOW_CONFIG", "TOOLS_REGISTRY"):     # run from inside a session, the settings of a real project would take part
        os.environ.pop(name, None)
    with tempfile.TemporaryDirectory() as d:
        ledger = os.path.join(d, "sources.md")
        open(ledger, "w").write(
            "| id | date | quote | context |\n|---|---|---|---|\n"
            "| Q1 | 2026-01-05 | \"put the legend next to the shape\" | page 4 |\n"
            "| Q2 | 2026-01-06 |  | summary only |\n")
        rules = os.path.join(d, "rules.md")
        open(rules, "w").write(
            "# Rules\n\n"
            "### Legend beside the shape\n- rule: labels sit next to what they label\n- source: Q1\n\n"
            "### Three-second test\n- rule: the point reads in three seconds\n- source: assistant judgment\n\n"
            "### No source\n- rule: something nobody asked for\n\n"
            "### Unknown\n- rule: cites a missing row\n- source: Q9\n\n"
            "### Empty quote\n- rule: cites a row without words\n- source: Q2\n\n"
            "### Not a rule\n- note: headings without a rule line are skipped\n\n"
            "```\n1. numbered line inside code is skipped\n```\n"
            "1. Ask before publishing. [source: Q1]\n"
            "2. Keep a backup first.\n")
        got = {name: status for _, name, _, status, _, _ in check([d], ledger)}
        want = {
            "Legend beside the shape": "backed",
            "Three-second test": "assistant judgment",
            "No source": "missing",
            "Unknown": "unknown id: Q9",
            "Empty quote": "no quote: Q2",
            "Ask before publishing.": "backed",
            "Keep a backup first.": "missing",
        }
        assert got == want, got
        with contextlib.redirect_stdout(io.StringIO()):
            assert report(check([rules], ledger), False) == 1
        shipped = os.path.join(d, "shipped.md")
        open(shipped, "w").write("---\nname: x\nrule-sources: exempt\n---\n\n1. A rule that ships with the kit.\n")
        rows = check([shipped], ledger)
        assert [r[3] for r in rows] == ["exempt"], rows
        with contextlib.redirect_stdout(io.StringIO()):
            assert report(rows, False) == 0
        os.makedirs(os.path.join(d, "log"))
        for name, state in (("7", '[{"v": "on"}, {"v": "gone", "why": "new one app:K-9"}]'), ("9", '[{"v": "on"}]')):
            open(os.path.join(d, "log", name + ".md"), "w").write('---\n{"key": "app:K-%s", "state": %s}\n---\n' % (name, state))
        open(os.path.join(d, "workflow.json"), "w").write('{"decisions": {"files": "log/*.md", "words": {"on": "active", "gone": "superseded"}, "fields": '
                                                          '{"id": "key", "status": "state.-1.v", "superseded_by": "state.-1.why ~ new one (\\\\S+)"}}}')
        old = os.path.join(d, "old.md")
        open(old, "w").write("Left column decides (app:K-7).\nRight column decides (K-9).\nK-7 was replaced by K-9.\nSee K-7.\nother:K-7 is not ours.\n")
        assert [(w.rsplit(":", 1)[1], i, n) for w, i, n, _ in stale([old], d)] == [("1", "K-7", "app:K-9"), ("4", "K-7", "app:K-9")], stale([old], d)
    print("selftest passed: replaced decisions · backed · assistant judgment · missing · unknown id · empty quote · inline source · code blocks skipped · exempt file")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("targets", nargs="*")
    ap.add_argument("--sources", default="sources.md")
    ap.add_argument("--pairs", action="store_true", help="print each rule beside its quotes for reading")
    ap.add_argument("--decisions", metavar="ROOT", help="list the lines that cite a decision replaced in the project at ROOT")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.targets:
        ap.error("give rule files or folders")
    if a.decisions:
        found = stale(a.targets, a.decisions)
        print("| where | follows | replaced by | line |\n|---|---|---|---|")
        for where, name, new, line in found:
            print(f"| {where} | {name} | {new} | {line[:160]} |")
        print(f"\n{len(found)} problems")
        return 1 if found else 0
    return report(check(a.targets, a.sources), a.pairs)


if __name__ == "__main__":
    sys.exit(main())
