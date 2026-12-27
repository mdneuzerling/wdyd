"""The R plugin. See docs/plugin-schema.md for the protocol. R itself is never needed."""

from pathlib import Path

from terracognita_plugin import data_uri, serve

from .references import links, references
from .structure import structure

IGNORE_DIRS = ["renv", "packrat"]
# The R logo, unaltered. (c) 2016 The R Foundation, CC BY-SA 4.0.
ICON = data_uri(Path(__file__).with_name("icon.svg"))


def answer(request):
    match request["op"]:
        case "describe":
            return {"schema_version": 1, "language": "r", "label": "R", "suffixes": ["r"],
                    "icon": ICON, "imports": False, "ignore_dirs": IGNORE_DIRS}
        case "structure":
            return structure(request["root"], request["files"])
        case "references":
            return references(request["root"], request["files"], request["symbols"],
                              request.get("gone", []))
        case "links":
            return links(request["root"], request["files"], request["paths"])
        case other:
            raise ValueError(f"unknown request: {other}")


if __name__ == "__main__":
    serve(answer)
