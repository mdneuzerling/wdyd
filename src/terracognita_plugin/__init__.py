"""What language plugins share: the request loop and the building of symbols.

See docs/plugin-schema.md for the protocol.
"""

import base64
import hashlib
import json
import re
import sys
import traceback
from collections import defaultdict
from pathlib import Path, PurePosixPath


def serve(answer):
    """Reply to each request on stdin with `answer(request)`."""
    replies, sys.stdout = sys.stdout, sys.stderr  # stray prints must not corrupt replies
    for line in sys.stdin:
        try:
            reply = answer(json.loads(line))
        except Exception as error:
            traceback.print_exc()
            reply = {"error": f"{type(error).__name__}: {error}"}
        replies.write(json.dumps(reply) + "\n")
        replies.flush()


def data_uri(file):
    """An image file as a URI that a page can show."""
    kind = {".svg": "image/svg+xml", ".png": "image/png"}[file.suffix]
    return f"data:{kind};base64,{base64.b64encode(file.read_bytes()).decode()}"


def read_source(root, path):
    # Windows line endings are not a change to the code, so they must not alter the hashes.
    return (Path(root) / path).read_bytes().replace(b"\r\n", b"\n")


def digest(data):
    return hashlib.blake2b(data, digest_size=8).hexdigest()


def container_dirs(source_paths):
    """Directories that hold source files, or are inside one that does.

    This skips wrappers such as `src/`, so that what is inside becomes continents.
    """
    direct = {PurePosixPath(p).parent for p in source_paths} - {PurePosixPath(".")}
    ancestors = {d for p in source_paths for d in PurePosixPath(p).parents}
    return {str(d) for d in ancestors if d in direct or direct & set(d.parents)}


def make_symbol(id, parent, kind, term, name, file=None, test=False):
    return {"id": id, "parent": parent, "kind": kind, "term": term, "name": name, "file": file,
            "spans": [], "test": test, "constant": False,
            "hashes": {"text": "", "signature": "", "body": ""}, "security": []}


class Collector:
    """Collects the symbols of one file.

    Definitions that share a name, such as overloads and property setters, become one
    symbol. That keeps IDs free of counters, which would shift as code is added.
    """

    def __init__(self, module, path, test):
        self.module, self.path, self.test = module, path, test
        self.symbols = {module["id"]: module}
        self.parts = defaultdict(lambda: {"text": [], "signature": [], "body": []})
        self.ranges = []  # (start byte, end byte, id)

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

    def add_finding(self, byte, line, rule, message):
        """Give a security finding to the innermost symbol holding this byte."""
        around = [r for r in self.ranges if r[0] <= byte < r[1]]
        innermost = min(around, key=lambda r: r[1] - r[0])[2] if around else self.module["id"]
        self.symbols[innermost]["security"].append(
            {"rule": rule, "message": message, "line": line})

    def finish(self):
        for id, parts in self.parts.items():
            self.symbols[id]["hashes"] = {k: digest(b"\1".join(v)) for k, v in parts.items()}
        return list(self.symbols.values())


def own_text(body, inner):
    """The text of a node without the `inner` nodes."""
    pieces, position = [], body.start_byte
    for node in inner:
        pieces.append(body.text[position - body.start_byte:node.start_byte - body.start_byte])
        position = node.end_byte
    return b"".join(pieces) + body.text[position - body.start_byte:]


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


# Words that mark a symbol as handling credentials or access.
ACCESS_WORDS = {
    "auth", "authenticate", "authentication", "authorise", "authorize", "authorisation",
    "authorization", "credential", "credentials", "csrf", "jwt", "login", "logout", "oauth",
    "passwd", "password", "passwords", "permission", "permissions", "secret", "secrets",
}
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")


def add_access_findings(symbols):
    """Flag symbols, other than modules, whose names suggest access control."""
    for symbol in symbols:
        if symbol["term"] != "module" and ACCESS_WORDS & {
                word.lower() for word in _WORD.findall(symbol["name"])}:
            symbol["security"].append(
                {"rule": "access", "message": "Named as handling credentials or access",
                 "line": symbol["spans"][0][0]})
