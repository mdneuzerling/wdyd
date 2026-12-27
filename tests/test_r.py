import pytest

from terracognita import plugin as plugins
from terracognita.world import World

pytest.importorskip("tree_sitter_r")  # an optional extra

FILES = {
    "DESCRIPTION": "Package: shop\nVersion: 1.0\nImports:\n    jsonlite (>= 1.0)\n",
    "R/prices.R": ("LIMIT <- 3\n\n#' Add up\ntotal <- function(items, extra = 0) {\n"
                   "  sum(items) + extra\n}\n\nshow <- function(x) UseMethod(\"show\")\n\n"
                   "show.till <- function(x) x\n\n"
                   "Till <- R6::R6Class(\"Till\", public = list(\n"
                   "  ring = function() self$open(),\n  open = function() LIMIT\n))\n"),
    "R/cart.R": ("cost <- function(thing) {\n  total <- 1\n  show(thing)\n  Till$new()$ring()\n"
                 "  shop:::total(total)\n}\n\nwrap <- function(x) total(x)\n"),
    "tests/testthat/test-cart.R": "x <- wrap(1)\n",
    "tool.py": "def total(x):\n    return x\n",
}
PRICES = FILES["R/prices.R"]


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


def edges(lines):
    return {(e["source"], e["target"], e["kind"], e["confidence"]) for e in lines}


def test_symbols_are_in_files(world):
    symbols = world().diff["symbols"]
    assert {(i, s["term"]) for i, s in symbols.items() if i.startswith("R/")} == {
        ("R/:r", "folder"), ("R/prices.R", "file"), ("R/prices.R::LIMIT", "constant"),
        ("R/prices.R::total", "function"), ("R/prices.R::show", "function"),
        ("R/prices.R::show.till", "function"), ("R/prices.R::Till", "class"),
        ("R/prices.R::Till.ring", "method"), ("R/prices.R::Till.open", "method"),
        ("R/cart.R", "file"), ("R/cart.R::cost", "function"), ("R/cart.R::wrap", "function")}


def test_files_of_a_package_share_names(world):
    result = world().references()
    cost = "R/cart.R::cost"
    assert {(cost, "R/prices.R::show", "calls", "high"),
            (cost, "R/prices.R::Till", "uses", "high"),
            (cost, "R/prices.R::Till.ring", "calls", "low"),
            (cost, "R/prices.R::total", "calls", "high"),  # by `shop:::`
            ("R/cart.R::wrap", "R/prices.R::total", "calls", "high"),
            ("R/prices.R::show", "R/prices.R::show.till", "calls", "low"),
            ("R/prices.R::Till.ring", "R/prices.R::Till.open", "calls", "high"),
            } <= edges(result["lines"])
    assert not any("tool.py" in e["source"] + e["target"] for e in result["lines"])
    assert [(e["source"], e["target"]) for e in result["modules"]] == [("R/cart.R", "R/prices.R")]


def test_sourced_scripts(world):
    built = world(files={"lib.R": "go <- function() 1\n",
                         "run.R": 'source("lib.R")\nmain <- function() go()\n'})
    assert ("run.R::main", "lib.R::go", "calls", "high") in edges(built.references()["lines"])


def test_removed_but_still_referenced(world):
    built = world({"R/prices.R": PRICES.replace("total <- function", "add_up <- function")})
    result = built.references()
    assert result["symbols"]["R/cart.R::wrap"]["state"] == "red"
    assert result["removed"][0]["state"] == "red"


@pytest.mark.parametrize("old, new", [
    ("LIMIT <- 3", "LIMIT <- 4"),
    ("extra = 0", "extra = 1"),
    ("sum(items) + extra", "sum(items)"),
    ("ring = function()", "ring = function(times)"),
    ('R6Class("Till", ', 'R6Class("Till", inherit = Base, '),
    ("show.till <- function(x) x", "show.till <- function(x) x\nprint(1)"),
    ('UseMethod("show")', 'UseMethod("print")'),
])
def test_every_edit_turns_something_orange_or_red(world, old, new):
    symbols = world({"R/prices.R": PRICES.replace(old, new)}).diff["symbols"]
    assert any(s["state"] != "grey" for s in symbols.values())


@pytest.mark.parametrize("old, new", [
    ("#' Add up", "#' Add them all up"),
    ('UseMethod("show")', "UseMethod('show')"),
    ("total <- function(items, extra = 0) {", "total <- function(items,\n    extra = 0) {"),
])
def test_comments_and_formatting_are_negligible(world, old, new):
    symbols = world({"R/prices.R": PRICES.replace(old, new)}).diff["symbols"]
    assert {s["state"] for s in symbols.values()} == {"grey"}


def test_dependencies_and_security(world):
    built = world({"R/cart.R": FILES["R/cart.R"].replace(
        "show(thing)", "library(dplyr)\n  jsonlite::toJSON(thing)\n  system(thing)\n"
                       "  utils::head(shop::total(1))")})
    reasons = built.diff["symbols"]["R/cart.R"]["reasons"]
    assert [r for r in reasons if r.startswith("New dependency")] == ["New dependency: dplyr"]
    assert "Security: Runs another program" in built.diff["symbols"]["R/cart.R::cost"]["reasons"]


def test_links(world):
    result = world().source("R/cart.R::cost")
    assert {part[2] for r in result["rows"] for part in r["parts"] if len(part) == 3} == {
        "R/prices.R::show", "R/prices.R::Till", "R/prices.R::total"}


def test_r_is_left_out_if_not_installed(repo, monkeypatch):
    monkeypatch.setattr(plugins, "find_spec", lambda name: None)
    repo.commit(FILES)
    repo.write({"R/prices.R": PRICES + "\nmore <- 1\n", "tool.py": "def total(x):\n    return -x\n"})
    with plugins.Plugins() as without:
        world = World(1, repo.path, without)
        world.close()
    assert {s["language"] for s in world.diff["symbols"].values()} == {"python"}
    changed, = world.diff["files"]
    assert (changed["path"], changed["role"]) == ("R/prices.R", "unsupported")
