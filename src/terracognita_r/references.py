"""Find what refers to what.

R has no imports between a package's own files: everything in its `R/` directory shares one
set of names. So a name is looked for in the functions around it, then its own file, then
files it `source()`s, then the files that share its names.

Much of R is decided as it runs. S3 methods are guessed from their names, and `x$method` is
only followed from `self` and `private`, or guessed when one class member has that name.
"""

import functools
import hashlib
import posixpath
from collections import defaultdict, namedtuple
from pathlib import Path, PurePosixPath

from terracognita_plugin import descendants

from .structure import arguments, assignment, called, parse, structure, unquoted

RANK = {"low": 0, "high": 1}

# `member_of` is the node before a `$`, or None. `package` is set for `package::name`.
Mention = namedtuple("Mention", "name line column kind local member_of package")


def references(root, files, symbols, gone=()):
    """Answer a `references` request. `gone` names definitions that have been removed."""
    return current(root, files).trace(set(symbols), set(gone))


def links(root, files, paths):
    """Answer a `links` request."""
    return current(root, files).links(paths)


def current(root, files):
    """The index of a snapshot as it is on disk now: a working tree can be edited."""
    hashes = []
    for path in files:
        file = Path(root) / path
        if file.is_file() and not file.is_symlink():  # may have changed since it was listed
            hashes.append((path, hashlib.sha256(file.read_bytes()).digest()))
    return index(root, tuple(hashes))


@functools.lru_cache(maxsize=2)
def index(root, hashes):
    return Index(Path(root), [path for path, _ in hashes])


def shares_with(path):
    """The directory whose `R/` names a file sees without asking, or None."""
    parts = PurePosixPath(path).parts
    for position in range(len(parts) - 2, -1, -1):
        if parts[position] in ("R", "tests"):
            return "/".join(parts[:position])
    return None


class Index:
    def __init__(self, root, paths):
        graph = structure(root, paths)
        self.paths = set(paths)
        self.symbols = {s["id"]: s for s in graph["symbols"]}
        self.named = defaultdict(set)  # name -> IDs
        self.spans = defaultdict(list)  # file -> (first line, last line, ID), widest first
        for id, symbol in self.symbols.items():
            self.named[symbol["name"]].add(id)
            if symbol["file"]:
                self.spans[symbol["file"]] += [(a, b, id) for a, b in symbol["spans"]]
        for spans in self.spans.values():
            spans.sort(key=lambda span: span[0] - span[1])
        self.files = {f["path"]: File((root / f["path"]).read_bytes()) for f in graph["files"]
                      if f["role"] in ("source", "test") and not f["problem"]}
        self.shared = defaultdict(dict)  # directory -> {name: ID} for what is in its `R/`
        for path in sorted(self.files):
            if PurePosixPath(path).parent.name == "R":
                for id, symbol in self.symbols.items():
                    if symbol["parent"] == path:
                        self.shared[shares_with(path)].setdefault(symbol["name"], id)
        self.packages = {}  # package name -> directory
        for path in paths:
            if PurePosixPath(path).name == "DESCRIPTION":
                for line in (root / path).read_text("utf-8", "replace").splitlines():
                    if line.startswith("Package:"):
                        parent = str(PurePosixPath(path).parent)
                        self.packages[line[8:].strip()] = "" if parent == "." else parent

    def trace(self, wanted, gone=frozenset()):
        wanted &= self.symbols.keys()
        names = {self.symbols[id]["name"] for id in wanted}
        edges, unresolved = {}, set()

        def add(source, target, kind, confidence, line):
            if target == source or not (source in wanted or target in wanted):
                return
            key = source, target, kind
            if key not in edges or RANK[confidence] > RANK[edges[key]["confidence"]]:
                edges[key] = {"source": source, "target": target, "kind": kind,
                              "confidence": confidence, "line": line}

        for path, file in self.files.items():
            for mention in file.mentions:
                source = self.owner(path, mention.line)
                target, confidence = self.resolve(path, mention)
                if target:
                    add(source, target, mention.kind, confidence, mention.line)
                elif target is None and (mention.name in self.named or mention.name in gone):
                    if source in wanted or mention.name in names:
                        unresolved.add((source, mention.name, mention.line))
            for line, generic in file.generics:
                source = self.owner(path, line)
                generic = generic or self.symbols[source]["name"]
                for name, ids in self.named.items():
                    if name.startswith(f"{generic}."):
                        for target in ids:
                            add(source, target, "calls", "low", line)
        return {"edges": [edges[key] for key in sorted(edges)],
                "unresolved": [{"source": s, "name": n, "line": line}
                               for s, n, line in sorted(unresolved)]}

    def links(self, paths):
        """Each name in these files that leads to exactly one definition of ours."""
        found = []
        for path in paths:
            for mention in self.files[path].mentions if path in self.files else ():
                target, confidence = self.resolve(path, mention)
                if target and confidence == "high" and self.symbols[target]["spans"]:
                    found.append({"file": path, "line": mention.line, "column": mention.column,
                                  "name": mention.name, "target": target})
        return {"links": found}

    def owner(self, path, line):
        """The innermost symbol holding this line."""
        return [id for first, last, id in self.spans[path] if first <= line <= last][-1]

    def resolve(self, path, mention):
        """(target, confidence).

        The target is a symbol ID, "" for something that is not ours, or None for something
        that may well have been ours and cannot be found.
        """
        name = mention.name
        if mention.member_of is not None:
            return self.member(path, mention)
        if mention.package is not None:
            if mention.package not in self.packages:
                return "", "high"
            return self.shared[self.packages[mention.package]].get(name), "high"
        if mention.local:
            return "", "high"
        for file in [path, *self.sourced(path)]:
            if f"{file}::{name}" in self.symbols:
                return f"{file}::{name}", "high"
        root = shares_with(path)
        if root is not None and name in self.shared.get(root, {}):
            return self.shared[root][name], "high"
        if "tests" in PurePosixPath(path).parts:  # test helpers are loaded for every test
            for other in self.files:
                if PurePosixPath(other).parent == PurePosixPath(path).parent:
                    if f"{other}::{name}" in self.symbols:
                        return f"{other}::{name}", "high"
        if root is None:  # a script, which may be handed names by whatever runs it
            others = [id for id in self.named.get(name, ())
                      if self.symbols[id]["parent"] in self.files]
            if len(others) == 1:
                return others[0], "low"
        return None, "high"

    def member(self, path, mention):
        """A name after `$`."""
        name = mention.name
        if mention.member_of in ("self", "private", "super"):
            id = self.owner(path, mention.line)
            while id in self.symbols and self.symbols[id]["kind"] != "type":
                id = self.symbols[id]["parent"]
            if f"{id}.{name}" in self.symbols:
                return f"{id}.{name}", "high"
        members = [id for id in self.named.get(name, ())
                   if self.symbols.get(self.symbols[id]["parent"], {}).get("kind") == "type"]
        return (members[0] if len(members) == 1 else ""), "low"

    def sourced(self, path):
        """The files that this one `source()`s, wherever the path was meant to start from."""
        for written in self.files[path].sources:
            for base in (posixpath.dirname(path), ""):
                if (found := posixpath.normpath(posixpath.join(base, written))) in self.files:
                    yield found
                    break


class File:
    """What one file sources and mentions."""

    def __init__(self, source):
        root = parse(source).root_node
        self.lines = source.split(b"\n")
        self.mentions = []
        self.sources = []  # paths given to `source()`
        self.generics = []  # (line, name or "") for each `UseMethod`
        for node in descendants(root, {"call"}):
            given = arguments(node)
            first = given[0][1] if given and given[0][1].type == "string" else None
            if called(node) == "source" and first is not None:
                self.sources.append(unquoted(first))
            if called(node) == "UseMethod":
                self.generics.append((node.start_point.row + 1,
                                      unquoted(first) if first is not None else ""))
        self.walk(root, frozenset())

    def walk(self, node, local):
        """Collect the names mentioned at and below a node. `local` are names in scope."""
        kind = node.type
        if kind == "function_definition":
            local = local | declared(node)
        if kind == "identifier":
            self.add(node, "uses", local)
        elif kind == "namespace_operator":
            package, name = (node.child_by_field_name(f) for f in ("lhs", "rhs"))
            if name is not None:
                self.add(name, use(node), package=unquoted(package))
        elif kind == "extract_operator":
            owner, name = (node.child_by_field_name(f) for f in ("lhs", "rhs"))
            self.walk(owner, local)
            if name is not None and node.child_by_field_name("operator").type == "$":
                self.add(name, use(node), member_of=unquoted(owner))
        elif kind in ("argument", "parameter"):  # their names are not references
            for field in ("value", "default"):
                if found := node.child_by_field_name(field):
                    self.walk(found, local)
        elif kind == "binary_operator" and (names := assignment(node))[0]:
            value = names[1]
            if value.type == "call" and called(value).rpartition(":")[2] == "R6Class":
                for key, given in arguments(value):
                    if key == "inherit" and given.type == "identifier":
                        self.add(given, "inherits", local)
                    else:
                        self.walk(given, local)
            else:
                self.walk(value, local)
        else:
            for child in node.named_children:
                self.walk(child, local)

    def add(self, node, kind, local=frozenset(), member_of=None, package=None):
        row, byte_column = node.start_point
        column = len(self.lines[row][:byte_column].decode("utf-8", "replace"))
        name = unquoted(node)
        if node.text[:1] in (b"`", b'"', b"'"):
            column += 1
        if kind == "uses" and member_of is None and package is None:
            kind = use(node)
        self.mentions.append(Mention(name, row + 1, column, kind, name in local, member_of,
                                     package))


def use(node):
    parent = node.parent
    if parent.type == "call" and parent.child_by_field_name("function") == node:
        return "calls"
    return "uses"


def declared(function):
    """The names that a function declares for itself: parameters and assignments."""
    names = {unquoted(p.child_by_field_name("name"))
             for p in function.child_by_field_name("parameters").named_children
             if p.type == "parameter"}
    inside = [function.child_by_field_name("body")]
    while inside:  # everything assigned here, but not inside functions within
        node = inside.pop()
        if node.type == "function_definition":
            continue
        if node.type == "for_statement":
            names.add(unquoted(node.child_by_field_name("variable")))
        if node.type == "binary_operator" and node.child_by_field_name("operator").type != "<<-":
            names.update(assignment(node)[0])
        inside += node.named_children
    return names
