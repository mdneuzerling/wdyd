"""How far does existing land move when the code changes? Run for the full table."""

import math
import random
import statistics
import time

import h3

from terracognita.layout import layout

WORDS = ("account agent audit batch billing cache client codec config cursor deploy digest "
         "event export feed filter graph index invoice job ledger loader mailer metric "
         "model order parser payment pipeline plan policy queue quota report request route "
         "schema search session signal storage stream task token trace user vault view "
         "window worker").split()


def add(tree, parent, name, separator="/", kind="callable", spans=((1, 2),)):
    id = f"{parent}{separator}{name}" if parent else name
    tree[id] = {"parent": parent, "kind": kind, "spans": list(spans)}
    return id


def module(tree, package, name, classes, methods, functions):
    """Add a module holding classes with methods, and free functions."""
    path = add(tree, package, f"{name}.src", kind="container")
    for c in range(classes):
        cls = add(tree, path, f"Class{c}", "::", kind="type")
        for m in range(methods):
            add(tree, cls, f"method{m}", ".")
    for f in range(functions):
        add(tree, path, f"function{f}", "::")
    return path


def codebase(symbols=1000, seed=1):
    """Six packages of subpackages, modules, classes and functions."""
    rng = random.Random(seed)
    tree = {}
    packages = [add(tree, None, name, kind="container", spans=()) for name in ("api", "core", "store", "web", "jobs", "tools")]
    packages += [add(tree, rng.choice(packages), rng.choice(WORDS) + str(i), kind="container",
                     spans=()) for i in range(14)]
    i = 0
    while len(tree) < symbols:
        module(tree, rng.choice(packages), f"{rng.choice(WORDS)}{i}",
               rng.randrange(3), rng.randrange(2, 8), rng.randrange(1, 8))
        i += 1
    return tree


def packages_of(tree):
    return sorted(id for id in tree if "." not in id and "::" not in id)


def add_module(tree, trial):
    """A module of exactly 20 symbols: itself, two classes of five, and seven functions."""
    changed = dict(tree)
    packages = packages_of(tree)
    module(changed, packages[trial * 7 % len(packages)], f"added{trial}", 2, 5, 7)
    assert len(changed) == len(tree) + 20
    return changed


def add_function(tree, trial):
    changed = dict(tree)
    modules = sorted(id for id in tree if id.endswith(".src"))
    add(changed, modules[trial * 13 % len(modules)], f"added{trial}", "::")
    return changed


def remove_module(tree, trial):
    modules = sorted(id for id in tree if id.endswith(".src"))
    gone = modules[trial * 11 % len(modules)]
    return {id: s for id, s in tree.items() if id != gone and not id.startswith(gone + "::")}


def territories(tree, result):
    """How many cells each symbol's territory has, counting everything inside it."""
    sizes = dict.fromkeys(tree, 0)
    for id in result.owner.values():
        while id:
            sizes[id] += 1
            id = tree[id]["parent"]
    return sizes


def moves(before, after, sizes):
    """For each surviving symbol: (degrees moved, whether that is within its old radius)."""
    cell = h3.average_hexagon_area(before.resolution, unit="km^2")
    found = []
    for id, old in before.capital.items():
        if id in after.capital:
            far = h3.great_circle_distance(
                h3.cell_to_latlng(old), h3.cell_to_latlng(after.capital[id]), unit="km")
            found.append((far / 111, far <= math.sqrt(sizes[id] * cell / math.pi)))
    return found


def measure(change, tree, trials=50):
    before = layout(tree)
    sizes = territories(tree, before)
    everything, stayed = [], []
    for trial in range(trials):
        found = moves(before, layout(change(tree, trial)), sizes)
        everything += [far for far, _ in found]
        stayed.append(sum(near for _, near in found) / len(found))
    everything.sort()
    return {
        "stayed": statistics.fmean(stayed), "worst_stayed": min(stayed),
        "mean": statistics.fmean(everything), "median": statistics.median(everything),
        "p95": everything[int(len(everything) * 0.95)], "max": everything[-1],
    }


def report(seeds=(1, 2, 3), trials=50):
    print(f"{'change':<15}{'codebase':>9}{'stayed':>9}{'worst run':>11}"
          f"{'mean°':>7}{'median°':>9}{'p95°':>7}{'max°':>7}")
    for change in (add_module, add_function, remove_module):
        for seed in seeds:
            r = measure(change, codebase(seed=seed), trials)
            print(f"{change.__name__:<15}{seed:>9}{r['stayed']:>9.1%}{r['worst_stayed']:>11.1%}"
                  f"{r['mean']:>7.2f}{r['median']:>9.2f}{r['p95']:>7.2f}{r['max']:>7.1f}")
    tree = codebase()
    start = time.perf_counter()
    result = layout(tree)
    print(f"\n{len(tree)} symbols, resolution {result.resolution}, "
          f"{len(result.owner)} land cells, {time.perf_counter() - start:.2f}s")


if __name__ == "__main__":
    report()
