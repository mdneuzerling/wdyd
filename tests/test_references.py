import py_compile

import pytest

from terracognita import snapshot
from terracognita.plugin import Plugins
from terracognita.world import World

FILES = {
    "shop/__init__.py": "",
    "shop/prices.py": "def total(items):\n    return sum(items)\n\n\ndef tax(x):\n    return x\n",
    "shop/cart.py": ("from shop.prices import total\n\n\nclass Cart:\n"
                     "    def cost(self):\n        return total(self.items)\n"),
    "tests/test_prices.py": ("from shop.prices import tax\n\n\n"
                             "def test_tax():\n    assert tax(1)\n"),
}
PRICES = FILES["shop/prices.py"]
CART = FILES["shop/cart.py"]


@pytest.fixture
def trace(repo, plugin):
    worlds = []

    def run(changes):
        repo.commit(FILES)
        repo.write(changes)
        worlds.append(World(1, repo.path, plugin))
        return worlds[-1], worlds[-1].references()

    yield run
    for world in worlds:
        world.close()


def edges(lines):
    return {(e["source"], e["target"], e["kind"], e["confidence"]) for e in lines}


def test_lines_for_changed_symbols(trace):
    _, result = trace({"shop/prices.py": PRICES.replace("sum(items)", "sum(items) + 0")})
    assert ("shop/cart.py::Cart.cost", "shop/prices.py::total", "calls", "high") in edges(
        result["lines"])


def test_lines_between_unchanged_objects_are_sent_too(trace):
    _, result = trace({})
    [line] = [e for e in result["lines"] if e["source"] == "shop/cart.py::Cart.cost"]
    assert (line["changed"], line["objects"]) == (False, True)


def test_one_line_between_modules_that_depend_on_each_other(trace):
    _, result = trace({"other/__init__.py": "",
                       "other/use.py": "from shop.prices import tax, total\n"})
    assert {(e["source"], e["target"]) for e in result["modules"]} == {
        ("shop/cart.py", "shop/prices.py"), ("other/use.py", "shop/prices.py")}


def test_removed_but_still_referenced(trace):
    _, result = trace({"shop/prices.py": "def tax(x):\n    return x\n"})
    [removed] = result["removed"]
    assert removed["state"] == "red"
    assert result["symbols"]["shop/cart.py::Cart.cost"]["state"] == "red"
    assert result["symbols"]["shop/cart.py"]["state"] == "red"  # its import is broken too


def test_moved_with_imports_updated_is_not_urgent(trace):
    _, result = trace({
        "shop/prices.py": "def tax(x):\n    return x\n",
        "shop/sums.py": "def total(items):\n    return sum(items)\n",
        "shop/cart.py": CART.replace("shop.prices", "shop.sums"),
    })
    assert [r["state"] for r in result["removed"]] == ["grey"]
    assert result["symbols"]["shop/cart.py::Cart.cost"]["state"] == "grey"


def test_a_test_still_using_removed_code(trace):
    _, result = trace({"shop/prices.py": PRICES.partition("\n\ndef tax")[0]})
    assert result["removed"][0]["state"] == "red"
    [entry] = [f for f in result["files"] if f["path"] == "tests/test_prices.py"]
    assert entry["state"] == "red"


def test_compiled_code_in_the_repository_is_never_run(trace, tmp_path):
    marker = tmp_path / "ran"
    source = tmp_path / "trap.py"
    source.write_text(f"open({str(marker)!r}, 'w').close()\ndef go(): pass\n")
    py_compile.compile(str(source), cfile=str(tmp_path / "repo" / "trap.pyc"))
    world, _ = trace({"shop/use.py": "import trap\n\n\ndef f():\n    return trap.go()\n"})
    assert not marker.exists()


def test_answers_for_unchanged_files_follow_a_change_elsewhere(repo):
    repo.commit(FILES)
    with Plugins() as plugin:
        def trace():
            world = World(1, repo.path, plugin)
            result = world.references()
            world.close()
            return edges(result["lines"])

        before = ("shop/cart.py::Cart.cost", "shop/prices.py::total", "calls", "high")
        assert before in trace()
        # The definition moves, and the file that calls it stays as it was.
        repo.write({"shop/sums.py": "def total(items):\n    return sum(items)\n",
                    "shop/prices.py": "from shop.sums import total\n"})
        reused = trace()
    with Plugins() as plugin:
        assert reused == trace()
    assert before not in reused
