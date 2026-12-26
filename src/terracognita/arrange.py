"""Which things belong near which, going by the references between them.

A group is put in an order where connected things are close together. The layout cuts that
order in half, and each half again, so that what is close in the order ends up close on the
globe.
"""

import numpy as np

STRENGTH = {"high": 1.0, "medium": 0.5, "low": 0.25}


def links(edges, chain):
    """{(parent, a, b): strength} for siblings `a` and `b` that refer to each other.

    `chain` gives an ID's ancestors from its continent down. A reference between two methods
    ties together the continents, classes or methods at the level where their chains part.
    """
    found = {}
    for edge in edges:
        a, b = chain(edge["source"]), chain(edge["target"])
        for depth, (x, y) in enumerate(zip(a, b)):
            if x != y:
                key = (a[depth - 1] if depth else None, *sorted((x, y)))
                found[key] = found.get(key, 0) + STRENGTH[edge["confidence"]]
                break
    return found


def order(ids, pull, hashed):
    """`ids` with connected ones next to each other. `pull` is {ID: {ID: strength}}.

    Each connected cluster is ordered by the second eigenvector of its graph Laplacian, which
    places the ends of a cluster far apart and tightly knit parts together. Ties, and things
    with no connections, fall in the order of their hashed names.
    """
    ids = sorted(ids, key=hashed)
    here, seen, clusters = set(ids), set(), []
    for start in ids:
        if start not in seen:
            cluster, queue = [], [start]
            seen.add(start)
            while queue:
                id = queue.pop()
                cluster.append(id)
                fresh = [n for n in pull.get(id, ()) if n in here and n not in seen]
                seen.update(fresh)
                queue += fresh
            clusters.append(sorted(cluster, key=hashed))
    clusters.sort(key=len, reverse=True)  # stable, so equal sizes stay in hashed order
    return [id for cluster in clusters for id in spread(cluster, pull)]


def spread(cluster, pull):
    if len(cluster) < 3:
        return cluster
    weight = np.array([[pull.get(a, {}).get(b, 0.0) for b in cluster] for a in cluster])
    scale = 1 / np.sqrt(weight.sum(axis=1))
    laplacian = np.eye(len(cluster)) - scale[:, None] * weight * scale[None, :]
    values = np.round(np.linalg.eigh(laplacian)[1][:, 1] * scale, 9)
    if values[0] < 0:  # an eigenvector's sign is arbitrary
        values = -values
    return [cluster[i] for i in np.argsort(values, kind="stable")]
