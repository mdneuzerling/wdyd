"""Find what refers to what, by following imports and scopes.

There is no type inference. A name is followed through the file's own definitions and its
imports. A property is followed from a module, a class or `this`; from anything else it is
only guessed, when a single class member has that name.
"""

import functools
import hashlib
import posixpath
from collections import defaultdict, namedtuple
from pathlib import Path

from terracognita_plugin import descendants

from .structure import (DECLARED_FUNCTIONS, FUNCTIONS, VARIABLES, bound_names, import_names,
                        imported_from, parse, string_value, structure)

SCOPES = FUNCTIONS | DECLARED_FUNCTIONS | {"method_definition", "for_statement",
                                           "for_in_statement", "catch_clause"}
# Methods of built-in things, which say nothing about which class is meant.
BUILT_IN = set("""add append apply assign at bind call catch clear close concat create delete
    entries every filter find findIndex flat flatMap forEach from get has includes indexOf join
    keys length map match max min name next off on once open parse pop push read reduce remove
    replace resolve reverse set shift slice some sort split splice start stop stringify test
    then toString trim unshift update value values write""".split())
RANK = {"low": 0, "high": 1}

# `object` is the node before the dot, or None. `specifier` is set for the name in an import.
Mention = namedtuple("Mention", "name line column kind local object specifier imported")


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
        self.heritage = {}  # class ID -> (file, node naming what it extends)
        for path, file in self.files.items():
            for line, node in file.extends:
                self.heritage[self.owner(path, line)] = path, node

    def trace(self, wanted, gone=frozenset()):
        wanted &= self.symbols.keys()
        names = {self.symbols[id]["name"] for id in wanted}
        edges, unresolved = {}, set()
        for path, file in self.files.items():
            for mention in file.mentions:
                source = self.owner(path, mention.line)
                target, confidence, name = self.resolve(path, mention)
                if target is None:  # nothing found, though something ought to be there
                    if (name in self.named or name in gone) and (source in wanted or name in names):
                        unresolved.add((source, name, mention.line))
                    continue
                if not target or target == source or not (source in wanted or target in wanted):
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
        found = []
        for path in paths:
            for mention in self.files[path].mentions if path in self.files else ():
                target, confidence, _ = self.resolve(path, mention)
                if target and confidence == "high" and self.symbols[target]["spans"]:
                    found.append({"file": path, "line": mention.line, "column": mention.column,
                                  "name": mention.name, "target": target})
        return {"links": found}

    def owner(self, path, line):
        """The innermost symbol holding this line."""
        return [id for first, last, id in self.spans[path] if first <= line <= last][-1]

    def resolve(self, path, mention):
        """(target, confidence, name looked for).

        The target is a symbol ID, "" for something that is not ours, or None for something
        that should be ours and cannot be found.
        """
        name = mention.name
        if mention.specifier is not None:  # the name in an import
            return self.imported(path, mention.specifier, mention.imported), "high", (
                name if mention.imported in ("*", "default") else mention.imported)
        if mention.object is not None:
            return self.member(path, mention)
        if mention.local:
            return "", "high", name
        file = self.files[path]
        if f"{path}::{name}" in self.symbols:
            return f"{path}::{name}", "high", name
        if name in file.bindings:
            specifier, original = file.bindings[name]
            return (self.imported(path, specifier, original), "high",
                    name if original in ("*", "default") else original)
        if not file.modular:  # a plain script, which shares its names with others
            others = [id for id in self.named.get(name, ())
                      if self.symbols[id]["parent"] in self.files]
            if len(others) == 1:
                return others[0], "low", name
        return None, "high", name

    def member(self, path, mention):
        """A property, as in `object.name`."""
        name, object = mention.name, mention.object
        if object.type in ("this", "super"):
            line = object.start_point.row + 1
            return self.inherited(self.class_around(self.owner(path, line)), name), "high", name
        holder = self.value_of(path, object, mention.local)
        if holder in self.files:  # a whole module
            return self.exported(holder, name), "high", name
        if holder and self.symbols[holder]["kind"] == "type":
            if found := self.inherited(holder, name):
                return found, "high", name
        members = [id for id in self.named.get(name, ()) if name not in BUILT_IN
                   and self.symbols.get(self.symbols[id]["parent"], {}).get("kind") == "type"]
        return (members[0] if len(members) == 1 else ""), "low", name

    def value_of(self, path, node, local):
        """The module or symbol that an expression is, if that can be told, else None."""
        if node.type == "new_expression":
            node = node.child_by_field_name("constructor")
        if node.type != "identifier" or local:
            return None
        mention = Mention(node.text.decode(), 0, 0, "uses", False, None, None, None)
        return self.resolve(path, mention)[0] or None

    def class_around(self, id):
        while id in self.symbols and self.symbols[id]["kind"] != "type":
            id = self.symbols[id]["parent"]
        return id

    def inherited(self, id, name, seen=()):
        """The member of a class, or of what it extends. "" if there is none."""
        if id not in self.symbols or id in seen:
            return ""
        if f"{id}.{name}" in self.symbols:
            return f"{id}.{name}"
        if id not in self.heritage:
            return ""
        path, node = self.heritage[id]
        return self.inherited(self.value_of(path, node, False), name, (*seen, id))

    def imported(self, path, specifier, name):
        """What `name` from `specifier` is, as written in the file at `path`."""
        if not specifier.startswith((".", "/")):
            return ""  # a package
        target = self.find(path, specifier)
        if target in self.files:
            return self.exported(target, name)
        return "" if target else None

    def find(self, path, specifier):
        """The file that a relative specifier leads to, or None."""
        base = posixpath.normpath(posixpath.join(posixpath.dirname(path), specifier.lstrip("/")))
        endings = ("", ".js", ".mjs", ".cjs", "/index.js", "/index.mjs", "/index.cjs")
        return next((base + end for end in endings if base + end in self.paths), None)

    def exported(self, path, name, seen=frozenset()):
        """The symbol that a module exports as `name`: "*" is the module itself."""
        if name == "*":
            return path
        if (path, name) in seen:
            return None
        seen |= {(path, name)}
        file = self.files[path]
        if name in file.exports:
            specifier, local = file.exports[name]
            if specifier is None:
                if f"{path}::{local}" in self.symbols:
                    return f"{path}::{local}"
                if local not in file.bindings:
                    return path if name == "default" else ""
                specifier, local = file.bindings[local]
            if not specifier.startswith("."):
                return ""
            target = self.find(path, specifier)
            if target not in self.files:
                return "" if target else None
            return self.exported(target, local, seen)
        for specifier in file.stars:
            target = self.find(path, specifier)
            if target in self.files and (found := self.exported(target, name, seen)):
                return found
        if file.commonjs:  # what it exports may be put together as it runs
            return f"{path}::{name}" if f"{path}::{name}" in self.symbols else path
        return path if name == "default" else None


class File:
    """What one file imports, exports and mentions."""

    def __init__(self, source):
        root = parse(source).root_node
        self.lines = source.split(b"\n")
        imports = list(import_names(root))
        self.bindings = {local: (specifier, name) for local, specifier, name, _ in imports}
        self.exports, self.stars, self.commonjs = {}, [], False
        self.modular = bool(imports)
        self.extends = []  # (line of a class, node naming what it extends)
        self.mentions = []
        declaring = set()  # IDs of identifiers that declare a name, or are dealt with here

        for local, specifier, name, node in imports:
            declaring.add(node.id)
            if alias := node.parent.child_by_field_name("alias"):
                declaring.add(alias.id)
            self.add(node, "imports", specifier=specifier, imported=name)
        for node in descendants(root, {"import_statement", "export_statement",
                                       "assignment_expression"}):
            if node.type == "assignment_expression":
                self.add_commonjs(node)
                continue
            self.modular = True
            specifier = string_value(node.child_by_field_name("source"))
            if node.type == "export_statement":
                self.add_export(node, specifier, declaring)
            elif specifier and not any(c.type == "import_clause" for c in node.named_children):
                source_node = node.child_by_field_name("source")
                self.add(source_node, "imports", specifier=specifier, imported="*")
        self.walk(root, frozenset(), declaring)

    def add_export(self, node, specifier, declaring):
        default = any(c.type == "default" for c in node.children)
        declaration = node.child_by_field_name("declaration")
        value = node.child_by_field_name("value")
        clause = next((c for c in node.named_children if c.type == "export_clause"), None)
        if declaration is not None:
            if declaration.type in VARIABLES:
                for declarator in declaration.named_children:
                    if declarator.type == "variable_declarator":
                        for name in bound_names(declarator.child_by_field_name("name")):
                            self.exports[name.text.decode()] = None, name.text.decode()
            elif found := declaration.child_by_field_name("name"):
                name = found.text.decode()
                self.exports["default" if default else name] = None, name
            else:
                self.exports["default"] = None, "default"
        elif value is not None:
            name = value.text.decode() if value.type == "identifier" else "default"
            self.exports["default"] = None, name
        elif clause is not None:
            for item in clause.named_children:
                if item.type != "export_specifier":
                    continue
                original = item.child_by_field_name("name")
                alias = item.child_by_field_name("alias") or original
                self.exports[alias.text.decode()] = specifier, original.text.decode()
                declaring.update({original.id, alias.id})
                if specifier:
                    self.add(original, "imports", specifier=specifier,
                             imported=original.text.decode())
                else:
                    self.add(original, "uses")
        elif specifier:
            if alias := next((c for c in node.named_children
                              if c.type == "namespace_export"), None):
                name = alias.named_children[0].text.decode()
                self.exports[name] = specifier, "*"
            else:
                self.stars.append(specifier)

    def add_commonjs(self, node):
        """Note what `module.exports = ...` and `exports.name = ...` export."""
        left, value = (node.child_by_field_name(f) for f in ("left", "right"))
        if left.type != "member_expression":
            return
        whole = left.text == b"module.exports"
        if not whole and left.child_by_field_name("object").text not in (b"exports",
                                                                       b"module.exports"):
            return
        self.commonjs = self.modular = True
        if not whole:
            name = left.child_by_field_name("property").text.decode()
            local = value.text.decode() if value.type == "identifier" else name
            self.exports[name] = None, local
        elif value.type == "identifier":
            self.exports["default"] = None, value.text.decode()
        elif value.type == "object":
            for item in value.named_children:
                if item.type == "shorthand_property_identifier":
                    self.exports[item.text.decode()] = None, item.text.decode()
                elif item.type == "pair":
                    key, found = (item.child_by_field_name(f) for f in ("key", "value"))
                    if found.type == "identifier":
                        self.exports[key.text.decode()] = None, found.text.decode()

    def walk(self, node, local, declaring):
        """Collect the names mentioned at and below a node. `local` are names in scope."""
        kind = node.type
        if kind == "import_statement":
            return
        if kind in SCOPES:
            local = local | self.declared(node, declaring)
        if kind in VARIABLES or kind in ("function_declaration", "generator_function_declaration",
                                         "class_declaration", "class"):
            for target in ([d.child_by_field_name("name") for d in node.named_children
                            if d.type == "variable_declarator"] if kind in VARIABLES
                           else [node.child_by_field_name("name")]):
                if target is not None:
                    declaring.update(n.id for n in bound_names(target))
        if kind == "class_heritage":
            self.extends.append((node.start_point.row + 1, node.named_children[0]))
        if kind in ("identifier", "shorthand_property_identifier") and node.id not in declaring:
            self.add(node, self.use(node), local=node.text.decode() in local)
        elif kind == "member_expression":
            object, property = (node.child_by_field_name(f) for f in ("object", "property"))
            if object.text not in (b"exports", b"module") and object.text != b"module.exports":
                self.add(property, self.use(node), object=object,
                         local=object.text.decode() in local)
        for child in node.named_children:
            self.walk(child, local, declaring)

    def declared(self, scope, declaring):
        """The names that a function, loop or `catch` declares for itself."""
        patterns = []
        for field in ("parameter", "left"):  # `x => ...`, `catch (x)`, `for (x of ...)`
            found = scope.child_by_field_name(field)
            if found is not None and (field == "parameter"
                                      or scope.child_by_field_name("kind") is not None):
                patterns.append(found)
        if parameters := scope.child_by_field_name("parameters"):
            patterns += parameters.named_children
        if scope.type in FUNCTIONS and (name := scope.child_by_field_name("name")):
            patterns.append(name)
        inside = list(scope.named_children)
        while inside:  # everything declared here, but not inside functions within
            node = inside.pop()
            if node.type in ("function_declaration", "generator_function_declaration",
                             "class_declaration"):
                patterns.append(node.child_by_field_name("name"))
            if node.type in SCOPES:
                continue
            if node.type == "variable_declarator":
                value = node.child_by_field_name("value")
                if value is None or not imported_from(value):
                    patterns.append(node.child_by_field_name("name"))
            inside += node.named_children
        names = [name for pattern in patterns for name in bound_names(pattern)]
        declaring.update(name.id for name in names)
        return {name.text.decode() for name in names}

    def use(self, node):
        parent = node.parent
        if parent.type == "class_heritage":
            return "inherits"
        if parent.type in ("call_expression", "new_expression"):
            called = parent.child_by_field_name(
                "function" if parent.type == "call_expression" else "constructor")
            if called == node:
                return "calls"
        return "uses"

    def add(self, node, kind, local=False, object=None, specifier=None, imported=None):
        row, byte_column = node.start_point
        column = len(self.lines[row][:byte_column].decode("utf-8", "replace"))
        name = node.text.decode()
        if node.type == "string":
            name, column = name[1:-1], column + 1
        self.mentions.append(Mention(name, row + 1, column, kind, local, object, specifier,
                                     imported))
