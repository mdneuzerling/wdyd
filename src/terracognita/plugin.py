"""Run the language plugin and check what it says."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import fastjsonschema

# The one place the core names a plugin. -P keeps the current directory off the import path.
COMMAND = [sys.executable, "-P", "-m", "terracognita_python"]

SCHEMA = json.loads(Path(__file__).with_name("schema.json").read_text())
VALIDATORS = {
    op: fastjsonschema.compile({**reply, "$schema": SCHEMA["$schema"],
                                "definitions": SCHEMA["definitions"]})
    for op, reply in SCHEMA["replies"].items()
}


class PluginError(Exception):
    pass


class Plugin:
    def __init__(self, command=COMMAND):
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
