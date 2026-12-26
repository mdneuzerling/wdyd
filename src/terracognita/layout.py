"""Where everything goes: a pure function from a symbol tree to cells on a globe.

Nothing is remembered between runs. Positions are seeded from symbol IDs, so the same code
always gives the same globe, and a change to the code disturbs mainly the land it touches.

Land is made of H3 hexagons. Every symbol owns exactly one city cell (a container's or
type's is its capital), every cell has at most one owner, and continents never touch.
"""

import functools
import hashlib
import heapq
import math
from dataclasses import dataclass

import h3

SPARE = 1.2  # room a territory keeps for growth
STEP = 1.25  # territory sizes come from a series with this ratio, so most growth moves nothing
FILL = 0.3  # largest share of the usable globe that land may cover
# Changing resolution moves nearly everything. Starting at 3 means that happens only past
# about 3,900 symbols; smaller codebases are just small islands.
MIN_RESOLUTION = 3
MAX_LATITUDE, MAX_LONGITUDE = 65, 174  # keeps land off the poles and the date line
SEED_LATITUDE = 50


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
    sizes = {}

    def measure(id):
        if id not in children:
            sizes[id] = 1
        else:
            sizes[id] = step_up(math.ceil((1 + sum(measure(c) for c in children[id])) * SPARE))
        return sizes[id]

    top = children.get(None, [])
    resolution = resolution_for(sum(measure(id) for id in top))
    result = Layout(resolution, {}, {})

    def settle(id, territory, seed):
        """Give one symbol's territory to it and everything inside it."""
        ordered = sorted(territory, key=lambda cell: (distance(cell, seed), cell))
        capital = ordered[0]
        result.capital[id] = capital
        result.owner.update(dict.fromkeys(territory, id))
        if id not in children:
            return
        free = set(territory) - {capital}
        core = ordered[: 1 << (len(ordered).bit_length() - 1)]
        seeds = {child: rendezvous(child, core) for child in children[id]}
        branches = {c: sizes[c] for c in children[id] if c in children}
        claimed = claim(branches, seeds, free.__contains__, region=free)
        for child, cells in claimed.items():
            free -= cells
        for child, cells in claimed.items():
            settle(child, cells, seeds[child])
        for child in sorted(set(children[id]) - set(branches), key=number):
            if free:
                cell = min(free, key=lambda cell: (distance(cell, seeds[child]), cell))
                free.remove(cell)
                settle(child, {cell}, cell)

    seeds = {id: continent_seed(id, resolution) for id in top}
    continents = claim({id: sizes[id] for id in top}, seeds, usable, gap=True)
    for id, cells in continents.items():
        if cells:
            settle(id, cells, seeds[id])
    return result


def claim(quotas, seeds, allowed, gap=False, region=None):
    """Share cells among siblings: each grows outward from its seed, closest claim first.

    With `gap`, no cell may touch another sibling's land. A sibling that gets boxed in
    takes its remaining cells from the nearest free ones, so it can end up in pieces.
    `region` lists the allowed cells, when they are few enough to list.
    """
    owner = {}
    cells = {id: set() for id in quotas}

    def free(cell, id):
        if cell in owner or not allowed(cell):
            return False
        return not gap or all(owner.get(n, id) == id for n in neighbours(cell))

    def grow(ids, through):
        """Claim cells, spreading only across cells that `through` accepts."""
        seen = {(id, seeds[id]) for id in ids}
        queue = [(0.0, number(id), seeds[id], id) for id in ids]
        heapq.heapify(queue)
        while queue:
            _, tie, cell, id = heapq.heappop(queue)
            if len(cells[id]) >= quotas[id]:
                continue
            if free(cell, id):
                owner[cell] = id
                cells[id].add(cell)
            if not through(cell, id):
                continue
            for n in neighbours(cell):
                if (id, n) not in seen:
                    seen.add((id, n))
                    heapq.heappush(queue, (distance(n, seeds[id]), tie, n, id))

    grow(quotas, lambda cell, id: owner.get(cell) == id)
    for id in sorted(quotas, key=number):
        if len(cells[id]) >= quotas[id]:
            continue
        if region is None:
            grow([id], lambda cell, _: allowed(cell))
            continue
        for cell in sorted(region, key=lambda cell: (distance(cell, seeds[id]), cell)):
            if len(cells[id]) < quotas[id] and free(cell, id):
                owner[cell] = id
                cells[id].add(cell)
    return cells


# --- The grid ----------------------------------------------------------------------------

@functools.cache
def step_up(need):
    size = 1
    while size < need:
        size = max(size + 1, math.ceil(size * STEP))
    return size


def resolution_for(total):
    share = math.sin(math.radians(MAX_LATITUDE)) * MAX_LONGITUDE / 180
    for resolution in range(MIN_RESOLUTION, 8):
        if h3.get_num_cells(resolution) * share * FILL >= total:
            return resolution
    return 7


@functools.cache
def usable(cell):
    latitude, longitude = h3.cell_to_latlng(cell)
    return (abs(latitude) <= MAX_LATITUDE and abs(longitude) <= MAX_LONGITUDE
            and not h3.is_pentagon(cell))


@functools.cache
def neighbours(cell):
    return tuple(sorted(set(h3.grid_disk(cell, 1)) - {cell}))


@functools.cache
def vector(cell):
    latitude, longitude = map(math.radians, h3.cell_to_latlng(cell))
    return (math.cos(latitude) * math.cos(longitude), math.cos(latitude) * math.sin(longitude),
            math.sin(latitude))


def distance(a, b):
    """Rises with the distance between two cell centres. Only good for comparing."""
    (x1, y1, z1), (x2, y2, z2) = vector(a), vector(b)
    return (x1 - x2) ** 2 + (y1 - y2) ** 2 + (z1 - z2) ** 2


# --- Hashing -----------------------------------------------------------------------------
# Python's own hash() changes from run to run, so it cannot be used here.

@functools.cache
def number(text):
    return int.from_bytes(hashlib.blake2b(text.encode(), digest_size=8).digest(), "big")


def rendezvous(id, cells):
    """Pick a cell for an ID, such that adding cells rarely changes the pick."""
    mine = number(id)
    return max(cells, key=lambda cell: mix(mine ^ int(cell, 16)))


def mix(n):
    """The splitmix64 finaliser: a cheap, well-spread hash of an integer."""
    n = ((n ^ (n >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
    n = ((n ^ (n >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
    return n ^ (n >> 31)


def continent_seed(id, resolution):
    """A point anywhere on the usable globe, the same at every resolution."""
    n = number(id)
    u, v = (n >> 32) / 2**32, (n & 0xFFFFFFFF) / 2**32
    latitude = math.degrees(math.asin((2 * u - 1) * math.sin(math.radians(SEED_LATITUDE))))
    longitude = (2 * v - 1) * (MAX_LONGITUDE - 10)
    return h3.latlng_to_cell(latitude, longitude, resolution)
