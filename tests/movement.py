"""How far does existing land move when the code changes? Run for the full table."""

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


def add(tree, parent, name, separator="/"):
    id = f"{parent}{separator}{name}" if parent else name
    tree[id] = {"parent": parent}
    return id


def module(tree, package, name, classes, methods, functions):
    """Add a module holding classes with methods, and free functions."""
    path = add(tree, package, f"{name}.src")
    for c in range(classes):
        cls = add(tree, path, f"Class{c}", "::")
        for m in range(methods):
            add(tree, cls, f"method{m}", ".")
    for f in range(functions):
        add(tree, path, f"function{f}", "::")
    return path


def codebase(symbols=1000, seed=1):
    """Six packages of subpackages, modules, classes and functions."""
    rng = random.Random(seed)
    tree = {}
    packages = [add(tree, None, name) for name in ("api", "core", "store", "web", "jobs", "tools")]
    packages += [add(tree, rng.choice(packages), rng.choice(WORDS) + str(i)) for i in range(14)]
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


def moves(before, after):
    """Distance each surviving symbol moved, in widths of a cell of the first globe."""
    width = h3.average_hexagon_edge_length(before.resolution, unit="km") / 6371 * 3**0.5
    return [h3.great_circle_distance(h3.cell_to_latlng(cell),
                                     h3.cell_to_latlng(after.capital[id]), unit="km") / 6371 / width
            for id, cell in before.capital.items() if id in after.capital]


def measure(change, tree, trials=50):
    before = layout(tree)
    everything, unmoved, means, rescaled = [], [], [], 0
    for trial in range(trials):
        after = layout(change(tree, trial))
        distances = moves(before, after)
        everything += distances
        unmoved.append(sum(d < 0.5 for d in distances) / len(distances))
        means.append(statistics.fmean(distances))
        rescaled += after.resolution != before.resolution
    everything.sort()
    return {
        "unmoved": statistics.fmean(unmoved), "worst_unmoved": min(unmoved),
        "mean": statistics.fmean(means), "median": statistics.median(everything),
        "p95": everything[int(len(everything) * 0.95)], "max": everything[-1],
        "rescaled": rescaled, "trials_meeting": sum(u >= 0.9 for u in unmoved) / trials,
    }


def report(seeds=(1, 2, 3)):
    print(f"{'change':<15}{'codebase':>9}{'unmoved':>9}{'worst run':>11}{'mean':>7}"
          f"{'median':>8}{'p95':>7}{'max':>7}{'rescaled':>10}")
    for change in (add_module, add_function, remove_module):
        for seed in seeds:
            tree = codebase(seed=seed)
            r = measure(change, tree)
            print(f"{change.__name__:<15}{seed:>9}{r['unmoved']:>9.1%}{r['worst_unmoved']:>11.1%}"
                  f"{r['mean']:>7.2f}{r['median']:>8.2f}{r['p95']:>7.2f}{r['max']:>7.1f}"
                  f"{r['rescaled']:>10}")
    tree = codebase()
    start = time.perf_counter()
    result = layout(tree)
    print(f"\n{len(tree)} symbols, resolution {result.resolution}, "
          f"{len(result.owner)} land cells, {time.perf_counter() - start:.2f}s")


if __name__ == "__main__":
    report()
