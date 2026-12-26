"""Turn Python files into symbols, using tree-sitter."""

import functools
import hashlib
import re
import sys
import tomllib
from collections import defaultdict
from pathlib import Path, PurePosixPath

import tree_sitter
import tree_sitter_python

from . import security

sys.setrecursionlimit(20_000)  # long chains of operators nest deeply

LANGUAGE = tree_sitter.Language(tree_sitter_python.language())
DEFINITIONS = {"function_definition", "class_definition"}
# Compound statements whose definitions still belong to the module or class around them.
TRANSPARENT = {"if_statement", "elif_clause", "else_clause", "try_statement", "except_clause",
               "except_group_clause", "finally_clause", "with_statement", "block"}
# The same thing written with and without brackets.
SAME_AS = {"expression_list": "tuple", "pattern_list": "tuple_pattern"}
CONSTANT_NAME = re.compile(r"_*[A-Z][A-Z0-9_]*")


def structure(root, paths):
    """Answer a `structure` request."""
    files, symbols, dependencies = [], [], []
    roles = {path: role(path) for path in paths}
    containers = container_dirs([p for p in paths if roles[p] == "source"])
    symbols += [directory_symbol(d, containers) for d in sorted(containers)]
    by_id = {symbol["id"]: symbol for symbol in symbols}
    known = set(paths) | {str(d) for p in paths for d in PurePosixPath(p).parents}

    for path in paths:
        problem = None
        if roles[path] == "manifest":
            names, problem = manifest_dependencies(path, (Path(root) / path).read_bytes())
            dependencies += [{"name": n, "file": path, "symbol": None} for n in names]
        elif roles[path] in ("source", "test"):
            test = roles[path] == "test"
            module_id = module_symbol_id(path, containers)
            found, imports, problem = analyse_file(
                path, read_source(root, path), module_id, test)
            module, *rest = found
            if module_id in by_id:  # a package: __init__.py is the directory's own code
                by_id[module_id].update(
                    {key: module[key] for key in ("file", "spans", "hashes", "security")})
                if not has_code(read_source(root, path)):
                    by_id[module_id]["spans"] = []
            else:
                symbols.append({**module, "parent": parent_dir(path, containers)})
            symbols += rest
            dependencies += [{"name": normalise(n), "file": path, "symbol": module_id}
                             for n in imports if not is_local(n, path, containers, known)]
        files.append({"path": path, "role": roles[path], "problem": problem})
    return {"files": files, "symbols": symbols, "dependencies": dependencies}


# --- Files and directories ---------------------------------------------------------------

def read_source(root, path):
    # Windows line endings are not a change to the code, so they must not alter the hashes.
    return (Path(root) / path).read_bytes().replace(b"\r\n", b"\n")

def role(path):
    p = PurePosixPath(path)
    if p.name == "pyproject.toml" or re.fullmatch(r"requirements.*\.txt", p.name):
        return "manifest"
    if p.suffix != ".py":
        return "unsupported"
    if ({"tests", "test"} & set(p.parts[:-1]) or p.name == "conftest.py"
            or p.name.startswith("test_") or p.name.endswith("_test.py")):
        return "test"
    return "source"


def container_dirs(source_paths):
    """Directories that hold Python files, or are inside one that does.

    This skips wrappers such as `src/`, so that the packages inside become continents.
    """
    direct = {PurePosixPath(p).parent for p in source_paths} - {PurePosixPath(".")}
    ancestors = {d for p in source_paths for d in PurePosixPath(p).parents}
    return {str(d) for d in ancestors if d in direct or direct & set(d.parents)}


def parent_dir(path, containers):
    parent = str(PurePosixPath(path).parent)
    return parent if parent in containers else None


def module_symbol_id(path, containers):
    p = PurePosixPath(path)
    return str(p.parent) if p.name == "__init__.py" and str(p.parent) in containers else path


def directory_symbol(directory, containers):
    return make_symbol(directory, parent_dir(directory, containers), "container", "package",
                       PurePosixPath(directory).name)


def is_local(name, path, containers, known):
    """Could `import name` in this file find something in the repository?"""
    roots = set(PurePosixPath(path).parents)
    roots |= {PurePosixPath(c).parent for c in containers if not parent_dir(c, containers)}
    return any(str(r / name) in known or str(r / f"{name}.py") in known for r in roots)


# --- One file ----------------------------------------------------------------------------

@functools.lru_cache(maxsize=50_000)
def analyse_file(path, source, module_id, test):
    """Return (symbols, imported packages, problem). The module's symbol comes first.

    Depends only on its arguments, so files that two snapshots share are analysed once.
    """
    module = make_symbol(module_id, None, "container", "module", PurePosixPath(path).stem, path, test)
    module["spans"] = [[1, source.count(b"\n") + 1]]
    module["hashes"] = {"text": digest(source), "signature": "", "body": digest(source)}
    try:
        source.decode("utf-8")
    except UnicodeDecodeError as error:
        line = source.count(b"\n", 0, error.start) + 1
        return [module], (), {"line": line, "message": "Not valid UTF-8"}
    tree = tree_sitter.Parser(LANGUAGE).parse(source)
    if tree.root_node.has_error:
        return [module], (), {"line": first_error(tree.root_node), "message": "Syntax error"}

    definitions = Definitions(module, path, test)
    definitions.add_scope(module, tree.root_node)
    symbols = definitions.finish()
    imported = imports(tree.root_node)
    add_security(symbols, definitions.ranges, tree.root_node, imported)
    packages = {target.partition(".")[0] for target in imported.values()}
    packages -= sys.stdlib_module_names | {""}
    return symbols, tuple(sorted(packages)), None


def has_code(source):
    """Does a file do anything, beyond comments and a docstring?"""
    body = tree_sitter.Parser(LANGUAGE).parse(source).root_node.named_children
    return any(node.type != "comment" and not is_docstring(node) for node in body)


def make_symbol(id, parent, kind, term, name, file=None, test=False):
    return {"id": id, "parent": parent, "kind": kind, "term": term, "name": name, "file": file, "spans": [],
            "test": test, "constant": False,
            "hashes": {"text": "", "signature": "", "body": ""}, "security": []}


class Definitions:
    """Collects the symbols of one file.

    Definitions that share a name, such as overloads and property setters, become one
    symbol. That keeps IDs free of counters, which would shift as code is added.
    """

    def __init__(self, module, path, test):
        self.module, self.path, self.test = module, path, test
        self.symbols = {module["id"]: module}
        self.parts = defaultdict(lambda: {"text": [], "signature": [], "body": []})
        self.ranges = []  # (start byte, end byte, id)

    def add_scope(self, owner, body, signature=()):
        """Add everything defined in a module or class, then the owner's leftover code."""
        inner = []
        for statement in statements(body):
            inner += self.add_statement(owner, statement)
        inside = {node.id for node in inner}
        text = b"".join(own_text(body, inner).split())
        self.add_parts(owner["id"], text, signature, normalised(body, inside))

    def add_statement(self, owner, statement):
        """Add the symbols one statement defines. Return its node if it defines any."""
        definition = statement
        if statement.type == "decorated_definition":
            definition = statement.child_by_field_name("definition")
        if definition.type in DEFINITIONS:
            self.add_definition(owner, statement, definition)
            return [statement]
        if statement.type == "type_alias_statement":
            name = statement.child_by_field_name("left").text.decode().partition("[")[0]
            symbol = self.symbol(owner, name.strip(), "value", "type alias", statement)
            self.add_parts(symbol["id"], statement.text, normalised(statement), ())
            return [statement]
        if statement.type == "expression_statement":
            assignment = statement.named_children[0] if statement.named_children else None
            if assignment is not None and assignment.type == "assignment":
                return self.add_assignment(owner, statement, assignment)
        return []

    def add_definition(self, owner, statement, definition):
        name = definition.child_by_field_name("name").text.decode()
        body = definition.child_by_field_name("body")
        header = [n for n in statement.children if n.type == "decorator"]
        header += [n for n in definition.children if n != body and n.type != "identifier"]
        signature = [token for node in header for token in normalised(node)]
        if definition.type == "class_definition":
            symbol = self.symbol(owner, name, "type", "class", statement)
            symbol.update(kind="type", term="class")  # wins over other definitions of the name
            self.add_scope(symbol, body, signature)
        else:
            symbol = self.symbol(owner, name, "callable", callable_term(owner, header), statement)
            self.add_parts(symbol["id"], statement.text, signature, normalised(body))

    def add_assignment(self, owner, statement, assignment):
        targets, annotation, value = [], (), assignment
        while value is not None and value.type == "assignment":
            targets.append(value.child_by_field_name("left"))
            annotation = value.child_by_field_name("type") or annotation
            value = value.child_by_field_name("right")
        names = [n.text.decode() for target in targets for n in assigned_names(target)]
        for name in names:
            term = "attribute" if owner["kind"] == "type" else "variable"
            symbol = self.symbol(owner, name, "value", term, statement)
            final = annotation and b"Final" in annotation.text
            if CONSTANT_NAME.fullmatch(name) or final:
                symbol.update(constant=True, term="constant")
            self.add_parts(symbol["id"], statement.text,
                           normalised(annotation) if annotation else (),
                           normalised(value) if value else ())
        return [statement] if names else []

    def symbol(self, owner, name, kind, term, node):
        separator = "::" if owner is self.module else "."
        id = f"{owner['id']}{separator}{name}"
        if id not in self.symbols:
            self.symbols[id] = make_symbol(id, owner["id"], kind, term, name, self.path, self.test)
        self.symbols[id]["spans"].append([node.start_point.row + 1, node.end_point.row + 1])
        self.ranges.append((node.start_byte, node.end_byte, id))
        return self.symbols[id]

    def add_parts(self, id, text, signature, body):
        self.parts[id]["text"].append(text)
        self.parts[id]["signature"].append("\0".join(signature).encode())
        self.parts[id]["body"].append("\0".join(body).encode())

    def finish(self):
        for id, parts in self.parts.items():
            self.symbols[id]["hashes"] = {k: digest(b"\1".join(v)) for k, v in parts.items()}
        return list(self.symbols.values())


# --- Reading the syntax tree -------------------------------------------------------------

def statements(body):
    """Statements in a module or class body, looking inside `if`, `try` and `with`."""
    for node in body.named_children:
        if node.type == "if_statement" and b"__name__" in node.child_by_field_name("condition").text:
            continue  # `if __name__ == "__main__"` is the module's own code
        if node.type in TRANSPARENT:
            yield from statements(node)
        else:
            yield node


def callable_term(owner, header):
    if owner["kind"] != "type":
        return "function"
    decorators = {node.text for node in header if node.type == "decorator"}
    return "property" if decorators & {b"@property", b"@cached_property",
                                       b"@functools.cached_property"} else "method"


def assigned_names(target):
    if target.type == "identifier":
        return [target]
    if target.type in ("pattern_list", "tuple_pattern", "list_pattern", "list_splat_pattern"):
        return [name for child in target.named_children for name in assigned_names(child)]
    return []  # `a.b = 1` and `a[0] = 1` define nothing new


def own_text(body, inner):
    pieces, position = [], body.start_byte
    for node in inner:
        pieces.append(body.text[position - body.start_byte:node.start_byte - body.start_byte])
        position = node.end_byte
    return b"".join(pieces) + body.text[position - body.start_byte:]


def normalised(node, skip=frozenset()):
    """Yield tokens that change only when behaviour could change.

    Leaves out comments, docstrings, layout, quote style, redundant brackets and trailing
    commas. `skip` holds the IDs of nodes to leave out, used for child symbols.
    """
    kind = node.type
    if node.id in skip or kind in ("comment", "line_continuation", "string_end") or is_docstring(node):
        return
    if kind == "parenthesized_expression":
        for child in node.named_children:
            yield from normalised(child, skip)
    elif kind == "string_start":
        yield node.text.decode().rstrip("\"'").lower()
    elif kind == "string_content":
        yield node.text.decode().replace("\\'", "'").replace('\\"', '"')
    elif not node.children:
        if kind not in (",", "(", ")", ";"):
            yield node.text.decode()
    else:
        yield f"<{SAME_AS.get(kind, kind)}"
        for child in node.children:
            yield from normalised(child, skip)
        if kind == "subscript" and len(node.named_children) == 2 and node.children[-2].type == ",":
            yield ","  # x[1,] is not x[1]
        yield ">"


def is_docstring(node):
    return (node.type == "expression_statement" and len(node.named_children) == 1
            and node.named_children[0].type == "string"
            and all(c.type != "interpolation" for c in node.named_children[0].children))


def first_error(node):
    """Line of the first syntax error at or below a node that has one."""
    for child in node.children:
        if child.is_error or child.is_missing:
            return child.start_point.row + 1
        if child.has_error:
            return first_error(child)
    return node.start_point.row + 1


def descendants(node, kinds):
    if node.type in kinds:
        yield node
    for child in node.named_children:
        yield from descendants(child, kinds)


def imports(root):
    """Map each imported local name to its dotted origin. Relative imports are left out."""
    found = {}
    for node in descendants(root, {"import_statement", "import_from_statement"}):
        module = node.child_by_field_name("module_name")
        if module is not None and module.type == "relative_import":
            continue
        prefix = module.text.decode() + "." if module is not None else ""
        if any(child.type == "wildcard_import" for child in node.children):
            found[prefix + "*"] = prefix + "*"
        for item in node.children_by_field_name("name"):
            if item.type == "aliased_import":
                origin = item.child_by_field_name("name").text.decode()
                found[item.child_by_field_name("alias").text.decode()] = prefix + origin
            elif prefix:
                found[item.text.decode()] = prefix + item.text.decode()
            else:  # `import a.b` binds `a`
                top = item.text.decode().partition(".")[0]
                found[top] = top
    return found


def add_security(symbols, ranges, root, imported):
    by_id = {symbol["id"]: symbol for symbol in symbols}
    for call in descendants(root, {"call"}):
        for rule, message in security.check_call(call, imported):
            around = [r for r in ranges if r[0] <= call.start_byte < r[1]]
            innermost = min(around, key=lambda r: r[1] - r[0])[2] if around else symbols[0]["id"]
            by_id[innermost]["security"].append(
                {"rule": rule, "message": message, "line": call.start_point.row + 1})
    for symbol in symbols[1:]:
        if finding := security.check_name(symbol["name"]):
            symbol["security"].append(
                {"rule": finding[0], "message": finding[1], "line": symbol["spans"][0][0]})


# --- Dependencies ------------------------------------------------------------------------

def manifest_dependencies(path, source):
    """Return (package names, problem)."""
    if path.endswith(".txt"):
        lines = source.decode("utf-8", "replace").splitlines()
        wanted = [line for line in lines if re.match(r"\s*[A-Za-z0-9]", line)]
    else:
        try:
            data = tomllib.loads(source.decode("utf-8"))
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
            return [], {"line": 1, "message": f"Invalid TOML: {error}"}
        project, poetry = data.get("project", {}), data.get("tool", {}).get("poetry", {})
        groups = [project.get("dependencies", []), *project.get("optional-dependencies", {}).values(),
                  *data.get("dependency-groups", {}).values(), poetry.get("dependencies", {}),
                  *(g.get("dependencies", {}) for g in poetry.get("group", {}).values())]
        wanted = [w for group in groups for w in group if isinstance(w, str) and w != "python"]
    names = {normalise(re.match(r"\s*([\w.-]*)", w)[1]) for w in wanted}
    return sorted(names - {""}), None


def normalise(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def digest(data):
    return hashlib.blake2b(data, digest_size=8).hexdigest()
