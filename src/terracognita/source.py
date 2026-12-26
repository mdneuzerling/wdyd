"""The text of one definition, old against new, as a unified diff."""

import difflib

from pygments.lexers import TextLexer, get_lexer_for_filename
from pygments.token import Comment, Keyword, Name, Number, Operator, String
from pygments.util import ClassNotFound

# What Pygments calls things -> the few kinds that the theme has colours for.
KINDS = ((Comment, "comment"), (Keyword, "keyword"), (Operator.Word, "keyword"),
         (String, "string"), (Number, "number"), (Name.Function, "name"), (Name.Class, "name"),
         (Name.Decorator, "name"), (Name.Builtin, "builtin"))

LIMIT = 5000  # rows; past this a window is too long to be useful
MAX_BYTES = 1_000_000  # a bigger file is slow to compare and colour, so it is not shown
GAP = b"\0gap"  # stands between the parts of a definition that is given more than once


def highlight(data, path):
    """Each line of a file as [[kind, text], ...], with a lexer chosen by the file's name.

    The whole file is read at once, so that a string over many lines is still seen as one.
    """
    try:
        lexer = get_lexer_for_filename(path, stripnl=False)
    except ClassNotFound:
        lexer = TextLexer(stripnl=False)
    result = [[]]
    for token, value in lexer.get_tokens(data.decode("utf-8", "replace")):
        kind = next((kind for family, kind in KINDS if token in family), None)
        for index, piece in enumerate(value.split("\n")):
            if index:
                result.append([])
            if not piece:
                continue
            if result[-1] and result[-1][-1][0] == kind:
                result[-1][-1][1] += piece
            else:
                result[-1].append([kind, piece])
    return result


def lines(data, spans, path):
    """[(line number, text, parts)] for the lines inside `spans`, with a GAP between spans."""
    every = data.splitlines()  # bytes split where line numbers are counted from
    coloured = highlight(data, path)
    found = []
    for first, last in spans:
        if found:
            found.append((None, GAP, []))
        found += zip(range(first, last + 1), every[first - 1:last], coloured[first - 1:last])
    return found


def whole(data, path):
    """Every line of a file, as `lines` gives them."""
    return lines(data, [[1, len(data.splitlines())]], path)


def rows(old, new):
    """Compare two results of `lines`. Each row is {mark, old, new, text, parts}."""
    matcher = difflib.SequenceMatcher(
        a=[line[1] for line in old], b=[line[1] for line in new], autojunk=False)
    result = []
    for operation, a1, a2, b1, b2 in matcher.get_opcodes():
        if operation == "equal":
            result += [row(" ", o, n) for o, n in zip(old[a1:a2], new[b1:b2])]
        else:  # like Git, everything taken out comes before everything put in
            result += [row("-", line, (None, *line[1:])) for line in old[a1:a2]]
            result += [row("+", (None, *line[1:]), line) for line in new[b1:b2]]
    return result


def row(mark, old, new):
    if new[1] == GAP:
        return {"mark": "gap", "old": None, "new": None, "text": "", "parts": []}
    return {"mark": mark, "old": old[0], "new": new[0], "text": new[1].decode("utf-8", "replace"),
            "parts": new[2]}
