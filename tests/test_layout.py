import json
import math
import os
import random
import statistics
import subprocess
import sys
from pathlib import Path

import h3
import pytest
from movement import codebase

from terracognita.layout import land, layout, neighbours
from terracognita.geometry import border_level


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


def apart(result, a, b):
    """Degrees between two symbols' cities."""
    ends = [h3.cell_to_latlng(result.capital[id]) for id in (a, b)]
    return h3.great_circle_distance(*ends, unit="rads") * 180 / math.pi


def test_modules_that_refer_to_each_other_are_put_side_by_side(tree):
    modules = sorted(id for id in has_land(tree) if tree[id]["kind"] == "container")
    pairs = list(zip(modules[::2], modules[1::2]))  # names say nothing about position
    edges = [{"source": a, "target": b, "confidence": "high"} for a, b in pairs]
    linked, unlinked = layout(tree, edges), layout(tree)

    def mean(result):
        return statistics.fmean(apart(result, a, b) for a, b in pairs)

    assert mean(linked) < mean(unlinked) / 2


def test_a_reference_to_a_group_without_land_is_ignored():
    tree = {"pkg": {"parent": None, "kind": "container", "spans": []},
            "pkg.a": {"parent": "pkg", "kind": "container", "spans": [[1, 2]]}}
    edges = [{"source": "pkg.a", "target": "pkg", "confidence": "high"}]
    assert layout(tree, edges).capital.keys() == {"pkg.a"}


def test_borders_inside_a_class_are_told_apart_from_borders_between_objects():
    kinds = {"m": "container", "m.C": "type", "m.C.f": "callable", "m.C.g": "callable", "m.h": "callable"}
    chains = {id: tuple(id.rsplit(".", n)[0] for n in range(id.count("."), -1, -1)) for id in kinds}
    symbols = {id: {"kind": kind} for id, kind in kinds.items()}

    def level(*owners):
        return border_level(owners, chains.get, symbols)

    assert level("m.C.f", "m.C.g") == "member"
    assert level("m.C.f", "m.h") == "object"
    assert level("m.h") == "coast"


def test_each_continent_is_one_piece(tree, result):
    whole = {}
    for cell, id in result.owner.items():
        while tree[id]["kind"] != "container":
            id = tree[id]["parent"]
        whole.setdefault(id, set()).add(cell)
    for id, cells in whole.items():
        seen, queue = set(), [min(cells)]
        for cell in queue:
            if cell not in seen:
                seen.add(cell)
                queue += [n for n in neighbours(cell) if n in cells]
        assert seen == cells, id
