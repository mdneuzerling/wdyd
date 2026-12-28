"""Where everything goes: a pure function from a symbol tree to cells on a globe.

Nothing is remembered between runs: the same code always gives the same globe. But a change
to the code may rearrange it, because things that refer to each other are put side by side.

Each container that holds code, such as a module, is a continent. A container that only
groups others has no land. A continent or type with things inside it is exactly the sum of
them, with no patch of its own.

Where things go and what shape they take are decided separately. To decide where, the
planet is unrolled into a rectangle. A group is ordered so that connected things are close
(the `arrange` module), cut in two halves of about equal weight, and each half is cut again
until everything has its own box. The middle of a box is then a seed, and the shapes grow
around the seeds (the `shapes` module), rounded however thin the box was.

Every H3 cell has at most one owner, always a symbol with nothing inside it. Every symbol
has a city cell, which for a container or type is the one at its centre, and continents
never touch.
"""

import bisect
import collections
import functools
import hashlib
import itertools
import math
from dataclasses import dataclass

import h3

from . import arrange
from .shapes import central, grow, middle

FILL = 0.75  # how much of its share of the planet a continent covers; the rest is sea
ROOM = 4  # cells per symbol, at least; past that the grid gets finer
# Changing resolution redraws every coast, so it should be rare: about 8,000 symbols.
MIN_RESOLUTION = 3
MAX_LATITUDE = 80  # keeps land off the poles


@dataclass
class Layout:
    resolution: int
    owner: dict  # cell -> ID of the innermost symbol, one with nothing inside it
    capital: dict  # symbol ID -> its city cell


def layout(symbols, edges=()):
    """`symbols` maps each ID to its `parent` ID (or None), `kind` and `spans`. `edges` are
    references, each with a `source`, a `target` and a `confidence`.
    """
    contents = {}  # what is inside each
    for id, symbol in symbols.items():
        if symbol["kind"] != "container":
            contents.setdefault(symbol["parent"], []).append(id)
    weights = {}

    def weigh(id):
        """How many symbols there are here, counting this one."""
        weights[id] = 1 + sum(weigh(child) for child in contents.get(id, ()))
        return weights[id]

    modules = continents(symbols)
    total = sum(weigh(id) for id in modules)
    ashore = set(modules)

    def chain(id):
        """The symbol's ancestors from its continent down, ending with itself."""
        if id not in symbols:
            return ()
        if symbols[id]["kind"] == "container":
            return (id,) if id in ashore else ()  # a mere group has nowhere to be
        return (*chain(symbols[id]["parent"]), id)

    pulls = collections.defaultdict(dict)  # parent -> {ID: {sibling: strength}}
    for (parent, a, b), strength in arrange.links(edges, chain).items():
        pulls[parent].setdefault(a, {})[b] = strength
        pulls[parent].setdefault(b, {})[a] = strength

    resolution = resolution_for(total)
    result = Layout(resolution, {}, {})
    # A floor on size, so that a lone small module is still a place you can see.
    least = min(total // 150, total // max(1, len(weights)))

    def settle(id, cells):
        result.capital[id] = central(cells)
        inner = {c: weights[c] for c in contents.get(id, ())}
        if not inner:
            result.owner.update(dict.fromkeys(cells, id))
            return
        cells = sorted(cells)
        x, y, _ = middle(cells)
        around = math.atan2(y, x)  # unroll with this land in the middle, so it is in one piece

        def at(cell):
            return flat(cell, around)

        across, up = zip(*map(at, cells))
        box = (min(across), max(across), min(up), max(up))
        spots = {item: middle(part)
                 for item, _, part in divide(inner, box, cells, pulls[id], at)}
        for item, part in grow(inner, inner, spots, cells).items():
            settle(item, part)

    if modules:
        shares = {id: max(weights[id], least) for id in modules}
        seeds = {id: middle(part)
                 for id, _, part in divide(shares, GLOBE, land(resolution), pulls[None])}
        grown = grow(shares, weights, seeds, land(resolution), FILL)
        for id, cells in separate(grown, weights).items():
            settle(id, mainland(cells, weights[id]))
    return result


def continents(symbols):
    """The containers that get land: those with code of their own, or nothing inside them."""
    groups = {s["parent"] for s in symbols.values() if s["kind"] == "container"}
    owners = {s["parent"] for s in symbols.values() if s["kind"] != "container"}
    return [id for id, symbol in symbols.items() if symbol["kind"] == "container"
            and (id not in groups or id in owners or symbol["spans"])]


def divide(weights, box, cells, pull, at=None):
    """Return [(ID, box, cells)], each ID's share of the box in proportion to its weight."""
    at = at or flat
    where = dict.fromkeys(weights, centre(box))  # roughly where each ID is so far
    queue, done = [(list(weights), box, cells)], []
    for ids, box, cells in queue:  # breadth first, so that `where` sharpens evenly
        if len(ids) == 1:
            done.append((ids[0], box, cells))
            continue
        ids = arrange.order(ids, pull, number)
        sums = list(itertools.accumulate(weights[id] for id in ids))
        k = min(range(1, len(ids)), key=lambda k: abs(sums[k - 1] - sums[-1] / 2))
        halves = [ids[:k], ids[k:]]
        axis = 0 if box[1] - box[0] >= box[3] - box[2] else 1  # across the longer side
        low, high = box[2 * axis], box[2 * axis + 1]

        def drawn(half):
            """How strongly what lies outside this group draws a half towards the high end."""
            return sum(strength * (where[other][axis] - (low + high) / 2)
                       for id in half for other, strength in pull.get(id, {}).items()
                       if other not in ids)

        if drawn(halves[0]) > drawn(halves[1]):
            halves.reverse()
        first, second = (sum(weights[id] for id in half) for half in halves)
        cut = low + (high - low) * first / (first + second)
        cells = sorted(cells, key=lambda c: (at(c)[axis], c))
        count = bisect.bisect_left(cells, cut, key=lambda c: at(c)[axis])
        # Never fewer cells than symbols, so that nothing is left without a city.
        count = max(first, min(len(cells) - second, count))
        for half, edges, part in zip(halves, ((low, cut), (cut, high)),
                                     (cells[:count], cells[count:])):
            narrowed = list(box)
            narrowed[2 * axis:2 * axis + 2] = edges
            where.update(dict.fromkeys(half, centre(narrowed)))
            queue.append((half, tuple(narrowed), part))
    return done


def centre(box):
    return (box[0] + box[1]) / 2, (box[2] + box[3]) / 2


def separate(continents, weights):
    """Take cells away until no continent touches another. The bigger one gives way.

    None is cut down below one cell per symbol, even if that leaves two touching.
    """
    owner = {cell: id for id, cells in continents.items() for cell in cells}
    left = {id: len(cells) for id, cells in continents.items()}
    for id in sorted(continents, key=lambda id: (-weights[id], id)):
        for cell in continents[id]:
            if left[id] > weights[id] and any(owner.get(n, id) != id for n in neighbours(cell)):
                del owner[cell]
                left[id] -= 1
    return {id: [c for c in cells if c in owner] for id, cells in continents.items()}


def mainland(cells, least):
    """The largest connected piece, without stray islets, if it has room for everything."""
    left, pieces = set(cells), []
    for start in cells:
        if start in left:
            left.remove(start)
            piece = [start]
            for cell in piece:  # grows as it is walked
                fresh = [n for n in neighbours(cell) if n in left]
                left.difference_update(fresh)
                piece += fresh
            pieces.append(piece)
    largest = max(pieces, key=len)
    return sorted(largest) if len(largest) >= least else cells


# --- The grid ----------------------------------------------------------------------------

def usable_cells(resolution):
    """Roughly how many cells land may use."""
    band = math.sin(math.radians(MAX_LATITUDE))
    return int(h3.get_num_cells(resolution) * band)


def resolution_for(symbols):
    for resolution in range(MIN_RESOLUTION, 8):
        if usable_cells(resolution) >= symbols * ROOM:
            return resolution
    return 7


# The rectangle: left, right, bottom, top. About three times as wide as it is high.
GLOBE = (0, 3, 0, 1)


@functools.cache
def land(resolution):
    """Every cell that may be land."""
    cells = (c for base in h3.get_res0_cells() for c in h3.cell_to_children(base, resolution))
    return tuple(c for c in cells if usable(c))


@functools.cache
def flat(cell, around=0.0):
    """Where a cell is in the rectangle, unrolled with longitude `around` in the middle.

    Equal areas stay equal.
    """
    latitude, longitude = map(math.radians, h3.cell_to_latlng(cell))
    across = (longitude - around + math.pi) % (2 * math.pi) / (2 * math.pi) * 3
    up = (math.sin(latitude) / math.sin(math.radians(MAX_LATITUDE)) + 1) / 2
    return across, up


@functools.cache
def usable(cell):
    latitude, _ = h3.cell_to_latlng(cell)
    return abs(latitude) <= MAX_LATITUDE


@functools.cache
def neighbours(cell):
    return tuple(sorted(set(h3.grid_disk(cell, 1)) - {cell}))


def number(text):
    """A hash that, unlike Python's own, is the same every run."""
    return int.from_bytes(hashlib.blake2b(text.encode(), digest_size=8).digest(), "big")
