"""Turn R files into symbols, using tree-sitter. Each file is a container."""

import functools
import re
import sys
from pathlib import PurePosixPath

import tree_sitter
import tree_sitter_r

from terracognita_plugin import (Collector, add_access_findings, container_dirs, descendants,
                                 digest, first_error, make_symbol, own_text, read_source)

from . import security

sys.setrecursionlimit(20_000)  # long chains of operators nest deeply

LANGUAGE = tree_sitter.Language(tree_sitter_r.language())
CONSTANT_NAME = re.compile(r"[A-Z][A-Z0-9_.]*[A-Z0-9]")
# Statements whose definitions still belong to the file around them.
TRANSPARENT = {"if_statement", "braced_expression"}
LOADERS = {"library", "require", "requireNamespace", "loadNamespace"}
# Packages that come with R, so are not dependencies.
BASE = set("""base compiler datasets graphics grDevices grid methods parallel splines stats
    stats4 tcltk tools utils R""".split())


def parse(source):
    return tree_sitter.Parser(LANGUAGE).parse(source)


def structure(root, paths):
    """Answer a `structure` request."""
    files, symbols, dependencies = [], [], []
    roles = {path: role(path) for path in paths}
    containers = container_dirs([p for p in paths if roles[p] == "source"])
    symbols += [directory_symbol(d, containers) for d in sorted(containers)]
    own = {package_name(read_source(root, p)) for p in paths if roles[p] == "manifest"}

    for path in paths:
        problem = None
        if roles[path] == "manifest":
            names = manifest_dependencies(read_source(root, path))
            dependencies += [{"name": n, "file": path, "symbol": None} for n in names]
        elif roles[path] in ("source", "test"):
            found, packages, problem = analyse_file(
                path, read_source(root, path), roles[path] == "test")
            module, *rest = found
            symbols.append({**module, "parent": directory_id(path, containers)})
            symbols += rest
            dependencies += [{"name": n, "file": path, "symbol": path}
                             for n in packages if n not in own]
        files.append({"path": path, "role": roles[path], "problem": problem})
    return {"files": files, "symbols": symbols, "dependencies": dependencies}


# --- Files and directories ---------------------------------------------------------------

def role(path):
    p = PurePosixPath(path)
    if {"renv", "packrat"} & set(p.parts[:-1]):
        return "unsupported"  # someone else's code
    if p.name == "DESCRIPTION":
        return "manifest"
    if p.suffix.lower() != ".r":
        return "unsupported"
    if {"tests", "test"} & set(p.parts[:-1]) or re.match(r"test[-_]", p.name):
        return "test"
    return "source"


def directory_id(path, containers):
    """The ID of the directory holding a path. The ending keeps it apart from other languages'."""
    parent = str(PurePosixPath(path).parent)
    return f"{parent}/:r" if parent in containers else None


def directory_symbol(directory, containers):
    return make_symbol(f"{directory}/:r", directory_id(directory, containers), "container",
                       "folder", PurePosixPath(directory).name)


# --- One file ----------------------------------------------------------------------------

@functools.lru_cache(maxsize=50_000)
def analyse_file(path, source, test):
    """Return (symbols, packages used, problem). The file's symbol comes first."""
    module = make_symbol(path, None, "container", "file", PurePosixPath(path).stem, path, test)
    module["spans"] = [[1, source.count(b"\n") + 1]]
    module["hashes"] = {"text": digest(source), "signature": "", "body": digest(source)}
    try:
        source.decode("utf-8")
    except UnicodeDecodeError as error:
        line = source.count(b"\n", 0, error.start) + 1
        return [module], (), {"line": line, "message": "Not valid UTF-8"}
    tree = parse(source)
    if tree.root_node.has_error:
        return [module], (), {"line": first_error(tree.root_node), "message": "Syntax error"}

    definitions = Definitions(module, path, test)
    definitions.add_file(tree.root_node)
    symbols = definitions.finish()
    packages = add_calls(definitions, tree.root_node)
    add_access_findings(symbols)
    return symbols, tuple(sorted(packages - BASE)), None


class Definitions(Collector):
    def add_file(self, program):
        inner = [s for s in statements(program) if self.add_statement(s)]
        self.add_rest(self.module, program, inner, ())

    def add_rest(self, owner, body, inner, signature):
        """Give a file or class the code in it that belongs to none of its symbols."""
        text = b"".join(own_text(body, inner).split())
        self.add_parts(owner["id"], text, signature, normalised(body, {n.id for n in inner}))

    def add_statement(self, statement):
        """Add the symbols one assignment defines. Return True if it defines any."""
        names, value = assignment(statement)
        for name in names:
            if value.type == "function_definition":
                self.add_function(self.module, name, "function", value, statement)
            elif called(value).rpartition(":")[2] == "R6Class":
                self.add_class(name, value, statement)
            else:
                self.add_value(self.module, name, "variable", value, statement)
        return bool(names)

    def add_function(self, owner, name, term, function, statement):
        symbol = self.symbol(owner, name, "callable", term, statement)
        parameters, body = (function.child_by_field_name(f) for f in ("parameters", "body"))
        self.add_parts(symbol["id"], statement.text, list(normalised(parameters)),
                       normalised(body))

    def add_value(self, owner, name, term, value, statement):
        symbol = self.symbol(owner, name, "value", term, statement)
        if CONSTANT_NAME.fullmatch(name):
            symbol.update(constant=True, term="constant")
        self.add_parts(symbol["id"], statement.text, (), normalised(value))

    def add_class(self, name, value, statement):
        """An `R6Class` call, whose members are listed in its arguments."""
        symbol = self.symbol(self.module, name, "type", "class", statement)
        symbol.update(kind="type", term="class")
        given = arguments(value)
        signature = [t for key, node in given if key == "inherit" for t in normalised(node)]
        inner = []
        for key, listed in given:
            if key not in ("public", "private", "active") or called(listed) != "list":
                continue
            for member in listed.child_by_field_name("arguments").named_children:
                found = member.child_by_field_name("name")
                content = member.child_by_field_name("value")
                if member.type != "argument" or found is None or content is None:
                    continue
                if content.type == "function_definition":
                    term = "property" if key == "active" else "method"
                    self.add_function(symbol, unquoted(found), term, content, member)
                else:
                    self.add_value(symbol, unquoted(found), "field", content, member)
                inner.append(member)
        self.add_rest(symbol, statement, inner, signature)


def add_calls(definitions, root):
    """Record security findings, and return the packages that the file uses."""
    packages = set()
    for node in descendants(root, {"call", "namespace_operator"}):
        if node.type == "namespace_operator":
            packages.add(unquoted(node.child_by_field_name("lhs")))
            continue
        function, given = called(node), arguments(node)
        if function.rpartition(":")[2] in LOADERS and given:
            packages.add(unquoted(given[0][1]))
        for rule, message in security.check(function, given):
            definitions.add_finding(node.start_byte, node.start_point.row + 1, rule, message)
    return {p for p in packages if re.fullmatch(r"[A-Za-z][A-Za-z0-9.]*", p)}


# --- Reading the syntax tree -------------------------------------------------------------

def statements(body):
    """Expressions at the top of a file, looking inside `if` and braces."""
    for node in body.named_children:
        if node.type in TRANSPARENT:
            yield from statements(node)
        else:
            yield node


def assignment(node):
    """(names assigned, value) for `a <- value` and its kin, else ([], node)."""
    if node.type != "binary_operator":
        return [], node
    operator = node.child_by_field_name("operator").type
    target, value = node.child_by_field_name("lhs"), node.child_by_field_name("rhs")
    if operator in ("->", "->>"):
        target, value = value, target
    elif operator not in ("<-", "<<-", "="):
        return [], node
    names, value = assignment(value)
    if target.type in ("identifier", "string"):
        return [unquoted(target), *names], value
    chained, _ = assignment(target)  # `a = b <- value` is read as `(a = b) <- value`
    if chained:
        return [*chained, *names], value
    return [], node  # `names(x) <- value` and `x$a <- value` define nothing new


def unquoted(node):
    """The name that an identifier or a string gives."""
    text = node.text.decode()
    return text[1:-1] if text[:1] in ("`", '"', "'") else text


def called(node):
    """The name of what a call calls, or "" if this is not a call of a name."""
    if node.type != "call":
        return ""
    function = node.child_by_field_name("function")
    return function.text.decode() if function.type in ("identifier", "namespace_operator") else ""


def arguments(call):
    """[(name or None, value node)] for a call."""
    found = []
    for item in call.child_by_field_name("arguments").named_children:
        value = item.child_by_field_name("value") if item.type == "argument" else None
        if value is not None:
            name = item.child_by_field_name("name")
            found.append((unquoted(name) if name is not None else None, value))
    return found


def normalised(node, skip=frozenset()):
    """Yield tokens that change only when behaviour could change.

    Leaves out comments, layout, quote style and semicolons. `skip` holds the IDs of nodes
    to leave out, used for child symbols. Commas stay: `x[1, ]` is not `x[1]`.
    """
    kind = node.type
    if node.id in skip or kind in ("comment", "string_open", "string_close", ";", "function",
                                   "\\"):
        return
    if kind == "string_content":
        yield node.text.decode().replace("\\'", "'").replace('\\"', '"')
    elif not node.children:
        yield node.text.decode()
    else:
        yield f"<{kind}"
        for child in node.children:
            yield from normalised(child, skip)
        yield ">"


# --- Dependencies ------------------------------------------------------------------------

def fields(source):
    """The fields of a DESCRIPTION file. Indented lines carry on the field above."""
    text = source.decode("utf-8", "replace")
    return dict(re.findall(r"^([\w/@.-]+):((?:.*)(?:\n[ \t].*)*)", text, re.MULTILINE))


def package_name(source):
    return fields(source).get("Package", "").strip()


def manifest_dependencies(source):
    found = fields(source)
    listed = ",".join(found.get(f, "") for f in
                      ("Depends", "Imports", "LinkingTo", "Suggests", "Enhances"))
    names = {entry.partition("(")[0].strip() for entry in listed.split(",")}
    return sorted(names - BASE - {""})
