"""Highlights: what an agent says is worth looking at, instead of the rules in `diff`.

The agent writes a JSON file of names and descriptions. The command line checks it against
the code, so that the agent hears about any mistake, and keeps the result beside the
server's record. It applies only to the comparison it was written for: after a commit, say,
the rules are back.
"""

import difflib
import json
import re
import tempfile
from collections import defaultdict
from pathlib import Path

from . import daemon, diff
from .layout import continents
from .plugin import Plugins


class HighlightError(Exception):
    """The file cannot be used. The message is for whoever wrote it."""


def save(repo, from_rev, to_rev, file):
    """Check a file of highlights and keep them for the server. Returns how many there are."""
    wanted = read(file)
    with tempfile.TemporaryDirectory(prefix="terracognita-") as scratch, Plugins() as plugin:
        try:
            old, new, graphs, compared = diff.analyse(repo, plugin, from_rev, to_rev, scratch)
        except ValueError as error:  # such as an unknown revision
            raise HighlightError(str(error)) from None
    found = resolve(wanted, graphs, compared)
    daemon.STATE.mkdir(parents=True, exist_ok=True)
    path(repo).write_text(json.dumps({"from": old.label, "to": new.label, "highlights": found}))
    return len(found)


def load(repo, old, new):
    """{symbol ID or file: [descriptions]} for this comparison, or None if there are none."""
    try:
        kept = json.loads(path(repo).read_text())
    except FileNotFoundError:
        return None
    return kept["highlights"] if (kept["from"], kept["to"]) == (old.label, new.label) else None


def path(repo):
    return daemon.record_path(repo).with_suffix(".highlights")


def read(file):
    try:
        wanted = json.loads(Path(file).read_text("utf-8-sig"))  # some Windows tools add a mark
    except (OSError, ValueError) as error:
        raise HighlightError(f"Could not read {file}: {error}") from None
    if not isinstance(wanted, dict) or not all(isinstance(text, str) for text in wanted.values()):
        raise HighlightError(f'{file} must hold one JSON object, like {{"name": "description"}}')
    return wanted


def resolve(wanted, graphs, compared):
    """Turn the names an agent used into symbol IDs and files, or say which are wrong."""
    levels = names(graphs, compared)
    found, problems = {}, []
    for name, description in wanted.items():
        targets = next((level[tidy(name)] for level in levels if tidy(name) in level), set())
        if len(targets) == 1:
            found.setdefault(*targets, []).append(description)
        elif targets:
            problems.append(f"{name} could be any of: {', '.join(sorted(targets))}")
        else:
            close = suggestions(name, levels)
            problems.append(f"{name} is not on the globe, or a changed file beside it."
                            + (f" Did you mean: {', '.join(close)}" if close else ""))
    if problems:
        raise HighlightError("\n".join(["No highlights were set.", *problems]))
    return found


def names(graphs, compared):
    """What each thing may be called, as [{name: targets}]: with its file, then without."""
    everything = {s["id"]: s for graph in graphs for s in graph["symbols"]}
    files = {f["path"] for f in compared["files"]}
    symbols = compared["symbols"]
    shown = {id for id, s in symbols.items() if s["kind"] != "container"}
    shown |= {*continents(symbols), *(s["id"] for s in compared["removed"])}

    def dotted(symbol):
        parent = everything.get(symbol["parent"])
        if not parent or parent["kind"] == "container":
            return symbol["name"]
        return f"{dotted(parent)}.{symbol['name']}"

    full, short = defaultdict(set), defaultdict(set)
    for id, symbol in everything.items():
        file = symbol["file"]
        # A test is not on the globe, but its file is listed if it changed.
        target = id if id in shown else file if file in files else None
        if target is None:
            continue
        full[tidy(id)].add(target)
        short[symbol["name"]].add(target)
        if symbol["kind"] != "container":
            full[f"{file}:{dotted(symbol)}"].add(target)
            short[dotted(symbol)].add(target)
        elif file:
            full[file].add(target)
    for file in files - full.keys():
        full[file].add(file)
    return full, short


def tidy(name):
    """One spelling for `file:name` and `file::name`, and for Windows paths."""
    return re.sub(":+", ":", name.replace("\\", "/")).removeprefix("./")


def suggestions(name, levels):
    full, short = levels
    alike = short.get(re.split("[:.]", name)[-1], set())
    everything = sorted(set().union(*full.values()))
    return list(dict.fromkeys([*sorted(alike)[:5], *difflib.get_close_matches(name, everything)]))
