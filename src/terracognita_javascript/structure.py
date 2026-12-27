"""Turn JavaScript files into symbols, using tree-sitter."""

import functools
import json
import re
import sys
from pathlib import Path, PurePosixPath

import tree_sitter
import tree_sitter_javascript

from terracognita_plugin import (Collector, add_access_findings, container_dirs, descendants,
                                 digest, first_error, make_symbol, own_text, read_source)

from . import security

sys.setrecursionlimit(20_000)  # long chains of operators nest deeply

LANGUAGE = tree_sitter.Language(tree_sitter_javascript.language())
SUFFIXES = {".js", ".mjs", ".cjs"}
FUNCTIONS = {"function_expression", "arrow_function", "generator_function"}
DECLARED_FUNCTIONS = {"function_declaration", "generator_function_declaration"}
VARIABLES = {"lexical_declaration", "variable_declaration"}
# Statements whose definitions still belong to the module around them.
TRANSPARENT = {"if_statement", "else_clause", "try_statement", "catch_clause", "finally_clause",
               "statement_block"}
CONSTANT_NAME = re.compile(r"_*[A-Z][A-Z0-9_]*")
NODE_MODULES = set("""assert async_hooks buffer child_process cluster console constants crypto
    dgram diagnostics_channel dns domain events fs http http2 https inspector module net os path
    perf_hooks process punycode querystring readline repl stream string_decoder sys timers tls
    trace_events tty url util v8 vm wasi worker_threads zlib""".split())


def parse(source):
    return tree_sitter.Parser(LANGUAGE).parse(source)


def structure(root, paths):
    """Answer a `structure` request."""
    files, symbols, dependencies = [], [], []
    roles = {path: role(root, path) for path in paths}
    containers = container_dirs([p for p in paths if roles[p] == "source"])
    symbols += [directory_symbol(d, containers) for d in sorted(containers)]

    for path in paths:
        problem = None
        if roles[path] == "manifest":
            names, problem = manifest_dependencies(read_source(root, path))
            dependencies += [{"name": n, "file": path, "symbol": None} for n in names]
        elif roles[path] in ("source", "test"):
            found, packages, problem = analyse_file(
                path, read_source(root, path), roles[path] == "test")
            module, *rest = found
            symbols.append({**module, "parent": directory_id(path, containers)})
            symbols += rest
            dependencies += [{"name": n, "file": path, "symbol": path} for n in packages]
        files.append({"path": path, "role": roles[path], "problem": problem})
    return {"files": files, "symbols": symbols, "dependencies": dependencies}


# --- Files and directories ---------------------------------------------------------------

def role(root, path):
    p = PurePosixPath(path)
    if {"node_modules", "vendor"} & set(p.parts[:-1]):
        return "unsupported"  # someone else's code
    if p.name == "package.json":
        return "manifest"
    if p.suffix not in SUFFIXES or ".min." in p.name or minified(Path(root) / path):
        return "unsupported"
    if ({"tests", "test", "__tests__"} & set(p.parts[:-1])
            or re.search(r"\.(test|spec)\.[mc]?js$", p.name)):
        return "test"
    return "source"


def minified(file):
    data = file.read_bytes()
    return len(data) > 5000 and len(data) / (data.count(b"\n") + 1) > 500


def directory_id(path, containers):
    """The ID of the directory holding a path. The slash keeps it apart from other languages'."""
    parent = str(PurePosixPath(path).parent)
    return f"{parent}/" if parent in containers else None


def directory_symbol(directory, containers):
    return make_symbol(f"{directory}/", directory_id(directory, containers), "container",
                       "folder", PurePosixPath(directory).name)


# --- One file ----------------------------------------------------------------------------

@functools.lru_cache(maxsize=50_000)
def analyse_file(path, source, test):
    """Return (symbols, imported packages, problem). The module's symbol comes first."""
    module = make_symbol(path, None, "container", "module", PurePosixPath(path).stem, path, test)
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
    definitions.add_module(tree.root_node)
    symbols = definitions.finish()
    add_security(definitions, tree.root_node)
    packages = {package(s) for s in specifiers(tree.root_node)} - {None}
    return symbols, tuple(sorted(packages)), None


class Definitions(Collector):
    def add_module(self, program):
        inner = []  # statements that are wholly the business of the symbols they define
        for statement in statements(program):
            if self.add_statement(statement):
                inner.append(statement)
        self.add_rest(self.module, program, inner, ())

    def add_rest(self, owner, body, inner, signature):
        """Give a module or class the code in it that belongs to none of its symbols."""
        text = b"".join(own_text(body, inner).split())
        self.add_parts(owner["id"], text, signature, normalised(body, {n.id for n in inner}))

    def add_statement(self, statement):
        """Add the symbols one statement defines. Return True if nothing is left of it."""
        definition, prefix = statement, []
        if statement.type == "export_statement":
            definition = (statement.child_by_field_name("declaration")
                          or statement.child_by_field_name("value"))
            if definition is None:
                return False
            prefix = [c.type for c in statement.children if c.type in ("export", "default")]
        kind = definition.type
        if kind in DECLARED_FUNCTIONS or kind in FUNCTIONS | {"class"} and prefix:
            self.add_named(definition, statement, prefix)
        elif kind == "class_declaration":
            self.add_named(definition, statement, prefix)
        elif kind in VARIABLES:
            declarators = [c for c in definition.named_children if c.type == "variable_declarator"]
            keyword = definition.children[0].type
            # A list, so that every declarator is added before `all` looks.
            return all([self.add_variable(d, statement, [*prefix, keyword]) for d in declarators])
        elif kind == "expression_statement":
            return self.add_exports(definition, statement)
        else:
            return False
        return True

    def add_named(self, definition, statement, prefix):
        """A function or class with a name of its own, or a default export without one."""
        found = definition.child_by_field_name("name")
        name = found.text.decode() if found else "default"
        if definition.type in ("class_declaration", "class"):
            self.add_class(self.module, name, definition, statement, prefix)
        else:
            self.add_function(self.module, name, "function", definition, statement, prefix)

    def add_variable(self, declarator, statement, prefix):
        """Add what one `name = value` declares. Return False if it declares nothing."""
        target = declarator.child_by_field_name("name")
        value = declarator.child_by_field_name("value")
        if value is not None and imported_from(value):
            return False
        if target.type == "identifier":
            name = target.text.decode()
            if value is not None and value.type in FUNCTIONS:
                self.add_function(self.module, name, "function", value, statement, prefix)
                return True
            if value is not None and value.type == "class":
                self.add_class(self.module, name, value, statement, prefix)
                return True
        names = [n.text.decode() for n in bound_names(target)]
        for name in names:
            self.add_value(self.module, name, "variable", declarator, statement, prefix)
        return bool(names)

    def add_exports(self, expression, statement):
        """`exports.name = ...` and `module.exports.name = ...` define `name`."""
        assignment = expression.named_children[0]
        if assignment.type != "assignment_expression":
            return False
        left, value = (assignment.child_by_field_name(f) for f in ("left", "right"))
        if left.type != "member_expression" or left.child_by_field_name(
                "object").text not in (b"exports", b"module.exports"):
            return False
        name = left.child_by_field_name("property").text.decode()
        if value.type in FUNCTIONS:
            self.add_function(self.module, name, "function", value, statement, ["export"])
        elif value.type == "class":
            self.add_class(self.module, name, value, statement, ["export"])
        elif value.type == "identifier":
            return False  # only passes on something defined elsewhere
        else:
            self.add_value(self.module, name, "variable", assignment, statement, ["export"])
        return True

    def add_function(self, owner, name, term, function, statement, prefix):
        symbol = self.symbol(owner, name, "callable", term, statement)
        body = function.child_by_field_name("body")
        header = [n for n in function.children
                  if n != body and n != function.child_by_field_name("name")]
        signature = prefix + [token for node in header for token in normalised(node)]
        self.add_parts(symbol["id"], statement.text, signature, normalised(body))

    def add_value(self, owner, name, term, declaration, statement, prefix):
        symbol = self.symbol(owner, name, "value", term, statement)
        if CONSTANT_NAME.fullmatch(name):
            symbol.update(constant=True, term="constant")
        self.add_parts(symbol["id"], statement.text, prefix, normalised(declaration))

    def add_class(self, owner, name, definition, statement, prefix):
        symbol = self.symbol(owner, name, "type", "class", statement)
        symbol.update(kind="type", term="class")  # wins over other definitions of the name
        heritage = [token for node in definition.children if node.type == "class_heritage"
                    for token in normalised(node)]
        body = definition.child_by_field_name("body")
        inner = []
        for member in body.named_children:
            if member.type == "method_definition":
                key = member.child_by_field_name("name")
                words = [c.type for c in member.children if c.type in ("static", "get", "set")]
                term = "property" if {"get", "set"} & set(words) else "method"
                self.add_function(symbol, key.text.decode(), term, member, member, [])
            elif member.type == "field_definition":
                key = member.child_by_field_name("property")
                value = member.child_by_field_name("value")
                if value is not None and value.type in FUNCTIONS:
                    self.add_function(symbol, key.text.decode(), "method", value, member, [])
                else:
                    self.add_value(symbol, key.text.decode(), "field", member, member, [])
            else:
                continue
            inner.append(member)
        self.add_rest(symbol, body, inner, prefix + heritage)


def add_security(definitions, root):
    imported = {name: f"{module}.{original}" if original != "*" else module
                for name, (module, original) in bindings(root).items()}
    imported = {name: origin.removeprefix("node:").removesuffix(".default")
                for name, origin in imported.items()}
    kinds = {"call_expression", "new_expression", "assignment_expression",
             "augmented_assignment_expression", "jsx_attribute", "pair"}
    for node in descendants(root, kinds):
        for rule, message in security.check(node, imported):
            definitions.add_finding(node.start_byte, node.start_point.row + 1, rule, message)
    add_access_findings(definitions.symbols.values())


# --- Reading the syntax tree -------------------------------------------------------------

def statements(body):
    """Statements at the top of a module, looking inside `if`, `try` and blocks."""
    for node in body.named_children:
        if node.type in TRANSPARENT:
            yield from statements(node)
        else:
            yield node


def bound_names(pattern):
    """The identifiers that a name or a destructuring pattern declares."""
    if pattern.type in ("identifier", "shorthand_property_identifier_pattern"):
        yield pattern
    elif pattern.type in ("assignment_pattern", "object_assignment_pattern"):
        yield from bound_names(pattern.child_by_field_name("left"))
    elif pattern.type == "pair_pattern":
        yield from bound_names(pattern.child_by_field_name("value"))
    elif pattern.type in ("object_pattern", "array_pattern", "rest_pattern"):
        for child in pattern.named_children:
            yield from bound_names(child)


def string_value(node):
    return node.text.decode()[1:-1] if node is not None and node.type == "string" else None


def required(node):
    """The specifier of `require("x")` or `import("x")`, else None."""
    if node.type != "call_expression":
        return None
    if node.child_by_field_name("function").text not in (b"require", b"import"):
        return None
    arguments = node.child_by_field_name("arguments").named_children
    return string_value(arguments[0]) if len(arguments) == 1 else None


def imported_from(value):
    """(specifier, name) if a value is something imported: `require("x").name`, or "*"."""
    if value.type == "await_expression":
        value = value.named_children[0]
    name = "*"
    if value.type == "member_expression":
        value, name = (value.child_by_field_name("object"),
                       value.child_by_field_name("property").text.decode())
    specifier = required(value)
    return (specifier, name) if specifier else None


def import_names(root):
    """Yield (local name, specifier, imported name, node naming it) for every import."""
    for node in descendants(root, {"import_statement", "variable_declarator"}):
        if node.type == "import_statement":
            specifier = string_value(node.child_by_field_name("source"))
            for clause in (c for c in node.named_children if c.type == "import_clause"):
                for part in clause.named_children:
                    if part.type == "identifier":
                        yield part.text.decode(), specifier, "default", part
                    elif part.type == "namespace_import":
                        name = part.named_children[0]
                        yield name.text.decode(), specifier, "*", name
                    else:  # named_imports
                        for item in part.named_children:
                            if item.type != "import_specifier":
                                continue
                            original = item.child_by_field_name("name")
                            local = item.child_by_field_name("alias") or original
                            yield (local.text.decode(), specifier,
                                   original.text.decode().strip("\"'"), original)
            continue
        value = node.child_by_field_name("value")
        found = value is not None and imported_from(value)
        if not found:
            continue
        (specifier, name), target = found, node.child_by_field_name("name")
        if target.type == "identifier":
            yield target.text.decode(), specifier, name, target
        elif target.type == "object_pattern":
            for item in target.named_children:
                if item.type == "shorthand_property_identifier_pattern":
                    yield item.text.decode(), specifier, item.text.decode(), item
                elif item.type == "pair_pattern":
                    key, local = (item.child_by_field_name(f) for f in ("key", "value"))
                    yield local.text.decode(), specifier, key.text.decode(), key


def bindings(root):
    """{local name: (specifier, imported name)} for everything a file imports."""
    return {local: (specifier, name) for local, specifier, name, _ in import_names(root)}


def specifiers(root):
    """Every module that a file asks for."""
    for node in descendants(root, {"import_statement", "export_statement", "call_expression"}):
        found = (required(node) if node.type == "call_expression"
                 else string_value(node.child_by_field_name("source")))
        if found:
            yield found


def package(specifier):
    """The third-party package a specifier names, or None."""
    if specifier.startswith((".", "/", "#")) or ":" in specifier:
        return None
    parts = specifier.split("/")
    if specifier.startswith("@"):
        return "/".join(parts[:2])
    return None if parts[0] in NODE_MODULES else parts[0]


def normalised(node, skip=frozenset()):
    """Yield tokens that change only when behaviour could change.

    Leaves out comments, layout, quote style, redundant brackets, semicolons and trailing
    commas. `skip` holds the IDs of nodes to leave out, used for child symbols.
    """
    kind = node.type
    if node.id in skip or kind in ("comment", "html_comment"):
        return
    if kind == "parenthesized_expression":
        for child in node.named_children:
            yield from normalised(child, skip)
    elif (kind == "formal_parameters" and len(node.named_children) == 1
          and node.named_children[0].type == "identifier"):
        yield from normalised(node.named_children[0], skip)  # `(x) => x` is `x => x`
    elif not node.children:
        if kind == "," and node.parent.type in ("array", "array_pattern"):
            if node.prev_sibling.type in ("[", ","):
                yield kind  # a hole, not a separator
        elif kind in ('"', "'"):
            if node.parent.type != "string":
                yield kind
        elif kind not in (",", "(", ")", ";"):
            yield node.text.decode()
    else:
        yield f"<{kind}"
        for child in node.children:
            yield from normalised(child, skip)
        yield ">"


# --- Dependencies ------------------------------------------------------------------------

def manifest_dependencies(source):
    """Return (package names, problem)."""
    try:
        data = json.loads(source.decode("utf-8"))
        groups = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
        return sorted({name for group in groups for name in data.get(group, {})}), None
    except (ValueError, AttributeError, TypeError) as error:
        return [], {"line": 1, "message": f"Invalid JSON: {error}"}
