#!/usr/bin/env python3
"""Read one rectangular pad and a selected via group as JSON. Geometry only."""
import argparse
import json
import math
import sys
from pathlib import Path

GRID = 40  # Uniform intervals on each axis, including both edges.


def pair(value, name):
    if (not isinstance(value, list) or len(value) != 2 or
            any(type(v) not in (int, float) or not math.isfinite(v) for v in value)):
        raise ValueError(f"{name} must be a pair of finite numbers")
    return tuple(value)


def distribution(data):
    if not isinstance(data, dict) or data.get("unit") not in ("mm", "mil"):
        raise ValueError("unit must be mm or mil")
    scale = 1.0 if data["unit"] == "mm" else 0.0254
    cx, cy = pair(data.get("center"), "center")
    w, h = pair(data.get("size"), "size")
    if min(w, h) <= 0:
        raise ValueError("size must be positive")
    vias = data.get("vias")
    if not isinstance(vias, list) or not vias:
        raise ValueError("vias must be a nonempty array of coordinate pairs")
    pts = [pair(p, f"vias[{i}]") for i, p in enumerate(vias)]
    if len(set(pts)) != len(pts):
        raise ValueError("duplicate via centers")
    # Subtract the pad center before conversion to preserve translation invariance.
    points = [((x - cx) * scale, (y - cy) * scale) for x, y in pts]
    w, h = w * scale, h * scale
    n = len(points)
    dx, dy = [math.fsum(axis) / n for axis in zip(*points)]

    def halves(axis):
        neg = sum(p[axis] < -1e-9 for p in points)
        pos = sum(p[axis] > 1e-9 for p in points)
        return {"negative": neg, "on_axis": n - neg - pos, "positive": pos}

    min_pitch = min((math.dist(a, b) for i, a in enumerate(points)
                     for b in points[:i]), default=None)
    # Distance to a set is 1-Lipschitz. Half a cell diagonal bounds sampling error.
    sx, sy = w / GRID, h / GRID
    samples = ((i * sx - w / 2, j * sy - h / 2)
               for i in range(GRID + 1) for j in range(GRID + 1))
    farthest, loc = max((min(math.dist(q, p) for p in points), q) for q in samples)
    return {
        "count": n,
        "outside_center_count": sum(abs(x) > w / 2 + 1e-9 or abs(y) > h / 2 + 1e-9
                                    for x, y in points),
        "x": halves(0), "y": halves(1),
        "centroid_offset_mm": [round(dx, 6), round(dy, 6)],
        "centroid_distance_mm": round(math.hypot(dx, dy), 6),
        "min_center_distance_mm": None if min_pitch is None else round(min_pitch, 6),
        "farthest_nearest_center": {
            "sample_mm": farthest,
            "sample_offset_mm": [round(v, 6) for v in loc],
            "max_sampling_error_mm": math.hypot(sx, sy) / 2,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", default="-", help="JSON file or - for stdin")
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
        result = distribution(json.loads(raw.decode("utf-8-sig")))
        print(json.dumps(result, allow_nan=False))
    except (OSError, ValueError, OverflowError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
