"""Which Python code counts as security-sensitive. Edit the tables to taste."""

import re

# Calls, by dotted name. A trailing ".*" matches everything below it.
CALLS = {
    "dynamic-code": (
        "Runs code built at run time",
        ["eval", "exec", "compile", "__import__"],
    ),
    "subprocess": (
        "Runs another program",
        ["subprocess.*", "os.system", "os.popen", "os.exec*", "os.spawn*", "pty.spawn",
         "asyncio.create_subprocess_*"],
    ),
    "deserialise": (
        "Loads data in a way that can run code",
        ["pickle.load*", "pickle.Unpickler", "marshal.load*", "shelve.open", "dill.load*",
         "joblib.load", "yaml.load", "yaml.load_all", "yaml.unsafe_load*", "yaml.full_load*"],
    ),
    "cryptography": (
        "Uses cryptography",
        ["hashlib.*", "hmac.*", "secrets.*", "ssl.*", "cryptography.*", "jwt.*", "bcrypt.*",
         "passlib.*", "nacl.*"],
    ),
    "unsafe-files": (
        "Handles files in a way that can be exploited",
        ["tempfile.mktemp", "os.chmod", "shutil.unpack_archive"],
    ),
}

# Words that mark a symbol as handling credentials or access.
ACCESS_WORDS = {
    "auth", "authenticate", "authentication", "authorise", "authorize", "authorisation",
    "authorization", "credential", "credentials", "csrf", "jwt", "login", "logout", "oauth",
    "passwd", "password", "passwords", "permission", "permissions", "secret", "secrets",
}

_CALL_PATTERNS = [
    (rule, message, re.compile("|".join(re.escape(n).replace(r"\*", ".*") for n in names)))
    for rule, (message, names) in CALLS.items()
]
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
_BUILT_STRINGS = {"binary_operator", "call"}


def check_name(name):
    """Return (rule, message) if a symbol's name suggests access control, else None."""
    if ACCESS_WORDS & {word.lower() for word in _WORD.findall(name)}:
        return "access", "Named as handling credentials or access"
    return None


def check_call(call, imported):
    """Yield (rule, message) for a tree-sitter `call` node.

    `imported` maps local names to what they were imported from, so that
    `from subprocess import run as r; r()` is still recognised.
    """
    function = call.child_by_field_name("function")
    first, _, rest = function.text.decode().partition(".")
    dotted = imported.get(first, first) + ("." + rest if rest else "")
    for rule, message, pattern in _CALL_PATTERNS:
        if pattern.fullmatch(dotted):
            yield rule, message

    arguments = call.child_by_field_name("arguments")
    values = arguments.named_children if arguments else []
    if any(v.type == "keyword_argument" and v.text.replace(b" ", b"") == b"verify=False"
           for v in values):
        yield "tls", "Turns off certificate checks"
    method = dotted.rpartition(".")[2]
    if method == "extractall":
        yield "unsafe-files", "Unpacks an archive, which can write outside its folder"
    if method in ("execute", "executemany", "executescript") and values:
        query = values[0]
        formatted = query.type == "string" and any(
            c.type == "interpolation" for c in query.children)
        if formatted or query.type in _BUILT_STRINGS:
            yield "sql", "Builds a database query from pieces"
