"""The lines between symbols, and removed symbols that are still referenced."""

from . import diff


def trace(world):
    """Return every line to draw, and the states that references change."""
    symbols = world.diff["symbols"]
    referrers = referrers_of_removed(world)
    found = world.found  # from the code on the globe
    if others := sorted(referrers.keys() & new_ids(world) - symbols.keys()):  # tests
        more = world.ask(world.new, others)
        found = {key: found[key] + more[key] for key in ("edges", "unresolved")}
    mark_still_referenced(world, referrers, found)
    changed = {id for id, s in symbols.items()
               if s["state"] != diff.GREY and not s["unreadable"] and world.baseline}

    def is_object(id):
        return id in symbols and symbols[id]["kind"] != "container"

    lines = [{**edge,
              "changed": edge["source"] in changed or edge["target"] in changed,
              "objects": is_object(edge["source"]) and is_object(edge["target"])}
             for edge in found["edges"]]
    return {
        "lines": world.lines(lines),
        "modules": world.lines(between_modules(world, found["edges"]), to="label"),
        "symbols": {id: {key: s[key] for key in ("state", "reasons", "inside")}
                    for id, s in symbols.items()},
        "removed": world.diff["removed"],
        "files": world.diff["files"],
    }


def between_modules(world, edges):
    """One line for each pair of containers where one imports from the other.

    In a language without imports, any reference from one to the other counts.
    """
    symbols = world.diff["symbols"]

    def container(id):
        while id in symbols and symbols[id]["kind"] != "container":
            id = symbols[id]["parent"]
        return id

    found = {}
    for edge in edges:
        a, b = container(edge["source"]), container(edge["target"])
        if a in symbols and b in symbols and a != b and (
                edge["kind"] == "imports" or symbols[a]["language"] in world.without_imports):
            found[a, b] = {**edge, "source": a, "target": b}
    return list(found.values())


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
    """A removed symbol is important if its name is still used and no longer leads anywhere.

    If an agent has said what is important, this only adds the reasons.
    """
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
    important = {"state": diff.RED} if world.highlights is None else {}
    for target, sources in candidates.values():
        described = target["reasons"][:-1]  # by an agent, ahead of "Removed"
        target |= important
        target["reasons"] = [*described, "Removed, but still referenced by "
                             + ", ".join(sorted(sources))]
        for source in sources:
            reason = f"Refers to {target['name']}, which was removed"
            if source in symbols:
                symbols[source] |= important
                symbols[source]["reasons"] = [*symbols[source]["reasons"], reason]
            elif source in tests:
                mark_file(world, tests[source], reason, important)
    diff.count_descendants(symbols)


def mark_file(world, path, reason, important):
    """Put a test that refers to removed code in the list of files not on the globe."""
    for entry in world.diff["files"]:
        if entry["path"] == path:
            break
    else:
        entry = {"path": path, "role": "test", "problem": False, "status": "unchanged",
                 "state": diff.GREY, "reasons": [], "added": 0, "deleted": 0}
        world.diff["files"].append(entry)
    entry |= important
    if reason not in entry["reasons"]:
        entry["reasons"].append(reason)
