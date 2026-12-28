"""Which JavaScript counts as security-sensitive. Edit the tables to taste."""

import re

# Calls, by dotted name. A trailing ".*" matches everything below it.
CALLS = {
    "dynamic-code": ("Runs code built at run time", ["eval", "Function", "vm.*"]),
    "subprocess": ("Runs another program", ["child_process.*"]),
    "cryptography": (
        "Uses cryptography",
        ["crypto.*", "bcrypt.*", "bcryptjs.*", "jsonwebtoken.*", "jose.*"],
    ),
    "html": ("Writes raw HTML, which can run code", ["document.write", "document.writeln"]),
}
RAW_HTML = {"innerHTML", "outerHTML", "insertAdjacentHTML", "dangerouslySetInnerHTML"}

_CALL_PATTERNS = [
    (rule, message, re.compile("|".join(re.escape(n).replace(r"\*", ".*") for n in names)))
    for rule, (message, names) in CALLS.items()
]


def check(node, imported):
    """Yield (rule, message) for a tree-sitter node.

    `imported` maps local names to what they were imported from, so that
    `import {exec as run} from "node:child_process"; run()` is still recognised.
    """
    if node.type in ("call_expression", "new_expression"):
        function = node.child_by_field_name("function" if node.type == "call_expression"
                                            else "constructor")
        first, _, rest = function.text.decode().replace("?.", ".").partition(".")
        dotted = imported.get(first, first) + ("." + rest if rest else "")
        for rule, message, pattern in _CALL_PATTERNS:
            if pattern.fullmatch(dotted):
                yield rule, message
        arguments = node.child_by_field_name("arguments")
        values = arguments.named_children if arguments else []
        method = dotted.rpartition(".")[2]
        if method in ("setTimeout", "setInterval") and values and values[0].type == "string":
            yield "dynamic-code", "Runs code built at run time"
        if method == "insertAdjacentHTML":
            yield "html", "Writes raw HTML, which can run code"
        if method in ("query", "execute") and values:
            query = values[0]
            built = query.type == "binary_expression" or query.type == "template_string" and any(
                c.type == "template_substitution" for c in query.children)
            if built:
                yield "sql", "Builds a database query from pieces"
    elif node.type in ("assignment_expression", "augmented_assignment_expression"):
        left = node.child_by_field_name("left")
        if left.type == "member_expression":
            if left.child_by_field_name("property").text.decode() in RAW_HTML:
                yield "html", "Writes raw HTML, which can run code"
    elif node.type == "jsx_attribute":
        if node.named_children[0].text.decode() in RAW_HTML:
            yield "html", "Writes raw HTML, which can run code"
    elif node.type == "pair":
        if node.text.replace(b" ", b"") == b"rejectUnauthorized:false":
            yield "tls", "Turns off certificate checks"
