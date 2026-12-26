"""Where everything goes: a pure function from a symbol tree to cells on a globe.

Nothing is remembered between runs: the same code always gives the same globe.

The planet is unrolled into an equal-area rectangle and cut in two, again and again, until
each symbol has its own piece. Which side of a cut a symbol falls on depends only on its
name. Where the cut runs depends on how much code is on each side. So the planet is always
full, and a change to the code slides nearby borders a little without rearranging anything.
A fixed warp bends the straight cuts into something like coastlines.

Every H3 cell has at most one owner, every symbol has a city cell (a container's or type's
is its capital), and continents never touch.
"""

import bisect
import functools
import hashlib
import math
from dataclasses import dataclass

import h3

SEA = 0.03  # margin around each continent, as a share of the height of the rectangle
WARP = 0.07  # how far the warp bends a straight cut, in the same units
ROOM = 4  # cells per symbol, at least; past that the grid gets finer
# Changing resolution redraws every coast, so it should be rare: about 8,000 symbols.
MIN_RESOLUTION = 3
MAX_LATITUDE, MAX_LONGITUDE = 80, 178  # keeps land off the poles and the date line


@dataclass
class Layout:
    resolution: int
    owner: dict  # cell -> ID of the innermost symbol that owns it
    capital: dict  # symbol ID -> its city cell


def layout(symbols):
    """`symbols` maps each ID to a mapping with a `parent` ID (or None)."""
    children = {}
    for id, symbol in symbols.items():
        children.setdefault(symbol["parent"], []).append(id)
    weights = {}

    def weigh(id):
        """How many symbols there are here, counting this one."""
        weights[id] = 1 + sum(weigh(child) for child in children.get(id, ()))
        return weights[id]

    top = children.get(None, [])
    total = sum(weigh(id) for id in top)
    resolution = resolution_for(total)
    result = Layout(resolution, {}, {})

    def keep(id, cells, box):
        """The symbol's own land, with its city in the middle of it."""
        result.owner.update(dict.fromkeys(cells, id))
        centre = ((box[0] + box[1]) / 2, (box[2] + box[3]) / 2)
        result.capital[id] = min(cells, key=lambda c: (math.dist(flat(c), centre), c))

    def settle(id, box, cells):
        # A symbol's own code counts as one more thing inside it.
        items = {id: 1, **{c: weights[c] for c in children.get(id, ())}}
        for item, part_box, part in divide(items, box, cells):
            if item == id:
                keep(id, part, part_box)
            else:
                settle(item, part_box, part)

    if top:
        # A floor on size, so that a lone small module is still a place you can see.
        least = min(total // 150, total // len(top))
        boxes, continents = {}, {}
        shares = {id: max(weights[id], least) for id in top}
        for id, box, cells in divide(shares, GLOBE, land(resolution)):
            boxes[id] = box = ashore(box)
            continents[id] = [c for c in cells if inside(flat(c), box)]
        for id, cells in separate(continents, weights).items():
            settle(id, boxes[id], cells)
    return result


def ashore(box):
    """A box pulled in from its edges, leaving sea around it."""
    left, right, bottom, top = box
    across, up = min(SEA, (right - left) / 8), min(SEA, (top - bottom) / 8)
    return left + across, right - across, bottom + up, top - up


def divide(weights, box, cells, depth=0, bit=0):
    """Yield (ID, box, cells) for each ID, its share of the box in proportion to its weight.

    IDs are split by one bit of their hash at a time, cutting across and then down.
    """
    if len(weights) == 1:
        yield next(iter(weights)), box, cells
        return
    halves = [{}, {}]
    for id, weight in weights.items():
        halves[number(id) >> (63 - bit) & 1][id] = weight
    if not all(halves):
        yield from divide(weights, box, cells, depth, bit + 1)
        return
    first, second = (sum(half.values()) for half in halves)
    axis = depth % 2
    low, high = box[2 * axis], box[2 * axis + 1]
    cut = low + (high - low) * first / (first + second)
    cells = sorted(cells, key=lambda c: (flat(c)[axis], c))
    count = bisect.bisect_left(cells, cut, key=lambda c: flat(c)[axis])
    # Never fewer cells than symbols, so that nothing is left without a city.
    count = max(first, min(len(cells) - second, count))
    for half, edges, part in zip(halves, ((low, cut), (cut, high)), (cells[:count], cells[count:])):
        narrowed = list(box)
        narrowed[2 * axis:2 * axis + 2] = edges
        yield from divide(half, tuple(narrowed), part, depth + 1, bit + 1)


def separate(continents, weights):
    """Take cells away until no continent touches another. The bigger one gives way."""
    owner = {cell: id for id, cells in continents.items() for cell in cells}
    for id in sorted(continents, key=lambda id: (-weights[id], id)):
        for cell in continents[id]:
            if any(owner.get(n, id) != id for n in neighbours(cell)):
                del owner[cell]
    return {id: [c for c in cells if c in owner] for id, cells in continents.items()}


# --- The grid ----------------------------------------------------------------------------

def usable_cells(resolution):
    """Roughly how many cells land may use."""
    band = math.sin(math.radians(MAX_LATITUDE)) * MAX_LONGITUDE / 180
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
def flat(cell):
    """Where a cell is in the rectangle, after warping. Equal areas stay equal."""
    latitude, longitude = map(math.radians, h3.cell_to_latlng(cell))
    across = (longitude + math.pi) / (2 * math.pi) * 3
    up = (math.sin(latitude) / math.sin(math.radians(MAX_LATITUDE)) + 1) / 2
    x = math.cos(latitude) * math.cos(longitude)
    y = math.cos(latitude) * math.sin(longitude)
    z = math.sin(latitude)
    return (across + WARP * wave(x, y, z), up + WARP * wave(y + 2, z + 4, x + 1))


def wave(x, y, z):
    """Smooth, fixed bumps between about -1 and 1, at a broad and a fine scale."""
    broad = math.sin(5 * x + 3 * y) + math.sin(5 * y - 4 * z) + math.sin(5 * z + 3 * x)
    fine = math.sin(17 * x - 11 * z) + math.sin(19 * y + 13 * x) + math.sin(16 * z + 12 * y)
    return (broad + 0.5 * fine) / 3


def inside(point, box):
    return box[0] <= point[0] <= box[1] and box[2] <= point[1] <= box[3]


@functools.cache
def usable(cell):
    latitude, longitude = h3.cell_to_latlng(cell)
    return (abs(latitude) <= MAX_LATITUDE and abs(longitude) <= MAX_LONGITUDE
            and not h3.is_pentagon(cell))


@functools.cache
def neighbours(cell):
    return tuple(sorted(set(h3.grid_disk(cell, 1)) - {cell}))


def number(text):
    """A hash that, unlike Python's own, is the same every run."""
    return int.from_bytes(hashlib.blake2b(text.encode(), digest_size=8).digest(), "big")
