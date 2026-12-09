"""The page's world map: the kit's country outlines (Natural Earth, public domain), projected and thinned at build
time into SVG path data, so the page draws a map with no map library and no outside request.

Equal Earth projection (Šavrič, Patterson and Jenny, 2018): equal-area, so a large country is not drawn larger than
its share of the world, which matters when countries are shaded. Antarctica is left out. Standard library only.

    build(countries) -> {"viewbox": [w, h], "projection": "Equal Earth", "source": ..., "countries": [
        {"cc": "KE", "d": "M512.3,240.1L...Z", "at": [x, y]}, ...]}

`at` is where a marker for the country goes: the centroid of its largest outline, moved to the nearest point of
that outline's own interior scan line when the centroid falls outside it (a crescent-shaped country).
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

WIDTH = 1000.0
A1, A2, A3, A4 = 1.340264, -0.081106, 0.000893, 0.003796
M = math.sqrt(3) / 2
X_MAX = math.pi / (M * A1)                      # x at longitude 180 on the equator
SCALE = WIDTH / (2 * X_MAX)
LAT_TOP, LAT_BOTTOM = 84.0, -58.0               # the frame: north of Greenland's tip to south of Cape Horn
TOLERANCE = 0.35                                 # thinning, in map units (the map is 1000 units wide)
MIN_AREA = 1.2                                   # an island smaller than this is left out, unless it is the country
LEFT_OUT = ("AQ",)


def _raw(lon: float, lat: float) -> tuple[float, float]:
    theta = math.asin(M * math.sin(math.radians(lat)))
    t2 = theta * theta
    t6 = t2 * t2 * t2
    x = math.radians(lon) * math.cos(theta) / (M * (A1 + 3 * A2 * t2 + t6 * (7 * A3 + 9 * A4 * t2)))
    y = theta * (A1 + A2 * t2 + t6 * (A3 + A4 * t2))
    return x, y


Y_TOP = _raw(0, LAT_TOP)[1]
HEIGHT = round((Y_TOP - _raw(0, LAT_BOTTOM)[1]) * SCALE, 1)


def project(lon: float, lat: float) -> tuple[float, float]:
    """Longitude and latitude in degrees to map units: x 0 to 1000 left to right, y 0 at the top of the frame."""
    x, y = _raw(lon, max(-90.0, min(90.0, lat)))
    return (x + X_MAX) * SCALE, (Y_TOP - y) * SCALE


def area(ring: list[tuple[float, float]]) -> float:
    s = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        s += x1 * y2 - x2 * y1
    return s / 2


def thin(points: list[tuple[float, float]], tolerance: float = TOLERANCE) -> list[tuple[float, float]]:
    """Douglas-Peucker on an open line: keep the points that stand more than `tolerance` off the simplified line."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = points[a], points[b]
        dx, dy = bx - ax, by - ay
        norm = math.hypot(dx, dy)
        far, at = 0.0, -1
        for k in range(a + 1, b):
            px, py = points[k]
            d = abs(dx * (py - ay) - dy * (px - ax)) / norm if norm else math.hypot(px - ax, py - ay)
            if d > far:
                far, at = d, k
        if far > tolerance:
            keep[at] = True
            stack.append((a, at))
            stack.append((at, b))
    return [p for p, k in zip(points, keep) if k]


def thin_ring(ring: list[tuple[float, float]], tolerance: float = TOLERANCE) -> list[tuple[float, float]]:
    """A closed outline, thinned in two halves split at its two most distant-in-order points, so the start point
    is not a fixed corner of every outline. Returns the ring without a repeated closing point."""
    if ring and ring[0] == ring[-1]:
        ring = ring[:-1]
    if len(ring) < 4:
        return ring
    half = len(ring) // 2
    first = thin(ring[:half + 1], tolerance)
    second = thin(ring[half:] + ring[:1], tolerance)
    return first[:-1] + second[:-1]


def inside(x: float, y: float, ring: list[tuple[float, float]]) -> bool:
    hit = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


def marker_point(ring: list[tuple[float, float]]) -> tuple[float, float]:
    """The outline's centroid, or, when that is outside the outline, the middle of the widest stretch of the
    outline along the centroid's own horizontal line."""
    a = area(ring)
    if not a:
        return ring[0]
    cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        f = x1 * y2 - x2 * y1
        cx += (x1 + x2) * f
        cy += (y1 + y2) * f
    cx, cy = cx / (6 * a), cy / (6 * a)
    if inside(cx, cy, ring):
        return cx, cy
    xs = sorted(x1 + (cy - y1) * (x2 - x1) / (y2 - y1)
                for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]) if (y1 > cy) != (y2 > cy))
    spans = [(xs[k + 1] - xs[k], (xs[k] + xs[k + 1]) / 2) for k in range(0, len(xs) - 1, 2)]
    return (max(spans)[1], cy) if spans else (cx, cy)


def _num(v: float) -> str:
    s = f"{v:.1f}"
    return s[:-2] if s.endswith(".0") else s


def path(rings: list[list[tuple[float, float]]]) -> str:
    return "".join("M" + "L".join(f"{_num(x)},{_num(y)}" for x, y in r) + "Z" for r in rings)


def build(countries: list[dict], source: str = "") -> dict:
    out = []
    merged: dict[str, list] = {}                   # the kit lists some codes twice (a country and its territory)
    for c in countries:
        merged.setdefault(c["cc"], []).extend(c["rings"])
    for cc in sorted(merged):
        if cc in LEFT_OUT:
            continue
        rings = [[project(lon, lat) for lon, lat in ring] for ring in merged[cc] if ring]
        if not rings:
            continue
        rings.sort(key=lambda r: -abs(area(r)))
        kept = [thin_ring(rings[0])]
        if len(kept[0]) < 3 or abs(area(kept[0])) < 0.3:   # too small to keep a shape: a small triangle on its spot
            x = sum(p[0] for p in rings[0]) / len(rings[0])
            y = sum(p[1] for p in rings[0]) / len(rings[0])
            kept = [[(x - 0.6, y + 0.5), (x + 0.6, y + 0.5), (x, y - 0.6)]]
        for r in rings[1:]:
            if abs(area(r)) < MIN_AREA:
                break
            t = thin_ring(r)
            if len(t) >= 3:
                kept.append(t)
        mx, my = marker_point(kept[0])
        out.append({"cc": cc, "d": path(kept), "at": [round(mx, 1), round(my, 1)]})
    return {"viewbox": [int(WIDTH), HEIGHT], "projection": "Equal Earth", "source": source, "countries": out}


@lru_cache(maxsize=4)
def _cached(path_str: str, mtime_ns: int, size: int) -> str:
    doc = json.loads(Path(path_str).read_text(encoding="utf-8"))
    src = "Natural Earth admin 0 countries (public domain), through the tic-doctrine kit; projected and thinned by Relief"
    return json.dumps(build(doc["countries"], src), ensure_ascii=False, separators=(",", ":")) + "\n"


def world_json(kit_countries: Path) -> str:
    """The map file's text for the kit's countries.json; built once per process for the same file."""
    st = kit_countries.stat()
    return _cached(str(kit_countries), st.st_mtime_ns, st.st_size)
