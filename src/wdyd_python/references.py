"""Find what refers to what.

Jedi is slow, so it is only asked about names that could matter: those inside the requested
symbols, and those elsewhere that are spelled like one of them. Of those, only names that are
defined somewhere in the repository, or were until this change, are worth looking up.

Its answers are also carried over from the last analysis, for files that have not changed and
names that no changed file defines or imports. That is nearly always right. Jedi infers
through chains of code, so an answer can depend on a file that none of those rules notice;
such a link stays stale until the server restarts.
"""

import functools
import hashlib
import sys
import sysconfig
from collections import defaultdict, deque
from pathlib import Path, PurePosixPath

import jedi
import tree_sitter

from .structure import LANGUAGE, descendants, structure

RANK = {"low": 0, "medium": 1, "high": 2}
# The last analyses, to carry answers over from. There are two so that the old and new sides
# of a comparison can each find their own.
RECENT = deque(maxlen=2)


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
    new = Index(Path(root).resolve(), dict(hashes))
    if RECENT:
        new.carry_over(min(RECENT, key=lambda old: len(new.changed_since(old))))
    RECENT.append(new)
    return new


class Index:
    """One snapshot's symbols and the names mentioned in each file."""

    def __init__(self, root, hashes):
        self.hashes = hashes
        graph = structure(root, list(hashes))
        self.symbols = {s["id"]: s for s in graph["symbols"]}
        self.root = root
        self.files = [f["path"] for f in graph["files"]
                      if f["role"] in ("source", "test") and not f["problem"]]
        self.spans = defaultdict(list)  # file -> (first line, last line, ID), widest first
        self.named = defaultdict(set)  # name -> IDs
        for id, symbol in self.symbols.items():
            self.named[symbol["name"]].add(id)
            if symbol["file"]:
                self.spans[symbol["file"]] += [(a, b, id) for a, b in symbol["spans"]]
        for spans in self.spans.values():
            spans.sort(key=lambda span: span[0] - span[1])
        self.project = jedi.Project(root, sys_path=self.import_path(), smart_sys_path=False)
        self.environment = jedi.InterpreterEnvironment()  # never runs a repository's Python
        self.mentions = {path: mentions((root / path).read_bytes()) for path in self.files}
        self.scripts, self.resolved = {}, {}
        self.definitions = set()  # where a mention is itself what it leads to

    def changed_since(self, old):
        """Files that differ, or are only in one of the two."""
        return {path for path in self.hashes.keys() | old.hashes.keys()
                if self.hashes.get(path) != old.hashes.get(path)}

    def carry_over(self, old):
        """Take the answers from another analysis that the changes cannot have affected."""
        if self.package_roots() != old.package_roots():  # imports may now lead elsewhere
            return
        changed = self.changed_since(old)
        stale = self.names_in(changed) | old.names_in(changed)
        stale = self.with_aliases(old.with_aliases(stale))
        for path in self.files:
            if path in changed:
                continue
            for mention in self.mentions[path]:
                key = path, mention.line, mention.column
                if mention.name in stale or key not in old.resolved:
                    continue
                targets, _ = old.resolved[key]
                if any(id not in self.symbols or old.symbols[id]["file"] in changed
                       for id in targets or ()):
                    continue
                self.resolved[key] = old.resolved[key]
                if key in old.definitions:
                    self.definitions.add(key)

    def names_in(self, paths):
        """The names that these files define or import."""
        names = {s["name"] for s in self.symbols.values() if s["file"] in paths}
        for path in paths:
            for mention in self.mentions.get(path, ()):
                if mention.imported:
                    names |= {mention.name, mention.alias} - {None}
        return names

    def with_aliases(self, names):
        """These names, and every other name that they are imported as."""
        names = set(names)
        aliases = [m for found in self.mentions.values() for m in found if m.alias]
        while more := {m.alias for m in aliases if m.name in names} - names:
            names |= more
        return names

    def package_roots(self):
        """The folders, relative to the repository, that hold its outermost packages."""
        return {str(PurePosixPath(id).parent) for id, s in self.symbols.items()
                if s["kind"] == "container" and s["parent"] is None}

    def import_path(self):
        """The repository's import roots and the standard library, but nothing installed."""
        roots = {str(self.root)} | {str(self.root / path) for path in self.package_roots()}
        standard = [sysconfig.get_path("stdlib"), sysconfig.get_path("platstdlib")]
        standard.append(str(Path(standard[1]) / "lib-dynload"))
        return sorted(roots) + [p for p in standard if p in sys.path or Path(p).is_dir()]

    def trace(self, wanted, gone=frozenset()):
        relevant = self.with_aliases(self.named.keys() | gone)
        wanted &= self.symbols.keys()
        names = {self.symbols[id]["name"] for id in wanted}
        edges, unresolved = {}, set()
        for path in self.files:
            aliases = {m.alias for m in self.mentions[path] if m.alias and m.name in names}
            for mention in self.mentions[path]:
                if mention.name not in relevant:
                    continue
                source = self.owner(path, mention.line)
                if not (source in wanted or mention.name in names or mention.name in aliases):
                    continue
                targets, confidence = self.targets(path, mention)
                if targets is None:  # Jedi found nothing
                    others = self.named.get(mention.name, set()) - {source}
                    if len(others) == 1:
                        targets, confidence = others, "low"
                    else:
                        if source in wanted or mention.name in names:
                            unresolved.add((source, mention.name, mention.line))
                        continue
                for target in targets:
                    if target == source or not (source in wanted or target in wanted):
                        continue
                    key = source, target, mention.kind
                    if key not in edges or RANK[confidence] > RANK[edges[key]["confidence"]]:
                        edges[key] = {"source": source, "target": target, "kind": mention.kind,
                                      "confidence": confidence, "line": mention.line}
        return {"edges": [edges[key] for key in sorted(edges)],
                "unresolved": [{"source": s, "name": n, "line": line}
                               for s, n, line in sorted(unresolved)]}

    def links(self, paths):
        """Each name in these files that leads to exactly one definition of ours."""
        relevant = self.with_aliases(self.named.keys())
        found = []
        for path in paths:
            for mention in self.mentions.get(path, ()):
                if mention.name not in relevant:
                    continue
                targets, confidence = self.targets(path, mention)
                if confidence != "high" or not targets:
                    continue
                [target] = targets
                defines = (path, mention.line, mention.column) in self.definitions
                if defines or not self.symbols[target]["spans"]:  # nothing to go to
                    continue
                found.append({"file": path, "line": mention.line, "column": mention.column,
                              "name": mention.name, "target": target})
        return {"links": found}

    def owner(self, path, line):
        """The innermost symbol holding this line."""
        holding = [id for first, last, id in self.spans[path] if first <= line <= last]
        return holding[-1]

    def targets(self, path, mention):
        """(symbol IDs, confidence), with IDs None if the name leads nowhere."""
        key = path, mention.line, mention.column
        if key not in self.resolved:
            self.resolved[key] = self.resolve(path, mention)
        return self.resolved[key]

    def resolve(self, path, mention):
        try:
            if path not in self.scripts:
                self.scripts[path] = jedi.Script(
                    (self.root / path).read_text("utf-8"), path=self.root / path,
                    project=self.project, environment=self.environment)
            found = self.scripts[path].goto(mention.line, mention.column, follow_imports=True)
        except Exception as error:  # Jedi can fail on unusual code; say so and carry on
            print(f"jedi: {path}:{mention.line}: {error!r}", file=sys.stderr)
            return None, "low"
        ids, outside = set(), False
        for name in found:
            where = (path, mention.line, mention.column)
            if self.locate(name.module_path, name.line, name.column) == where:
                if mention.imported:
                    continue  # an import that only leads back to itself has not been resolved
                self.definitions.add(where)
            if id := self.symbol_for(name):
                ids.add(id)
            else:
                outside = True  # a local variable, or something outside the repository
        if not ids and not outside:
            return None, "low"
        return ids, "high" if len(ids) == 1 and not outside else "medium"

    def locate(self, module_path, line, column):
        if module_path is None or not Path(module_path).is_relative_to(self.root):
            return None
        return Path(module_path).relative_to(self.root).as_posix(), line, column

    def symbol_for(self, name):
        """The symbol that a Jedi definition is, if it is one of ours."""
        where = self.locate(name.module_path, name.line, name.column)
        if where is None:
            return None
        path, line, _ = where
        if name.type == "module":
            directory = str(Path(path).parent)
            if path.endswith("__init__.py") and directory in self.symbols:
                return directory
            return path if path in self.symbols else None
        if line is None or path not in self.spans:  # Jedi does not always know where
            return None
        holding = [id for first, last, id in self.spans[path]
                   if first <= line <= last and self.symbols[id]["name"] == name.name]
        return holding[-1] if holding else None


class Mention:
    def __init__(self, node, lines, kind, imported, alias=None):
        row, byte_column = node.start_point
        self.name = node.text.decode()
        self.line = row + 1
        self.column = len(lines[row][:byte_column].decode("utf-8", "replace"))  # Jedi counts characters
        self.kind, self.imported, self.alias = kind, imported, alias


def mentions(source):
    """Every name in a file that refers to something, as opposed to defining it."""
    tree = tree_sitter.Parser(LANGUAGE).parse(source)
    lines = source.split(b"\n")
    special = {}  # node ID -> kind, or None for names that are not references
    imported, aliases = set(), {}
    for node in descendants(tree.root_node, {
            "class_definition", "function_definition", "keyword_argument", "call",
            "import_statement", "import_from_statement"}):
        if node.type in ("class_definition", "function_definition"):
            special[node.child_by_field_name("name").id] = None
            if bases := node.child_by_field_name("superclasses"):
                for found in descendants(bases, {"identifier"}):
                    special.setdefault(found.id, "inherits")
        elif node.type == "keyword_argument":
            special[node.child_by_field_name("name").id] = None
        elif node.type == "call":
            function = node.child_by_field_name("function")
            if function.type == "attribute":
                function = function.child_by_field_name("attribute")
            special.setdefault(function.id, "calls")
        else:
            imported |= {n.id for n in descendants(node, {"identifier"})}
            for item in node.children_by_field_name("name"):
                if item.type == "aliased_import":
                    alias = item.child_by_field_name("alias")
                    original = list(descendants(item.child_by_field_name("name"), {"identifier"}))
                    aliases[original[-1].id] = alias.text.decode()
                    special[alias.id] = None
    result = []
    for node in descendants(tree.root_node, {"identifier"}):
        kind = "imports" if node.id in imported else special.get(node.id, "uses")
        if node.id in special and special[node.id] is None:
            continue
        result.append(Mention(node, lines, kind, node.id in imported, aliases.get(node.id)))
    return result
