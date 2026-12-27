"""Compare two graphs: what state is each symbol in, and why?

The plugin reports facts. The states are decided here.
"""

import difflib
from collections import Counter

from . import snapshot

# Blue and purple are reserved for later stages and are never assigned here.
GREY, ORANGE, RED, BLUE, PURPLE = "grey", "orange", "red", "blue", "purple"


def analyse(repo, plugin, from_rev, to_rev, scratch):
    """Read and compare two versions. Returns both snapshots, both graphs and the comparison."""
    ignore = plugin.request("describe")["ignore_dirs"]
    sides = snapshot.take(repo, from_rev, to_rev, scratch, ignore)
    graphs = [plugin.request("structure", root=str(s.root), files=s.files) for s in sides]
    return *sides, graphs, compare(*graphs, *sides)


def compare(old, new, old_snapshot, new_snapshot):
    """`old` and `new` are `structure` replies. Returns the symbols, removals and files."""
    before = {s["id"]: s for s in old["symbols"]}
    after = {s["id"]: s for s in new["symbols"]}
    broken = {f["path"]: f["problem"] for f in new["files"] if f["problem"]}
    broken_before = {f["path"] for f in old["files"] if f["problem"]}

    # A file that cannot be read keeps what it had: unknown is not the same as removed.
    carried = {id for id, s in before.items() if s["file"] in broken and id not in after}
    after |= {id: before[id] for id in carried}

    # Each language has packages of its own, so the same name in two is two packages.
    known = {(d.get("language"), d["name"]) for d in old["dependencies"]}
    added = [d for d in new["dependencies"]
             if (d.get("language"), d["name"]) not in known] if before else []
    imports_new = {}
    for dependency in added:
        if dependency["symbol"]:
            imports_new.setdefault(dependency["symbol"], set()).add(dependency["name"])

    symbols = {}
    for id, symbol in after.items():
        if symbol["test"]:
            continue
        state, reasons, unreadable = GREY, [], symbol["file"] in broken
        previous = before.get(id)
        if unreadable:
            problem = broken[symbol["file"]]
            reasons = [f"Could not be read: line {problem['line']}, {problem['message']}"]
            if id not in carried and (not previous or changed_file(
                    symbol["file"], old_snapshot, new_snapshot)):
                state = ORANGE
        else:
            state, reasons = judge(previous, symbol)
            if previous and symbol["file"] in broken_before:
                state, reasons = ORANGE, ["Old version could not be read, so it cannot be compared"]
            for name in sorted(imports_new.get(id, ())):
                state = RED
                reasons.append(f"New dependency: {name}")
        symbols[id] = {**symbol, "state": state, "reasons": reasons, "unreadable": unreadable}

    removed = [{**s, "state": GREY, "reasons": ["Removed"]}
               for id, s in before.items() if id not in after and not s["test"]]
    count_descendants(symbols)
    return {"symbols": symbols, "removed": removed,
            "files": off_globe(old, new, added, old_snapshot, new_snapshot)}


def judge(old, new):
    """State and reasons for one symbol."""
    if old is None:
        state, reasons = ORANGE, ["New"]
        findings = new["security"]
    else:
        signature = old["hashes"]["signature"] != new["hashes"]["signature"]
        body = old["hashes"]["body"] != new["hashes"]["body"]
        if old["kind"] != new["kind"]:
            return RED, [f"Changed from {old['term']} to {new['term']}"]
        if not signature and not body:
            negligible = old["hashes"]["text"] != new["hashes"]["text"]
            return GREY, ["Only comments or formatting changed"] if negligible else []
        state, reasons = ORANGE, ["Code changed"] if body else []
        if signature:
            state, reasons = RED, reasons + ["Signature changed"]
        if body and (old["constant"] or new["constant"]):
            state, reasons = RED, ["Constant value changed"]
        findings = new["security"] or old["security"]
    for finding in {f["rule"]: f for f in findings}.values():
        gone = "" if new["security"] else " (removed by this change)"
        state = RED
        reasons.append(f"Security: {finding['message']}{gone}")
    return state, reasons


def highlight(compared, highlights):
    """Make what an agent highlighted urgent, and nothing else. All reasons are kept."""
    for items in (compared["symbols"].items(), ((s["id"], s) for s in compared["removed"]),
                  ((f["path"], f) for f in compared["files"])):
        for id, item in items:
            if id in highlights:
                item["state"], item["reasons"] = RED, highlights[id] + item["reasons"]
            elif item["state"] == RED:
                item["state"] = ORANGE
    count_descendants(compared["symbols"])


def count_descendants(symbols):
    """Give each symbol the number of red and orange symbols inside it."""
    totals = {id: Counter() for id in symbols}
    for symbol in symbols.values():
        parent = symbol["parent"]
        while parent in totals:
            totals[parent][symbol["state"]] += 1
            parent = symbols[parent]["parent"]
    for id, symbol in symbols.items():
        symbol["inside"] = {RED: totals[id][RED], ORANGE: totals[id][ORANGE]}


def off_globe(old, new, added, old_snapshot, new_snapshot):
    """Changed files that the globe cannot show: tests, manifests, unknown and unreadable."""
    old_files = {f["path"]: f for f in old["files"]}
    new_files = {f["path"]: f for f in new["files"]}
    entries = []
    for path in sorted(old_files.keys() | new_files.keys()):
        file = new_files.get(path) or old_files[path]
        if file["role"] == "source" and not file["problem"]:
            continue
        if not changed_file(path, old_snapshot, new_snapshot):
            continue
        reasons = sorted({f"New dependency: {d['name']}" for d in added if d["file"] == path})
        if file["problem"]:
            reasons.append(f"Could not be read: line {file['problem']['line']}, "
                           f"{file['problem']['message']}")
        entries.append({
            "path": path, "role": file["role"], "problem": bool(file["problem"]),
            "status": "new" if path not in old_files else
                      "removed" if path not in new_files else "changed",
            "state": RED if any(r.startswith("New dependency") for r in reasons) else ORANGE,
            "reasons": reasons, **changed_lines(path, old_snapshot, new_snapshot)})
    for path in sorted(old_snapshot.others.keys() | new_snapshot.others.keys()):
        was, now = old_snapshot.others.get(path), new_snapshot.others.get(path)
        # A link or submodule reads differently on disk than in Git, so only report
        # one that appeared or went away, unless both sides were read the same way.
        if (was is None) != (now is None):
            entries.append({"path": path, "role": "unsupported", "problem": False,
                            "status": "new" if was is None else "removed", "state": ORANGE,
                            "reasons": ["Link or nested repository"],
                            "added": None, "deleted": None})
    return entries


def contents(path, snapshot):
    return snapshot.read(path) if path in snapshot.files else None


def changed_file(path, old_snapshot, new_snapshot):
    return contents(path, old_snapshot) != contents(path, new_snapshot)


def changed_lines(path, old_snapshot, new_snapshot):
    """Lines added and deleted, or None for a binary file."""
    old = contents(path, old_snapshot) or b""
    new = contents(path, new_snapshot) or b""
    if b"\0" in old or b"\0" in new:
        return {"added": None, "deleted": None}
    matcher = difflib.SequenceMatcher(a=old.splitlines(), b=new.splitlines(), autojunk=False)
    added = deleted = 0
    for op, a1, a2, b1, b2 in matcher.get_opcodes():
        if op != "equal":
            deleted += a2 - a1
            added += b2 - b1
    return {"added": added, "deleted": deleted}
