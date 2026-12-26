"""Share cells among neighbours so that each gets a rounded piece rather than a long one.

Each piece grows around a seed: a cell goes to the seed it is nearest, after a handicap that
is turned up or down until the pieces are about the sizes asked for.
"""

import functools
import math

import h3
import numpy as np

ROUNDS = 25
CHOICES = 24  # how many of the nearest seeds a cell may go to


@functools.cache
def position(cell):
    """A cell as a point on the unit sphere, so that distance means the same everywhere."""
    latitude, longitude = map(math.radians, h3.cell_to_latlng(cell))
    return (math.cos(latitude) * math.cos(longitude),
            math.cos(latitude) * math.sin(longitude), math.sin(latitude))


def positions(cells):
    return np.array([position(c) for c in cells]).reshape(-1, 3)


def middle(cells):
    """The point at the centre of some cells."""
    centre = positions(cells).mean(axis=0)
    return centre / np.linalg.norm(centre)


def central(cells):
    """The cell nearest the centre of some cells."""
    points = positions(cells)
    return cells[int(((points - points.mean(axis=0)) ** 2).sum(axis=1).argmin())]


def grow(targets, least, seeds, cells, fill=1.0):
    """Return {ID: cells}. `targets` set the relative sizes; nobody gets fewer than `least`.

    With `fill` below 1, each piece keeps only that share, the cells nearest its own centre,
    and the rest is left as sea.
    """
    ids = sorted(targets)
    points = positions(cells)
    choice, far = nearest(points, np.array([seeds[id] for id in ids]))
    want = np.array([targets[id] for id in ids], float)
    want *= len(cells) / want.sum()
    handicap = np.zeros(len(ids))
    scale = far[:, 0].mean() + 1e-9
    rows = np.arange(len(cells))
    for turn in range(ROUNDS + 1):
        owner = choice[rows, (far + handicap[choice]).argmin(axis=1)]
        have = np.bincount(owner, minlength=len(ids))
        if turn < ROUNDS:
            handicap += scale * np.clip((have - want) / want, -1, 1) * (0.6 * 0.88**turn + 0.02)
    top_up(owner, have, [least[id] for id in ids], points, [seeds[id] for id in ids])

    result = {}
    for index, id in enumerate(ids):
        mine = np.flatnonzero(owner == index)
        if fill < 1:
            off = ((points[mine] - points[mine].mean(axis=0)) ** 2).sum(axis=1)
            kept = max(least[id], round(len(mine) * fill))
            mine = np.sort(mine[np.argsort(off, kind="stable")[:kept]])
        result[id] = [cells[i] for i in mine]
    return result


def nearest(points, seeds, batch=4000):
    """For each point, its nearest seeds and the squared distances to them, closest first."""
    count = min(CHOICES, len(seeds))
    choice = np.empty((len(points), count), int)
    far = np.empty((len(points), count))
    for start in range(0, len(points), batch):  # in batches, to keep memory small
        part = slice(start, start + batch)
        distance = ((points[part, None, :] - seeds[None, :, :]) ** 2).sum(axis=2)
        order = np.argsort(distance, axis=1, kind="stable")[:, :count]
        choice[part] = order
        far[part] = np.take_along_axis(distance, order, axis=1)
    return choice, far


def top_up(owner, have, least, points, seeds):
    """Give any piece that came out too small the nearest cells others can spare."""
    for index, needed in enumerate(least):
        if have[index] >= needed:
            continue
        for cell in np.argsort(((points - seeds[index]) ** 2).sum(axis=1), kind="stable"):
            other = owner[cell]
            if other != index and have[other] > least[other]:
                owner[cell] = index
                have[other] -= 1
                have[index] += 1
                if have[index] >= needed:
                    break
