import json
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest
from movement import add_function, add_module, codebase, measure, remove_module

from terracognita.layout import land, layout, neighbours


@pytest.fixture(scope="module")
def tree():
    return codebase()


@pytest.fixture(scope="module")
def result(tree):
    return layout(tree)


def continent(tree, id):
    while tree[id]["kind"] != "container":
        id = tree[id]["parent"]
    return id


def has_land(tree):
    """Everything except containers that only group other containers."""
    groups = {s["parent"] for s in tree.values() if s["kind"] == "container"}
    others = {s["parent"] for s in tree.values() if s["kind"] != "container"}
    return {id for id, s in tree.items() if id not in groups or id in others or s["spans"]}


def test_every_symbol_has_a_city_on_its_own_land(tree, result):
    assert result.capital.keys() == has_land(tree)
    for id, cell in result.capital.items():
        owner = result.owner[cell]
        while owner != id:  # the city of a module or class lies within something inside it
            owner = tree[owner]["parent"]


def test_modules_and_classes_are_the_sum_of_what_is_inside_them(tree, result):
    holders = {s["parent"] for s in tree.values() if s["kind"] != "container"}
    assert not holders & set(result.owner.values())
    assert set(result.owner.values()) == has_land(tree) - holders


def test_continents_never_touch(tree, result):
    for cell, id in result.owner.items():
        for n in neighbours(cell):
            if n in result.owner:
                assert continent(tree, result.owner[n]) == continent(tree, id)


def test_input_order_does_not_matter(tree, result):
    ids = list(tree)
    random.Random(0).shuffle(ids)
    assert layout({id: tree[id] for id in ids}) == result


def test_same_globe_in_another_process(tree, result):
    script = ("import json, sys; from terracognita.layout import layout; "
              "print(json.dumps(layout(json.load(sys.stdin)).capital))")
    for seed in ("1", "2"):
        output = subprocess.run(
            [sys.executable, "-c", script], input=json.dumps(tree), capture_output=True,
            text=True, check=True, env={**os.environ, "PYTHONHASHSEED": seed},
            cwd=Path(__file__).parent).stdout
        assert json.loads(output) == result.capital


def test_land_fills_the_planet_however_little_code_there_is():
    for symbols in (20, 1000):
        result = layout(codebase(symbols))
        assert len(result.owner) > 0.65 * len(land(result.resolution))


def test_tiny_continents_beside_a_huge_one_all_get_land():
    tree = codebase()
    tree |= {f"tiny{i}": {"parent": None, "kind": "container", "spans": []} for i in range(60)}
    result = layout(tree)
    assert result.capital.keys() == has_land(tree)


# Filling the planet means every addition takes a little room from everything else, so
# these limits record how far things actually move. Tighten them if the layout improves.
@pytest.mark.parametrize("change, stayed, mean", [
    (add_function, 0.97, 0.5), (add_module, 0.65, 4), (remove_module, 0.85, 2.5),
])
def test_existing_land_stays_close(tree, change, stayed, mean):
    measured = measure(change, tree)
    assert measured["stayed"] >= stayed
    assert measured["mean"] < mean  # degrees
