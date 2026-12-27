import pytest

from terracognita.world import World

FILES = {
    "web/prices.js": ("export const LIMIT = 3;\n\nexport function total(items) {\n"
                      "  return items.length;\n}\n\nexport const tax = (x) => x;\n\n"
                      "export class Till {\n  ring() { return this.open(); }\n"
                      "  open() { return LIMIT; }\n}\n"),
    "web/cart.js": ('import { Till, total as addUp } from "./prices.js";\n'
                    'import * as prices from "./prices.js";\n\n'
                    "export function cost(thing) {\n  const total = 1;\n  thing.ring();\n"
                    "  new Till().ring();\n  prices.tax(total);\n  return addUp([total]);\n}\n"),
    "web/cart.test.js": ('import { tax } from "./prices.js";\ntax(1);\n'),
    "web/vendor/lib.js": "function theirs() {}\n",
    "tool.py": "def total(x):\n    return x\n",
}
PRICES, CART = FILES["web/prices.js"], FILES["web/cart.js"]


@pytest.fixture
def world(repo, plugin):
    made = []

    def build(changes={}, files=FILES):
        repo.commit(files)
        repo.write(changes)
        made.append(World(1, repo.path, plugin))
        return made[-1]

    yield build
    for item in made:
        item.close()


def edges(result):
    return {(e["source"], e["target"], e["kind"], e["confidence"]) for e in result["lines"]}


def test_symbols(world):
    symbols = world().diff["symbols"]
    assert {(i, s["term"]) for i, s in symbols.items() if i.startswith("web/")} == {
        ("web/", "folder"), ("web/prices.js", "module"), ("web/prices.js::LIMIT", "constant"),
        ("web/prices.js::total", "function"), ("web/prices.js::tax", "function"),
        ("web/prices.js::Till", "class"), ("web/prices.js::Till.ring", "method"),
        ("web/prices.js::Till.open", "method"), ("web/cart.js", "module"),
        ("web/cart.js::cost", "function")}


def test_references_follow_imports_classes_and_modules(world):
    found = edges(world().references())
    cost = "web/cart.js::cost"
    assert {(cost, "web/prices.js::total", "calls", "high"),
            (cost, "web/prices.js::Till", "calls", "high"),
            (cost, "web/prices.js::Till.ring", "calls", "high"),
            (cost, "web/prices.js::Till.ring", "calls", "low"),
            (cost, "web/prices.js::tax", "calls", "high"),
            ("web/cart.js", "web/prices.js::total", "imports", "high"),
            ("web/prices.js::Till.ring", "web/prices.js::Till.open", "calls", "high")} - found == {
        (cost, "web/prices.js::Till.ring", "calls", "low")}  # one line, at its best confidence


def test_commonjs(world):
    found = edges(world(files={
        "a.js": "function go() {}\nmodule.exports = { go };\n",
        "b.js": 'const { go } = require("./a");\nfunction run() { go(); }\n'}).references())
    assert ("b.js::run", "a.js::go", "calls", "high") in found


def test_languages_are_not_joined(world):
    built = world({"web/prices.js": PRICES.replace("export function total", "export function sum")})
    result = built.references()
    assert not any("tool.py" in e["source"] + e["target"] for e in result["lines"])
    assert result["symbols"]["tool.py::total"]["state"] == "grey"


@pytest.mark.parametrize("change", [
    ("export function total", "export function sum"),  # renamed
    ("export function total", "function total"),  # no longer exported
])
def test_removed_but_still_referenced(world, change):
    built = world({"web/prices.js": PRICES.replace(*change)})
    result = built.references()
    assert result["symbols"]["web/cart.js::cost"]["state"] == (
        "red" if "sum" in change[1] else "grey")
    assert result["symbols"]["web/prices.js::total" if "sum" not in change[1]
                             else "web/prices.js::sum"]["state"] != "grey"


@pytest.mark.parametrize("old, new", [
    ("LIMIT = 3", "LIMIT = 4"),
    ("export const LIMIT", "const LIMIT"),
    ("items.length", "items.size"),
    ("total(items)", "total(items, more)"),
    ("(x) => x", "async (x) => x"),
    ("class Till {", "class Till extends Base {"),
    ("ring() {", "static ring() {"),
    ("return LIMIT; }", "return LIMIT; }\n  float = 1;"),
    ("export const tax", "import './x.js';\nexport const tax"),
    ("export const tax = (x) => x;", "export let tax = (x) => x;"),
    ("export class Till", "tax(2);\n\nexport class Till"),
])
def test_every_edit_turns_something_orange_or_red(world, old, new):
    symbols = world({"web/prices.js": PRICES.replace(old, new)}).diff["symbols"]
    assert any(s["state"] != "grey" for s in symbols.values())


def test_a_require_beside_a_definition_is_not_lost(world):
    built = world({"a.js": 'const x = require("y"), z = 1;\n'},
                  files={"a.js": 'const x = require("x"), z = 1;\n'})
    assert built.diff["symbols"]["a.js"]["state"] != "grey"


@pytest.mark.parametrize("old, new", [
    ("export const tax", "// about tax\nexport const tax"),
    ("(x) => x;", "x => x"),
])
def test_comments_and_formatting_are_negligible(world, old, new):
    symbols = world({"web/prices.js": PRICES.replace(old, new)}).diff["symbols"]
    assert {s["state"] for s in symbols.values()} == {"grey"}


def test_third_party_and_test_files_stay_off_the_globe(world):
    built = world({"web/vendor/lib.js": "function mine() {}\n",
                   "web/cart.test.js": "// nothing\n"})
    assert not any("vendor" in i or "test" in i for i in built.diff["symbols"])
    assert {(f["path"], f["role"]) for f in built.diff["files"]} == {
        ("web/vendor/lib.js", "unsupported"), ("web/cart.test.js", "test")}


def test_new_dependencies_and_security(world):
    built = world({"web/cart.js": 'import pad from "left-pad";\nimport fs from "node:fs";\n'
                                  + CART.replace("thing.ring();", "eval(thing);"),
                   "package.json": '{"dependencies": {"left-pad": "1"}}'})
    reasons = built.diff["symbols"]["web/cart.js"]["reasons"]
    assert "New dependency: left-pad" in reasons and "New dependency: fs" not in reasons
    assert any(r.startswith("Security") for r in built.diff["symbols"]["web/cart.js::cost"]["reasons"])
    assert [f["state"] for f in built.diff["files"]] == ["red"]


def test_links(world):
    result = world().source("web/cart.js::cost")
    assert {part[2] for r in result["rows"] for part in r["parts"] if len(part) == 3} == {
        "web/prices.js", "web/prices.js::Till", "web/prices.js::Till.ring",
        "web/prices.js::tax", "web/prices.js::total"}
