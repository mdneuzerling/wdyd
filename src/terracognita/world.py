"""One analysis of a repository: what the page is sent."""

import tempfile
from collections import Counter
from pathlib import Path

from . import diff, geometry, snapshot, source
from .layout import layout
from .references import trace

SENT = ("name", "term", "kind", "parent", "file", "spans", "state", "reasons", "unreadable", "inside")


def tell_apart(sent, symbols):
    """Put the folder in front of a module's name where two modules share a name."""
    names = Counter(s["name"] for s in sent.values() if s["kind"] == "container")
    for symbol in sent.values():
        if symbol["kind"] == "container" and names[symbol["name"]] > 1:
            if parent := symbols.get(symbol["parent"]):
                symbol["name"] = f"{parent['name']}.{symbol['name']}"


class World:
    def __init__(self, id, repo, plugin, from_rev=None, to_rev=None):
        self.id, self.repo, self.plugin = id, Path(repo).resolve(), plugin
        self.scratch = tempfile.TemporaryDirectory(prefix="terracognita-")
        ignore = plugin.request("describe")["ignore_dirs"]
        self.old, self.new = snapshot.take(
            self.repo, from_rev, to_rev, self.scratch.name, ignore)
        self.graphs = [plugin.request("structure", root=str(s.root), files=s.files)
                       for s in (self.old, self.new)]
        self.diff = diff.compare(*self.graphs, self.old, self.new)
        # Kept now, so that line numbers still fit if the files are edited afterwards.
        self.contents = [{s["file"]: side.read(s["file"])
                          for s in graph["symbols"] if s["file"] in side.files}
                         for side, graph in zip((self.old, self.new), self.graphs)]
        self.files = {f["path"]: tuple(diff.contents(f["path"], side) or b""
                                       for side in (self.old, self.new))
                      for f in self.diff["files"]}
        self.baseline = bool(self.graphs[0]["symbols"])
        symbols = self.diff["symbols"]
        # Traced before the layout, which puts things that refer to each other side by side.
        self.found = self.ask(self.new, sorted(symbols.keys()
                                               & {s["id"] for s in self.graphs[1]["symbols"]}))
        self.cells, self.borders, self.outlines, places = geometry.draw(
            layout(symbols, self.found["edges"]), symbols)
        self.places = places
        self.traced = None

    def payload(self):
        symbols = {id: {**{key: s[key] for key in SENT}, **self.places[id]}
                   for id, s in self.diff["symbols"].items() if id in self.places}
        tell_apart(symbols, self.diff["symbols"])
        return {
            "id": self.id, "repository": self.repo.name, "from": self.old.label,
            "to": self.new.label, "baseline": self.baseline, "symbols": symbols,
            "removed": self.diff["removed"], "files": self.diff["files"],
            "cells": self.cells, "borders": self.borders, "outlines": self.outlines,
        }

    def source(self, id):
        """One definition's diff, or None if there is no such symbol in this analysis."""
        current = self.diff["symbols"].get(id) if id in self.places else None
        removed = next((s for s in self.diff["removed"] if s["id"] == id), None)
        symbol = current or removed
        if not symbol:
            return None
        previous = next((s for s in self.graphs[0]["symbols"] if s["id"] == id), None)
        sides, note = [], None
        for contents, found in zip(self.contents, (previous, current)):
            data = contents.get(symbol["file"], b"")
            if current and current["unreadable"]:  # its lines are unknown, so show the file
                spans = [[1, len(data.splitlines())]]
                note = "This file could not be read, so here is all of it."
            else:
                spans = found["spans"] if found else []
            sides.append(source.lines(data, spans, symbol["file"]))
        return self.shown(symbol["name"], symbol["term"], symbol["file"], sides, note)

    def file(self, path):
        """A whole file's diff, for one that is not on the globe, or None if it is not one."""
        listed = next((f for f in self.diff["files"] if f["path"] == path), None)
        if not listed:
            return None
        old, new = self.files[path]
        note, sides = None, ([], [])
        links = [side.others.get(path) for side in (self.old, self.new)]
        if any(links):
            note = f"This is not a file: {links[1] or links[0]}."
        elif b"\0" in old + new:
            note = "This is a binary file, so there are no lines to show."
        elif max(len(old), len(new)) > source.MAX_BYTES:
            note = "This file is too large to show."
        else:
            sides = [source.whole(data, path) for data in (old, new)]
        return self.shown(path.split("/")[-1], listed["role"], path, sides, note)

    def shown(self, name, term, path, sides, note):
        """What a code window is sent."""
        rows = source.rows(*sides)
        if len(rows) > source.LIMIT:
            note = f"Only the first {source.LIMIT:,} of {len(rows):,} lines are shown."
        return {"name": name, "term": term, "path": path, "rows": rows[:source.LIMIT], "note": note}

    def references(self):
        """The lines between symbols, plus states that changed. Traced once."""
        if self.traced is None:
            self.traced = trace(self)
        return self.traced

    def ask(self, side, ids):
        return self.plugin.request("references", root=str(side.root), files=side.files, symbols=ids)

    def lines(self, edges, to="at"):
        """Edges that have both ends on the globe, with the path to draw.

        `to` is which of a place's points to join: its city ("at") or its name ("label").
        """
        lines = []
        for edge in edges:
            ends = [self.places.get(edge[end]) for end in ("source", "target")]
            if all(ends):
                lines.append({**edge, "path": geometry.line(ends[0][to], ends[1][to])})
        return lines

    def counts(self):
        return Counter(s["state"] for s in self.diff["symbols"].values())

    def close(self):
        self.scratch.cleanup()
