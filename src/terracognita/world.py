"""One analysis of a repository: what the page is sent."""

import tempfile
from collections import Counter
from pathlib import Path

from . import diff, geometry, snapshot
from .layout import layout
from .references import trace

SENT = ("name", "term", "kind", "parent", "file", "spans", "state", "reasons", "unreadable", "inside")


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
        self.baseline = bool(self.graphs[0]["symbols"])
        symbols = self.diff["symbols"]
        self.cells, self.borders, places = geometry.draw(layout(symbols), symbols)
        self.places = places
        self.traced = None

    def payload(self):
        symbols = {id: {**{key: s[key] for key in SENT}, **self.places[id]}
                   for id, s in self.diff["symbols"].items() if id in self.places}
        return {
            "id": self.id, "repository": self.repo.name, "from": self.old.label,
            "to": self.new.label, "baseline": self.baseline, "symbols": symbols,
            "removed": self.diff["removed"], "files": self.diff["files"],
            "cells": self.cells, "borders": self.borders,
        }

    def references(self, focus=None):
        """Lines for the changed symbols, or for one symbol, plus states that changed."""
        if self.traced is None:
            self.traced = trace(self)
        if focus is None:
            return self.traced
        return {"lines": self.lines(self.related(focus))}

    def related(self, focus):
        """Edges into or out of a symbol.

        A type includes what is inside it. A container is only asked about its own code:
        everything else in it is a place of its own.
        """
        symbols = self.diff["symbols"]
        if focus in symbols and symbols[focus]["kind"] == "container":
            return self.ask(self.new, [focus])["edges"]
        ids = []
        for id in symbols:
            current = id
            while current in symbols and current != focus:
                current = symbols[current]["parent"]
            if current == focus:
                ids.append(id)
        return self.ask(self.new, ids)["edges"] if ids else []

    def ask(self, side, ids):
        return self.plugin.request("references", root=str(side.root), files=side.files, symbols=ids)

    def lines(self, edges):
        """Edges that have both ends on the globe, with the path to draw."""
        lines = []
        for edge in edges:
            ends = [self.places.get(edge[end]) for end in ("source", "target")]
            if all(ends):
                lines.append({**edge, "path": geometry.line(ends[0]["at"], ends[1]["at"])})
        return lines

    def counts(self):
        return Counter(s["state"] for s in self.diff["symbols"].values())

    def close(self):
        self.scratch.cleanup()
