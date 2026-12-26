import pytest

from terracognita.world import World

FILES = {
    "shop/__init__.py": "",
    "shop/prices.py": ("LIMIT = 3\n\n\ndef total(items):\n    return sum(items)\n\n\n"
                       "class Till:\n    def ring(self):\n        return LIMIT\n"),
    "shop/cart.py": ("import json\nfrom shop.prices import Till, total as add_up\n\n\n"
                     "def cost(thing):\n    total = len(json.dumps(thing))  # total\n"
                     "    thing.ring()\n    Till().ring()\n    return add_up([total])\n"),
    "tests/test_cart.py": ("from shop.cart import cost\n\n\ndef helper():\n    return cost(1)\n\n\n"
                           "def test_cost():\n    assert helper()\n"),
}
CART = FILES["shop/cart.py"]


@pytest.fixture
def world(repo, plugin):
    made = []

    def build(changes={}):
        repo.commit(FILES)
        repo.write(changes)
        made.append(World(1, repo.path, plugin))
        return made[-1]

    yield build
    for item in made:
        item.close()


def linked(result):
    return [(r["mark"], part[1], part[2])
            for r in result["rows"] for part in r["parts"] if len(part) == 3]


def test_names_defined_in_the_project_are_linked(world):
    assert linked(world().source("shop/cart.py::cost")) == [
        (" ", "Till", "shop/prices.py::Till"),
        (" ", "ring", "shop/prices.py::Till.ring"),
        (" ", "add_up", "shop/prices.py::total"),
    ]  # not json, len, the local `total`, the comment, or `thing.ring`, which is a guess


def test_a_name_being_defined_is_not_linked(world):
    result = world().source("shop/prices.py")
    assert linked(result) == [(" ", "LIMIT", "shop/prices.py::LIMIT")]
    assert result["rows"][0]["parts"][0][1:] != ["LIMIT", "shop/prices.py::LIMIT"]


def test_removed_lines_are_linked_in_the_old_version(world):
    built = world({"shop/cart.py": CART.replace("    Till().ring()\n", "")})
    assert ("-", "Till", "shop/prices.py::Till") in linked(built.source("shop/cart.py::cost"))


def test_a_link_to_removed_code_can_be_opened(world):
    built = world({"shop/prices.py": "LIMIT = 3\n", "shop/cart.py": "x = 1\n"})
    target = {name: id for _, name, id in linked(built.source("shop/cart.py"))}["add_up"]
    assert {r["mark"] for r in built.source(target)["rows"]} == {"-"}


def test_tests_are_linked_and_can_be_opened(world):
    built = world({"tests/test_cart.py": FILES["tests/test_cart.py"] + "\n"})
    targets = {name: id for _, name, id in linked(built.file("tests/test_cart.py"))}
    assert targets["helper"] == "tests/test_cart.py::helper"
    assert built.source(targets["helper"])["rows"][0]["text"] == "def helper():"


def test_links_follow_edits_made_before_a_reload(world, repo, plugin):
    world()
    repo.write({"shop/cart.py": "\n\n" + CART})
    again = World(2, repo.path, plugin)
    assert ("+", "add_up", "shop/prices.py::total") not in linked(again.source("shop/cart.py"))
    assert len(linked(again.source("shop/cart.py::cost"))) == 3
    again.close()
