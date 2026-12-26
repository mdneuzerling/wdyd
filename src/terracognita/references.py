"""Lines for changed symbols, and removed symbols that are still referenced."""

from . import diff


def trace(world):
    """Return {lines, symbols, removed, files}: lines to draw and states to update."""
    symbols = world.diff["symbols"]
    changed = [id for id, s in symbols.items()
               if s["state"] != diff.GREY and not s["unreadable"] and world.baseline]
    referrers = referrers_of_removed(world)
    found = world.ask(world.new, sorted(set(changed) | referrers.keys() & symbols.keys()
                                        | referrers.keys() & new_ids(world)))
    mark_still_referenced(world, referrers, found)
    wanted = set(changed)
    lines = world.lines(e for e in found["edges"]
                        if e["source"] in wanted or e["target"] in wanted)
    return {
        "lines": lines,
        "symbols": {id: {key: s[key] for key in ("state", "reasons", "inside")}
                    for id, s in symbols.items()},
        "removed": world.diff["removed"],
        "files": world.diff["files"],
    }


def new_ids(world):
    return {s["id"] for s in world.graphs[1]["symbols"]}


def referrers_of_removed(world):
    """Which code referred to something that is now gone: {referrer: [removed symbols]}."""
    gone = {s["id"]: s for s in world.diff["removed"] if s["kind"] != "container"}
    if not gone:
        return {}
    referrers = {}
    for edge in world.ask(world.old, sorted(gone))["edges"]:
        if edge["target"] in gone and edge["source"] not in gone:
            referrers.setdefault(edge["source"], []).append(gone[edge["target"]])
    return referrers


def mark_still_referenced(world, referrers, found):
    """A removed symbol is urgent if its name is still used and no longer leads anywhere."""
    dangling = {(u["source"], u["name"]) for u in found["unresolved"]}
    candidates = {}  # removed ID -> (symbol, sources that still mention it)
    for source, targets in referrers.items():
        for target in targets:
            if (source, target["name"]) in dangling:
                candidates.setdefault(target["id"], (target, []))[1].append(source)
    if not candidates:
        return
    symbols = world.diff["symbols"]
    tests = {s["id"]: s["file"] for s in world.graphs[1]["symbols"] if s["test"]}
    for target, sources in candidates.values():
        target["state"] = diff.RED
        target["reasons"] = ["Removed, but still referenced by "
                             + ", ".join(sorted(sources))]
        for source in sources:
            reason = f"Refers to {target['name']}, which was removed"
            if source in symbols:
                symbols[source]["state"] = diff.RED
                symbols[source]["reasons"] = [*symbols[source]["reasons"], reason]
            elif source in tests:
                mark_file(world, tests[source], reason)
    diff.count_descendants(symbols)


def mark_file(world, path, reason):
    """Put a test that refers to removed code in the list of files not on the globe."""
    for entry in world.diff["files"]:
        if entry["path"] == path:
            break
    else:
        entry = {"path": path, "role": "test", "problem": False, "status": "unchanged",
                 "reasons": [], "added": 0, "deleted": 0}
        world.diff["files"].append(entry)
    entry["state"] = diff.RED
    if reason not in entry["reasons"]:
        entry["reasons"].append(reason)
