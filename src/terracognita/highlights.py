"""What an agent tells the reader: its highlights and its plan.

Highlights say what is worth looking at, instead of the rules in `diff`, as a JSON file of
names and descriptions. A plan says how to go about the change, as a JSON list of steps.
The command line checks both against the code, so that the agent hears about any mistake,
and keeps the results beside the server's record. They apply only to the comparison they
were written for: after a commit, say, they are gone.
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


def save(repo, from_rev, to_rev, highlights=None, plan=None):
    """Check the files given and keep them for the server. Nothing is kept if either is wrong.

    Together they are all the agent now has to say, so one that is not given is dropped.

    Returns how many highlights and steps there are, each None if its file was not given.
    """
    wanted = None if highlights is None else read(highlights)
    steps = None if plan is None else read_plan(plan)
    with tempfile.TemporaryDirectory(prefix="terracognita-") as scratch, Plugins() as plugin:
        try:
            old, new, graphs, compared = diff.analyse(repo, plugin, from_rev, to_rev, scratch)
        except ValueError as error:  # such as an unknown revision
            raise HighlightError(str(error)) from None
    # Resolved together, so that one reply lists every mistake in both files.
    named = {name: [name] for step in steps or [] for name in step.get("names", [])}
    named |= wanted or {}
    resolve(named, graphs, compared)
    found = None if wanted is None else resolve(wanted, graphs, compared)
    if steps is not None:
        steps = [{"text": step["text"],
                  "targets": [*resolve({name: name for name in step.get("names", [])},
                                       graphs, compared)]}
                 for step in steps]
    daemon.STATE.mkdir(parents=True, exist_ok=True)
    for kind, kept in (("highlights", found), ("plan", steps)):
        if kept is None:
            path(repo, kind).unlink(missing_ok=True)
        else:
            path(repo, kind).write_text(
                json.dumps({"from": old.label, "to": new.label, kind: kept}))
    return tuple(None if kept is None else len(kept) for kept in (found, steps))


def load(repo, old, new, kind="highlights"):
    """What was kept for this comparison, or None if there is nothing.

    Highlights are {symbol ID or file: [descriptions]}, and a plan is
    [{"text", "targets": [symbol ID or file]}].
    """
    try:
        kept = json.loads(path(repo, kind).read_text())
    except FileNotFoundError:
        return None
    return kept[kind] if (kept["from"], kept["to"]) == (old.label, new.label) else None


def path(repo, kind):
    return daemon.record_path(repo).with_suffix(f".{kind}")


def read(file):
    wanted = read_json(file)
    if not isinstance(wanted, dict) or not all(isinstance(text, str) for text in wanted.values()):
        raise HighlightError(f'{file} must hold one JSON object, like {{"name": "description"}}')
    return wanted


def read_plan(file):
    steps = read_json(file)
    if not isinstance(steps, list) or not all(map(is_step, steps)):
        raise HighlightError(
            f'{file} must hold a JSON list of steps, like [{{"text": "...", "names": ["name"]}}]')
    return steps


def is_step(step):
    return (isinstance(step, dict) and step.keys() <= {"text", "names"}
            and isinstance(step.get("text"), str) and isinstance(step.get("names", []), list)
            and all(isinstance(name, str) for name in step.get("names", [])))


def read_json(file):
    try:
        return json.loads(Path(file).read_text("utf-8-sig"))  # some Windows tools add a mark
    except (OSError, ValueError) as error:
        raise HighlightError(f"Could not read {file}: {error}") from None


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
        raise HighlightError("\n".join(["Nothing was set.", *problems]))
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
