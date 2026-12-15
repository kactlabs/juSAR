"""Spatial filters and a spatial index (FR-C2).

Three predicates, between an entity's geometry and an area, boundary included:
  intersects   they share at least one point
  within       every point of the entity's geometry is in the area
  contains     every point of the area is in the entity's geometry

An entity's geometry is its own HAS_GEOMETRY (a footprint or an AOI), else
the footprints it COVERS (an acquisition), else the footprints of the
acquisitions it is DERIVED_FROM (a product). Several footprints count as one
MultiPolygon.

Geometry is planar in longitude/latitude degrees, as GeoJSON is. It is exact
for edges and holes, but not for polygons that cross the antimeridian.

spatial_filter() works on the result of any query: a list of entities, Juuri
query rows, or a QueryResult. spatial_query() runs a Juuri query and filters
it. Putting the filters inside query() and ask() is FR-D6.
"""

import math
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from juuri import QueryResult, TripleStore

from .geo import Area, AreaLike, GeometryError, PolygonCoords, Position, geometry_of
from .results import Results, filter_results

BBox = Tuple[float, float, float, float]
OPS: Tuple[str, ...] = ("intersects", "within", "contains")


# -- geometry predicates -------------------------------------------------------

def _orient(a: Position, b: Position, c: Position) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(p: Position, a: Position, b: Position) -> bool:
    return _orient(a, b, p) == 0 and min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) \
        and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


def _segments_touch(a: Position, b: Position, c: Position, d: Position) -> bool:
    """The closed segments ab and cd share a point."""
    o1, o2, o3, o4 = _orient(a, b, c), _orient(a, b, d), _orient(c, d, a), _orient(c, d, b)
    if ((o1 > 0 and o2 < 0) or (o1 < 0 and o2 > 0)) and ((o3 > 0 and o4 < 0) or (o3 < 0 and o4 > 0)):
        return True
    return _on_segment(c, a, b) or _on_segment(d, a, b) or _on_segment(a, c, d) or _on_segment(b, c, d)


def _segments_cross(a: Position, b: Position, c: Position, d: Position) -> bool:
    """The segments cross at one point inside both (not at an end, not along a shared line)."""
    o1, o2, o3, o4 = _orient(a, b, c), _orient(a, b, d), _orient(c, d, a), _orient(c, d, b)
    return o1 * o2 < 0 and o3 * o4 < 0


# Relative tolerance for "this computed point lies on that edge". Only midpoints are computed (vertices are
# compared exactly), and rounding a midpoint of a shared edge can move it about 1e-16 of the edge length off
# the line. 1e-9 of the edge length is about 0.1 mm on a 100 km edge.
_ON_EDGE_TOLERANCE = 1e-9


def _near_edge(p: Position, a: Position, b: Position) -> bool:
    """p lies on segment ab up to rounding of a computed point."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return p == a
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2
    if t < -_ON_EDGE_TOLERANCE or t > 1 + _ON_EDGE_TOLERANCE:
        return False
    return abs(_orient(a, b, p)) <= _ON_EDGE_TOLERANCE * length2


def _on_boundary(p: Position, area: Area) -> bool:
    return any(_near_edge(p, a, b) for a, b in _edges(area))


def _ring_side(p: Position, ring: Sequence[Position]) -> int:
    """1 inside, 0 on the boundary, -1 outside (ray casting)."""
    inside = False
    for a, b in zip(ring, ring[1:]):
        if _on_segment(p, a, b):
            return 0
        if (a[1] > p[1]) != (b[1] > p[1]):
            x = a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x > p[0]:
                inside = not inside
    return 1 if inside else -1


def _polygon_side(p: Position, poly: PolygonCoords) -> int:
    """1 inside, 0 on the boundary, -1 outside, for a polygon with holes."""
    side = _ring_side(p, poly[0])
    if side <= 0:
        return side
    for hole in poly[1:]:
        h = _ring_side(p, hole)
        if h == 0:
            return 0
        if h == 1:
            return -1
    return 1


def _area_side(p: Position, area: Area) -> int:
    best = -1
    for poly in area.polygons:
        best = max(best, _polygon_side(p, poly))
        if best == 1:
            break
    return best


def _edges(area: Area) -> List[Tuple[Position, Position]]:
    return [(a, b) for poly in area.polygons for ring in poly for a, b in zip(ring, ring[1:])]


def _vertices(area: Area) -> List[Position]:
    return [p for poly in area.polygons for ring in poly for p in ring[:-1]]


def _bbox_overlap(a: BBox, b: BBox) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _bbox_inside(inner: BBox, outer: BBox) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


def intersects(a: AreaLike, b: AreaLike) -> bool:
    """a and b share at least one point (boundaries included)."""
    a, b = Area.parse(a), Area.parse(b)
    if not _bbox_overlap(a.bbox, b.bbox):
        return False
    b_edges = _edges(b)
    for p, q in _edges(a):
        for r, s in b_edges:
            if _segments_touch(p, q, r, s):
                return True
    # No boundaries meet, so each part of one is wholly inside or wholly outside the other: test one point per part.
    return any(_area_side(poly[0][0], b) >= 0 for poly in a.polygons) or \
        any(_area_side(poly[0][0], a) >= 0 for poly in b.polygons)


def contains(a: AreaLike, b: AreaLike) -> bool:
    """Every point of b is in a (boundaries included)."""
    a, b = Area.parse(a), Area.parse(b)
    if not _bbox_inside(b.bbox, a.bbox):
        return False
    if any(_area_side(p, a) < 0 for p in _vertices(b)):
        return False
    a_edges = _edges(a)
    for p, q in _edges(b):
        if any(_segments_cross(p, q, r, s) for r, s in a_edges):
            return False
        mid = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        if not _on_boundary(mid, a) and _area_side(mid, a) < 0:
            return False
    # A hole (or a gap between parts) of a must not lie inside b.
    for poly in a.polygons:
        for hole in poly[1:]:
            if any(_area_side(p, b) == 1 for p in hole[:-1]):
                return False
    return True


def within(a: AreaLike, b: AreaLike) -> bool:
    """Every point of a is in b (boundaries included)."""
    return contains(b, a)


PREDICATES: Dict[str, Callable[[AreaLike, AreaLike], bool]] = {
    "intersects": intersects, "within": within, "contains": contains,
}


def _predicate(op: str) -> Callable[[AreaLike, AreaLike], bool]:
    if op not in PREDICATES:
        raise ValueError(f"op must be one of {list(OPS)}, got {op!r}")
    return PREDICATES[op]


def _may_match(op: str, entity_box: BBox, area_box: BBox) -> bool:
    if op == "intersects":
        return _bbox_overlap(entity_box, area_box)
    if op == "within":
        return _bbox_inside(entity_box, area_box)
    return _bbox_inside(area_box, entity_box)


# -- the geometry of any entity -----------------------------------------------

def geometry_for(kg: TripleStore, entity: str, max_hops: int = 10) -> Optional[Area]:
    """The geometry of any entity: its own HAS_GEOMETRY, else its COVERS footprints, else the footprints of what
    it is DERIVED_FROM (followed up to max_hops). None if it has none."""
    own = geometry_of(kg, entity)
    if own is not None:
        return own
    polygons: List[PolygonCoords] = []
    seen: Set[str] = {entity}
    frontier = [entity]
    for _ in range(max_hops + 1):
        nxt: List[str] = []
        for node in frontier:
            covers = sorted(t[2] for t in kg.find(node, "COVERS"))
            for fp in covers:
                area = geometry_of(kg, fp)
                if area is not None:
                    polygons.extend(area.polygons)
            if covers:
                continue
            for _, _, source in sorted(kg.find(node, "DERIVED_FROM")):
                if source not in seen:
                    seen.add(source)
                    nxt.append(source)
        if polygons or not nxt:
            break
        frontier = nxt
    if not polygons:
        return None
    return Area(tuple(polygons), multi=len(polygons) > 1)


# -- the spatial index --------------------------------------------------------

class _Node:
    __slots__ = ("box", "children", "entries")

    def __init__(self, box: BBox, children: Optional[List["_Node"]] = None,
                 entries: Optional[List[Tuple[BBox, str]]] = None) -> None:
        self.box, self.children, self.entries = box, children, entries


def _union(boxes: Iterable[BBox]) -> BBox:
    boxes = list(boxes)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _str_pack(items: List[Any], box_of: Callable[[Any], BBox], size: int) -> List[List[Any]]:
    """Sort-Tile-Recursive grouping of items into runs of `size` that are close in space."""
    n = len(items)
    slices = max(1, math.ceil(math.sqrt(math.ceil(n / size))))
    per_slice = slices * size
    by_x = sorted(items, key=lambda it: (box_of(it)[0] + box_of(it)[2]))
    groups: List[List[Any]] = []
    for i in range(0, n, per_slice):
        column = sorted(by_x[i:i + per_slice], key=lambda it: (box_of(it)[1] + box_of(it)[3]))
        groups.extend(column[j:j + size] for j in range(0, len(column), size))
    return groups


class SpatialIndex:
    """An R-tree (Sort-Tile-Recursive packed) over every entity with HAS_GEOMETRY in a store.

    It is a snapshot: call rebuild() after ingesting or changing geometries.
    skipped: {entity: reason} for entities left out because their geometry could not be read
        (for example two different geometries for one footprint; see jusar.conflicts()).
    """

    def __init__(self, kg: TripleStore, node_size: int = 16) -> None:
        if node_size < 2:
            raise ValueError("node_size must be at least 2")
        self.kg, self.node_size = kg, node_size
        self._areas: Dict[str, Area] = {}
        self._root: Optional[_Node] = None
        self.rebuild()

    def __len__(self) -> int:
        return len(self._areas)

    def rebuild(self) -> None:
        """Read every geometry from the store again."""
        holders = sorted({t[0] for t in self.kg.find(predicate="HAS_GEOMETRY", inferred=False)})
        self._areas = {}
        self.skipped: Dict[str, str] = {}
        for entity in holders:
            try:
                area = geometry_of(self.kg, entity)
            except GeometryError as exc:      # e.g. two geometries for one footprint: left out, not guessed
                self.skipped[entity] = str(exc)
                continue
            if area is not None:
                self._areas[entity] = area
        entries = [(area.bbox, entity) for entity, area in self._areas.items()]
        if not entries:
            self._root = None
            return
        level = [_Node(_union(b for b, _ in group), entries=group)
                 for group in _str_pack(entries, lambda e: e[0], self.node_size)]
        while len(level) > 1:
            level = [_Node(_union(n.box for n in group), children=group)
                     for group in _str_pack(level, lambda n: n.box, self.node_size)]
        self._root = level[0]

    def candidates(self, box: BBox) -> List[str]:
        """Entities whose bounding box meets `box` (a coarse filter, no exact test)."""
        out: List[str] = []
        stack = [self._root] if self._root is not None else []
        while stack:
            node = stack.pop()
            if not _bbox_overlap(node.box, box):
                continue
            if node.entries is not None:
                out.extend(e for b, e in node.entries if _bbox_overlap(b, box))
            else:
                stack.extend(node.children)
        return sorted(out)

    def search(self, area: AreaLike, op: str = "intersects") -> List[str]:
        """Entities with HAS_GEOMETRY (footprints, AOIs) whose geometry satisfies `op` with `area`, sorted."""
        test = _predicate(op)
        shape = Area.parse(area)
        return [e for e in self.candidates(shape.bbox)
                if _may_match(op, self._areas[e].bbox, shape.bbox) and test(self._areas[e], shape)]

    def acquisitions(self, area: AreaLike, op: str = "intersects") -> List[str]:
        """Acquisitions whose footprint (all of its COVERS footprints together) satisfies `op` with `area`, sorted."""
        test = _predicate(op)
        shape = Area.parse(area)
        near = set(self.candidates(shape.bbox))
        acqs = sorted({t[0] for fp in near for t in self.kg.find(predicate="COVERS", obj=fp, inferred=False)})
        out = []
        for acq in acqs:
            fps = sorted(t[2] for t in self.kg.find(acq, "COVERS", inferred=False) if t[2] in self._areas)
            polygons = tuple(p for fp in fps for p in self._areas[fp].polygons)
            if polygons:
                geom = Area(polygons, multi=len(polygons) > 1)
                if _may_match(op, geom.bbox, shape.bbox) and test(geom, shape):
                    out.append(acq)
        return out


# -- filtering query results --------------------------------------------------

def _keep(kg: TripleStore, entity: str, shape: Area, op: str, cache: Dict[str, Optional[Area]]) -> bool:
    if entity not in cache:
        cache[entity] = geometry_for(kg, entity)
    geom = cache[entity]
    return geom is not None and _may_match(op, geom.bbox, shape.bbox) and PREDICATES[op](geom, shape)


def spatial_filter(kg: TripleStore, results: Results, area: AreaLike, op: str = "intersects",
                   var: Optional[str] = None) -> Any:
    """Keep the results whose entity satisfies `op` with `area`. Entities with no geometry are dropped.

    results: a list of entity names (returns a list), a list of Juuri query rows, or a QueryResult
        (returns a copy with the rows filtered; chains are kept as they are).
    var: for rows, the variable to test, e.g. "?scene". Needed when rows bind several variables.
    """
    _predicate(op)
    shape = Area.parse(area)
    cache: Dict[str, Optional[Area]] = {}
    return filter_results(results, lambda e: _keep(kg, e, shape, op, cache), var)


def spatial_query(kg: TripleStore, spec: Any, area: AreaLike, op: str = "intersects",
                  var: Optional[str] = None) -> QueryResult:
    """Run a Juuri query (kg.query(spec)) and keep the rows whose `var` satisfies `op` with `area`.

    The query's own `limit` applies before the spatial filter, so raise it when the area is selective.
    """
    return spatial_filter(kg, kg.query(spec), area, op, var)
