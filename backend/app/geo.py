"""Plot boundary geometry: validation and area, standard library only.

Coordinates are WGS84 (EPSG:4326) in GeoJSON order [longitude, latitude].

Area is NOT computed from raw degrees. Every vertex is projected with the ellipsoidal Lambert
Azimuthal Equal-Area projection centred on the polygon (Snyder, "Map Projections: A Working Manual",
USGS PP 1395, eqs. 3-11/3-12 and 24-16..24-18). The projection preserves area on the WGS84
ellipsoid, so the planar (shoelace) area of the projected ring is the ellipsoidal area of the polygon
whose edges are straight in the projection; for field-sized plots that differs from geodesic edges by
far less than measurement error. 1 rai = 1,600 m^2.

Validity rules (also used by the Flutter editor for live feedback; the API is authoritative):
one closed exterior ring, no holes, 3..MAX_VERTICES distinct vertices, finite coordinates in range,
no repeated consecutive vertices, no self-intersection or touching, area at least MIN_AREA_M2.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

WGS84_A = 6378137.0
WGS84_F = 1 / 298.257223563
WGS84_E2 = WGS84_F * (2 - WGS84_F)
WGS84_E = math.sqrt(WGS84_E2)

SQM_PER_RAI = 1600.0
SQM_PER_NGAN = 400.0
SQM_PER_SQUARE_WA = 4.0

MAX_VERTICES = 1000
MIN_AREA_M2 = 1.0
MAX_AREA_M2 = 100_000_000.0  # 100 km^2 (62,500 rai): larger is almost certainly a drawing mistake
MAX_SPAN_DEG = 1.0  # a plot wider than this is a drawing mistake (and stays far from the antimeridian)


class GeometryError(ValueError):
    """Invalid boundary. `code` is stable for clients; the message is for people."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class PolygonInfo:
    ring: list[tuple[float, float]]  # closed, counter-clockwise, [lon, lat]
    area_m2: float
    centroid: tuple[float, float]  # vertex mean (lon, lat), used as a label point
    bbox: tuple[float, float, float, float]  # min_lon, min_lat, max_lon, max_lat

    @property
    def vertex_count(self) -> int:
        return len(self.ring) - 1

    @property
    def area_rai(self) -> float:
        return self.area_m2 / SQM_PER_RAI

    def geojson(self) -> dict:
        return {"type": "Polygon", "coordinates": [[[lon, lat] for lon, lat in self.ring]]}


def rai_ngan_wa(area_m2: float) -> tuple[int, int, float]:
    """Thai land units: (rai, ngan, square wa). 1 rai = 4 ngan = 400 square wa."""
    rai = int(area_m2 // SQM_PER_RAI)
    rest = area_m2 - rai * SQM_PER_RAI
    ngan = int(rest // SQM_PER_NGAN)
    wa = (rest - ngan * SQM_PER_NGAN) / SQM_PER_SQUARE_WA
    return rai, ngan, wa


# ---------- ellipsoidal Lambert Azimuthal Equal-Area ----------
def _q(phi: float) -> float:
    s = math.sin(phi)
    return (1 - WGS84_E2) * (
        s / (1 - WGS84_E2 * s * s) - (1 / (2 * WGS84_E)) * math.log((1 - WGS84_E * s) / (1 + WGS84_E * s))
    )


_QP = _q(math.pi / 2)
AUTHALIC_RADIUS = WGS84_A * math.sqrt(_QP / 2)


def _authalic_latitude(phi: float) -> float:
    return math.asin(max(-1.0, min(1.0, _q(phi) / _QP)))


class EqualAreaProjection:
    """Oblique ellipsoidal LAEA centred at (lon0, lat0), in metres."""

    def __init__(self, lon0: float, lat0: float):
        phi1 = math.radians(lat0)
        self.lam0 = math.radians(lon0)
        beta1 = _authalic_latitude(phi1)
        self.sin_b1, self.cos_b1 = math.sin(beta1), math.cos(beta1)
        m1 = math.cos(phi1) / math.sqrt(1 - WGS84_E2 * math.sin(phi1) ** 2)
        self.d = WGS84_A * m1 / (AUTHALIC_RADIUS * self.cos_b1)

    def forward(self, lon: float, lat: float) -> tuple[float, float]:
        beta = _authalic_latitude(math.radians(lat))
        dlam = math.radians(lon) - self.lam0
        sin_b, cos_b = math.sin(beta), math.cos(beta)
        cos_dlam = math.cos(dlam)
        b = AUTHALIC_RADIUS * math.sqrt(2 / (1 + self.sin_b1 * sin_b + self.cos_b1 * cos_b * cos_dlam))
        x = b * self.d * cos_b * math.sin(dlam)
        y = (b / self.d) * (self.cos_b1 * sin_b - self.sin_b1 * cos_b * cos_dlam)
        return x, y


def _signed_area(points: list[tuple[float, float]]) -> float:
    """Shoelace area of an open ring (positive when counter-clockwise)."""
    total = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return total / 2


def ring_area_m2(ring_open: list[tuple[float, float]]) -> float:
    """Ellipsoidal area in m^2 of an open ring of (lon, lat) vertices."""
    lons = [p[0] for p in ring_open]
    lats = [p[1] for p in ring_open]
    proj = EqualAreaProjection((min(lons) + max(lons)) / 2, (min(lats) + max(lats)) / 2)
    return abs(_signed_area([proj.forward(lon, lat) for lon, lat in ring_open]))


# ---------- segment intersection ----------
def _orient(a, b, c) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a, b, p, eps: float) -> bool:
    return (
        min(a[0], b[0]) - eps <= p[0] <= max(a[0], b[0]) + eps
        and min(a[1], b[1]) - eps <= p[1] <= max(a[1], b[1]) + eps
    )


def _segments_touch(p1, p2, q1, q2, eps: float) -> bool:
    """True if closed segments p1p2 and q1q2 share any point (crossing, touching or overlapping)."""
    d1, d2 = _orient(q1, q2, p1), _orient(q1, q2, p2)
    d3, d4 = _orient(p1, p2, q1), _orient(p1, p2, q2)
    if ((d1 > eps and d2 < -eps) or (d1 < -eps and d2 > eps)) and (
        (d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps)
    ):
        return True
    return (
        (abs(d1) <= eps and _on_segment(q1, q2, p1, 1e-9))
        or (abs(d2) <= eps and _on_segment(q1, q2, p2, 1e-9))
        or (abs(d3) <= eps and _on_segment(p1, p2, q1, 1e-9))
        or (abs(d4) <= eps and _on_segment(p1, p2, q2, 1e-9))
    )


def _first_self_intersection(points: list[tuple[float, float]]) -> tuple[int, int] | None:
    n = len(points)
    # Tolerance in m^2 for the orientation test (points in metres): about 1 mm over 1 km edges.
    eps = 1e-3
    for i in range(n):
        a1, a2 = points[i], points[(i + 1) % n]
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue  # neighbours share a vertex by construction
            if _segments_touch(a1, a2, points[j], points[(j + 1) % n], eps):
                return i, j
    return None


# ---------- validation ----------
def _position(value, index: int) -> tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise GeometryError("invalid_position", f"vertex {index} must be [longitude, latitude]")
    lon, lat = value
    if isinstance(lon, bool) or isinstance(lat, bool) or not all(isinstance(v, (int, float)) for v in value):
        raise GeometryError("invalid_position", f"vertex {index} must contain numbers")
    lon, lat = float(lon), float(lat)
    if not (math.isfinite(lon) and math.isfinite(lat)):
        raise GeometryError("invalid_position", f"vertex {index} is not a finite number")
    if not (-180 <= lon <= 180) or not (-90 <= lat <= 90):
        raise GeometryError(
            "coordinate_out_of_range", f"vertex {index} is outside longitude -180..180 / latitude -90..90"
        )
    return lon, lat


def validate_polygon(geometry) -> PolygonInfo:
    """Validate a GeoJSON Polygon and return it normalised (closed, counter-clockwise) with its area."""
    if not isinstance(geometry, dict) or geometry.get("type") != "Polygon":
        raise GeometryError("not_a_polygon", "boundary must be a GeoJSON object with type 'Polygon'")
    rings = geometry.get("coordinates")
    if not isinstance(rings, list) or not rings:
        raise GeometryError("not_a_polygon", "Polygon coordinates must be a list of rings")
    if len(rings) > 1:
        raise GeometryError("holes_not_supported", "only one exterior ring is supported (no holes)")
    ring = rings[0]
    if not isinstance(ring, list):
        raise GeometryError("not_a_polygon", "the ring must be a list of positions")
    if len(ring) > MAX_VERTICES + 1:
        raise GeometryError("too_many_vertices", f"at most {MAX_VERTICES} vertices are allowed")
    positions = [_position(v, i) for i, v in enumerate(ring)]
    if len(positions) < 4:
        raise GeometryError("too_few_vertices", "a polygon needs at least 3 vertices plus the closing vertex")
    if positions[0] != positions[-1]:
        raise GeometryError("ring_not_closed", "the last vertex must repeat the first one (closed ring)")
    open_ring = positions[:-1]
    for i in range(len(open_ring)):
        if open_ring[i] == open_ring[(i + 1) % len(open_ring)]:
            raise GeometryError("repeated_vertex", f"vertex {i} repeats the next vertex")
    if len(set(open_ring)) < 3:
        raise GeometryError("too_few_vertices", "a polygon needs at least 3 distinct vertices")

    lons = [p[0] for p in open_ring]
    lats = [p[1] for p in open_ring]
    if max(lons) - min(lons) > MAX_SPAN_DEG or max(lats) - min(lats) > MAX_SPAN_DEG:
        raise GeometryError("too_large", f"a plot may span at most {MAX_SPAN_DEG} degree in each direction")

    proj = EqualAreaProjection((min(lons) + max(lons)) / 2, (min(lats) + max(lats)) / 2)
    projected = [proj.forward(lon, lat) for lon, lat in open_ring]
    crossing = _first_self_intersection(projected)
    if crossing is not None:
        raise GeometryError(
            "self_intersection", f"edges {crossing[0]} and {crossing[1]} cross or touch (self-intersecting shape)"
        )
    signed = _signed_area(projected)
    area = abs(signed)
    if area < MIN_AREA_M2:
        raise GeometryError("area_too_small", f"the area must be at least {MIN_AREA_M2:g} m^2")
    if area > MAX_AREA_M2:
        raise GeometryError("too_large", "the area is larger than 100 km^2")
    if signed < 0:  # GeoJSON (RFC 7946) exterior rings are counter-clockwise
        open_ring = list(reversed(open_ring))
    closed = open_ring + [open_ring[0]]
    centroid = (sum(lons) / len(lons), sum(lats) / len(lats))
    return PolygonInfo(
        ring=closed, area_m2=area, centroid=centroid, bbox=(min(lons), min(lats), max(lons), max(lats))
    )
