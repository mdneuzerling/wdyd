"""Which R counts as security-sensitive. Edit the tables to taste."""

import re

# Calls, by name, with or without their package. A trailing ".*" matches everything below it.
CALLS = {
    "dynamic-code": ("Runs code built at run time", ["eval", "evalq", "eval.parent"]),
    "subprocess": ("Runs another program",
                   ["system", "system2", "shell", "pipe", "processx::.*", "callr::.*",
                    "sys::exec_.*"]),
    "deserialise": ("Loads data in a way that can run code",
                    ["unserialize", "readRDS", "read_rds", "load"]),
    "cryptography": ("Uses cryptography", ["digest::.*", "openssl::.*", "sodium::.*"]),
}
QUERIES = {"dbGetQuery", "dbExecute", "dbSendQuery", "dbSendStatement"}
BUILDERS = {"paste", "paste0", "sprintf", "glue", "str_c"}

_CALL_PATTERNS = [(rule, message, re.compile("|".join(names)))
                  for rule, (message, names) in CALLS.items()]


def check(function, arguments):
    """Yield (rule, message) for a call.

    `function` is the name called, such as "system" or "openssl::sha256". `arguments` are
    (name or None, value node) pairs.
    """
    bare = function.rpartition(":")[2]
    for rule, message, pattern in _CALL_PATTERNS:
        if pattern.fullmatch(function) or pattern.fullmatch(bare):
            yield rule, message
    values = [value for _, value in arguments]
    if bare == "parse" and any(name == "text" for name, _ in arguments):
        yield "dynamic-code", "Runs code built at run time"
    if bare == "source" and values and values[0].text.lstrip(b"\"'").startswith(b"http"):
        yield "dynamic-code", "Runs code fetched from the network"
    if any(name in ("ssl_verifypeer", "ssl_verifyhost") and value.text in (b"0", b"0L", b"FALSE")
           for name, value in arguments):
        yield "tls", "Turns off certificate checks"
    if bare in QUERIES and any(
            value.type == "call"
            and value.child_by_field_name("function").text.decode().rpartition(":")[2] in BUILDERS
            for value in values):
        yield "sql", "Builds a database query from pieces"
