"""Request loop. See docs/plugin-schema.md for the protocol."""

import json
import sys
import traceback
import warnings

from .references import links, references
from .structure import structure

IGNORE_DIRS = ["__pycache__", "venv", "env", "node_modules", "build", "dist", "site-packages"]


def answer(request):
    match request["op"]:
        case "describe":
            return {"schema_version": 1, "language": "python", "ignore_dirs": IGNORE_DIRS}
        case "structure":
            return structure(request["root"], request["files"])
        case "references":
            return references(request["root"], request["files"], request["symbols"],
                              request.get("gone", []))
        case "links":
            return links(request["root"], request["files"], request["paths"])
        case other:
            raise ValueError(f"unknown request: {other}")


def main():
    # Jedi warns when it declines to load a compiled module, which is what we want of it.
    warnings.filterwarnings("ignore", category=UserWarning, module="jedi")
    replies, sys.stdout = sys.stdout, sys.stderr  # stray prints must not corrupt replies
    for line in sys.stdin:
        try:
            reply = answer(json.loads(line))
        except Exception as error:
            traceback.print_exc()
            reply = {"error": f"{type(error).__name__}: {error}"}
        replies.write(json.dumps(reply) + "\n")
        replies.flush()


if __name__ == "__main__":
    main()
