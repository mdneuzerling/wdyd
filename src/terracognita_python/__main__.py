"""The Python plugin. See docs/plugin-schema.md for the protocol."""

import warnings
from pathlib import Path

from terracognita_plugin import data_uri, serve

from .references import links, references
from .structure import structure

IGNORE_DIRS = ["__pycache__", "venv", "env", "node_modules", "build", "dist", "site-packages"]
# The official logo, unaltered. It is a trademark of the Python Software Foundation.
ICON = data_uri(Path(__file__).with_name("icon.png"))


def answer(request):
    match request["op"]:
        case "describe":
            return {"schema_version": 1, "language": "python", "label": "Python",
                    "suffixes": ["py"], "icon": ICON, "ignore_dirs": IGNORE_DIRS}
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
    serve(answer)


if __name__ == "__main__":
    main()
