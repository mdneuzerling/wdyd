"""Run the language plugins, check what they say, and put their answers together."""

import json
import subprocess
import sys
import tempfile
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path

import fastjsonschema

# The one place the core names the plugins. -P keeps the current directory off the import path.
PACKAGES = ["terracognita_python", "terracognita_javascript", "terracognita_r"]

SCHEMA = json.loads(Path(__file__).with_name("schema.json").read_text())
VALIDATORS = {
    op: fastjsonschema.compile({**reply, "$schema": SCHEMA["$schema"],
                                "definitions": SCHEMA["definitions"]})
    for op, reply in SCHEMA["replies"].items()
}


class PluginError(Exception):
    pass


def commands():
    """How to run each plugin. One whose package `NEEDS` something not installed is left out."""
    needs = {package: getattr(import_module(package), "NEEDS", None) for package in PACKAGES}
    return [[sys.executable, "-P", "-m", package] for package, needed in needs.items()
            if not needed or find_spec(needed)]


class Plugin:
    def __init__(self, command):
        self.command = command
        self.directory = tempfile.TemporaryDirectory(prefix="terracognita-plugin-")
        self.process = None

    def request(self, op, **arguments):
        if self.process is None or self.process.poll() is not None:
            # Started outside the repository, so its files cannot shadow imports.
            self.process = subprocess.Popen(
                self.command, cwd=self.directory.name, text=True, encoding="utf-8",
                stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.process.stdin.write(json.dumps({"op": op, **arguments}) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise PluginError("the plugin stopped without replying")
        reply = json.loads(line)
        if "error" in reply:
            raise PluginError(reply["error"])
        try:
            VALIDATORS[op](reply)
        except fastjsonschema.JsonSchemaValueException as error:
            raise PluginError(f"invalid {op} reply: {error.message}") from None
        return reply

    def close(self):
        if self.process:
            self.process.stdin.close()
            self.process.wait()
            self.process.stdout.close()
        self.directory.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        self.close()


class Plugins:
    """Every plugin, asked as if it were one.

    Each is sent every file and answers for its own language only, so nothing that one
    finds can refer to what another finds.
    """

    def __init__(self):
        self.plugins = [Plugin(command) for command in commands()]
        self.languages = []

    def request(self, op, **arguments):
        replies = [plugin.request(op, **arguments) for plugin in self.plugins]
        if op == "describe":
            self.languages = [reply["language"] for reply in replies]
            return {"icons": {suffix: {"label": r["label"], "icon": r["icon"]}
                              for r in replies for suffix in r["suffixes"]},
                    "without_imports": [r["language"] for r in replies
                                        if not r.get("imports", True)],
                    "ignore_dirs": sorted({d for r in replies for d in r["ignore_dirs"]})}
        if op != "structure":
            return {key: [item for reply in replies for item in reply[key]] for key in replies[0]}
        if not self.languages:
            self.request("describe")
        files, symbols, dependencies = {}, [], []
        for language, reply in zip(self.languages, replies):
            symbols += [{**s, "language": language} for s in reply["symbols"]]
            dependencies += [{**d, "language": language} for d in reply["dependencies"]]
            for file in reply["files"]:
                if file["role"] != "unsupported":
                    files[file["path"]] = file
                else:
                    files.setdefault(file["path"], file)
        return {"files": list(files.values()), "symbols": symbols, "dependencies": dependencies}

    def close(self):
        for plugin in self.plugins:
            plugin.close()

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        self.close()
