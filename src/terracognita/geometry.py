"""Turn a layout into GeoJSON: land cells, borders, and where to put each name."""

import math

import h3

from .layout import number

WOBBLE = 0.22  # how far a corner may move, as a share of a cell edge


def draw(layout, symbols):
    """Return (cells, borders, outlines, places). `places` maps a symbol ID to how to show it.

    A symbol with things inside it owns no cell, so it gets an outline to show its state.
    """
    chains = {}

    def chain(id):
        """The symbol's ancestors from the continent down, ending with itself."""
        if id not in chains:
            parent = symbols[id]["parent"]
            chains[id] = (*chain(parent), id) if parent in symbols else (id,)
        return chains[id]

    edge = h3.average_hexagon_edge_length(layout.resolution, unit="km") / 111
    corners, edges, cells = {}, {}, []
    territory = {id: [] for id in symbols}
    for cell, id in layout.owner.items():
        ring = h3.cell_to_vertexes(cell)
        for vertex in ring:
            if vertex not in corners:
                corners[vertex] = corner(vertex, edge)
        for a, b in zip(ring, ring[1:] + ring[:1]):
            edges.setdefault((min(a, b), max(a, b)), []).append(id)
        outline = [beside(corners[v], corners[ring[0]]) for v in ring]
        cells.append(feature("Polygon", [outline + outline[:1]], id=id))
        for ancestor in chain(id):
            territory[ancestor].append(cell)

    hollow = set(layout.capital) - set(layout.owner.values())
    lines, outlines = {}, {}
    for (a, b), owners in edges.items():
        around = [set(chain(id)) for id in owners]
        border = around[0] ^ around[1] if len(around) == 2 else around[0]  # or a coast
        for id in hollow & border:
            outlines.setdefault(id, []).append([corners[a], beside(corners[b], corners[a])])
        level = border_level(owners, chain, symbols)
        if level:
            between = level, tuple(sorted(set(owners)))
            lines.setdefault(between, []).append([corners[a], beside(corners[b], corners[a])])
    borders = [feature("MultiLineString", segments, level=level, owners=owners)
               for (level, owners), segments in sorted(lines.items())]

    places = {}
    for id, symbol in symbols.items():
        if id not in layout.capital:
            continue
        inside = territory[id]
        places[id] = {"place": place(symbol, symbols), "size": len(inside),
                      "at": point(layout.capital[id]), "label": point(middle(inside))}
    outlines = [feature("MultiLineString", segments, id=id)
                for id, segments in sorted(outlines.items())]
    return collection(cells), collection(borders), collection(outlines), places


def place(symbol, symbols):
    """What this symbol is called on the map."""
    parent = symbols.get(symbol["parent"])
    if symbol["kind"] == "container":
        return "continent"
    if symbol["kind"] == "type":
        return "country"
    return "city" if parent and parent["kind"] == "type" else "city-state"


def border_level(owners, chain, symbols):
    """The kind of line between two neighbouring cells, or None for no line."""
    if len(owners) == 1:
        return "coast"
    a, b = (chain(id) for id in owners)
    if a == b:
        return None
    depth = 0
    while depth < min(len(a), len(b)) and a[depth] == b[depth]:
        depth += 1
    inside_a_type = any(symbols[id]["kind"] == "type" for id in a[:depth])
    return "member" if inside_a_type else "object"


def corner(vertex, edge):
    """A shared corner, shifted a little, so coasts look natural and cells still meet."""
    latitude, longitude = h3.vertex_to_latlng(vertex)
    n = number(vertex)
    angle = (n & 0xFFFF) / 0xFFFF * 2 * math.pi
    reach = ((n >> 16) & 0xFFFF) / 0xFFFF * WOBBLE * edge
    return [round(longitude + reach * math.cos(angle) / math.cos(math.radians(latitude)), 5),
            round(latitude + reach * math.sin(angle), 5)]


def beside(corner, other):
    """A corner with its longitude on the same side of the date line as `other`."""
    longitude, latitude = corner
    return [longitude + 360 * round((other[0] - longitude) / 360), latitude]


def middle(cells):
    """The cell nearest the centre of a territory, so that its name sits on its own land."""
    points = []
    for cell in sorted(cells):
        latitude, longitude = map(math.radians, h3.cell_to_latlng(cell))
        points.append((cell, (math.cos(latitude) * math.cos(longitude),
                              math.cos(latitude) * math.sin(longitude), math.sin(latitude))))
    centre = [sum(axis) / len(points) for axis in zip(*(p for _, p in points))]
    return min(points, key=lambda item: math.dist(item[1], centre))[0]


def point(cell):
    latitude, longitude = h3.cell_to_latlng(cell)
    return [round(longitude, 5), round(latitude, 5)]


def line(start, end, steps=24):
    """Points along the great circle between two [longitude, latitude] places."""
    a, b = (h3.latlng_to_cell(p[1], p[0], 3) for p in (start, end))
    far = h3.great_circle_distance((start[1], start[0]), (end[1], end[0]), unit="km")
    steps = 1 if a == b else max(2, min(steps, int(far / 200)))
    vectors = []
    for longitude, latitude in (start, end):
        x, y = math.radians(longitude), math.radians(latitude)
        vectors.append((math.cos(y) * math.cos(x), math.cos(y) * math.sin(x), math.sin(y)))
    points = []
    for i in range(steps + 1):
        x, y, z = (u + (v - u) * i / steps for u, v in zip(*vectors))
        longitude = math.degrees(math.atan2(y, x))
        if points:  # keep going past 180 rather than jumping to the other side
            longitude += 360 * round((points[-1][0] - longitude) / 360)
        points.append([round(longitude, 5),
                       round(math.degrees(math.atan2(z, math.hypot(x, y))), 5)])
    return points


def feature(kind, coordinates, **properties):
    return {"type": "Feature", "properties": properties,
            "geometry": {"type": kind, "coordinates": coordinates}}


def collection(features):
    return {"type": "FeatureCollection", "features": features}
