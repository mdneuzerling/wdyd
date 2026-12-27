"""The JavaScript plugin. See docs/plugin-schema.md for the protocol."""

from pathlib import Path

from terracognita_plugin import data_uri, serve

from .references import links, references
from .structure import structure

IGNORE_DIRS = ["node_modules", "vendor", "build", "dist", "coverage"]
# Christopher Williams's logo, under the MIT licence that the file carries.
ICON = data_uri(Path(__file__).with_name("icon.svg"))


def answer(request):
    match request["op"]:
        case "describe":
            return {"schema_version": 1, "language": "javascript", "label": "JavaScript",
                    "suffixes": ["js", "mjs", "cjs"], "icon": ICON, "ignore_dirs": IGNORE_DIRS}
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
