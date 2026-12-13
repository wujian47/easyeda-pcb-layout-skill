"""Inspect same-net, same-layer linework after noding and merging."""

import math
from collections import Counter, defaultdict

from pcb_common import EPS, main, number, positive, scale, tracks, xy


def vector(p, q):
    return q[0] - p[0], q[1] - p[1]


def angle(u, v):
    return math.degrees(math.atan2(abs(u[0] * v[1] - u[1] * v[0]), u[0] * v[0] + u[1] * v[1]))


def analyze(d, base=None):
    from pcb_geometry import covers_layer, lines, terminals
    from shapely.geometry import Point

    groups, missing = tracks(d)
    k = scale(d)
    pref = number(d.get("preferred_deg", 120), "preferred_deg", 90)
    if pref > 180:
        raise ValueError("preferred_deg must be <= 180")
    span = positive(d.get("jog_span_mm", 0.6), "jog_span_mm")
    grid = positive(d.get("snap_mm", 1e-6), "snap_mm")
    lands = defaultdict(list)
    selected = {n for n, _ in groups}
    for ref, p, shape in terminals(d, k):
        if p.get("net") not in selected:
            continue
        if shape is None:
            missing.append(ref + ": unmodelled pad")
        elif p.get("layer") is not None:
            lands[p.get("net")].append((p, shape))
        else:
            missing.append(ref + ": missing pad layer")
    for v in d.get("vias", []):
        if v.get("net") not in selected:
            continue
        if not v.get("diameter"):
            missing.append(str(v.get("net")) + ": missing via diameter")
        else:
            lands[v.get("net")].append(
                (v, Point(xy(v, k)).buffer(positive(v["diameter"], "diameter") * k / 2))
            )
    events, excluded, ambiguous, junctions, overlap = [], [], [], [], []
    for (net, lid), rows in sorted(groups.items()):
        paths = lines(rows, grid)
        if not paths or any(math.dist(a, b) < grid * 1.42 for a, b, _ in rows):
            missing.append(f"{net}@{lid}: collapsed on snap grid")
            if not paths:
                continue
        info = {"net": net, "layer": lid}
        surplus = sum(math.dist(a, b) for a, b, _ in rows) - sum(p.length for p in paths)
        if surplus > grid * (len(rows) * 2 + 1):
            overlap.append({**info, "repeated_length_mm": round(surplus, 6)})
        degree = Counter(tuple(p.coords[i]) for p in paths for i in (0, -1))
        junctions.extend(
            {**info, "point_mm": pt, "arms": count} for pt, count in degree.items() if count > 2
        )
        copper = [g for p, g in lands[net] if covers_layer(p, lid)]

        unknown = [g for p, g in lands[net] if "layer" not in p and not p.get("layers")]

        def record(event, points, copper=copper, unknown=unknown):
            points = [Point(p) for p in points]
            if any(g.distance(p) <= grid for p in points for g in copper):
                excluded.append(event)
            elif any(g.distance(p) <= grid for p in points for g in unknown):
                ambiguous.append(event)
                missing.append(
                    f"{event['net']}@{event['layer']}: via layer span needed at possible terminal"
                )
            else:
                events.append(event)

        for path in paths:
            pts = list(path.coords)
            closed = pts[0] == pts[-1] and degree[pts[0]] == 2
            if closed:
                pts = [pts[-2]] + pts + [pts[1]]
            for i in range(1, len(pts) - 1):
                p = pts[i]
                if closed and i == len(pts) - 2:
                    continue
                theta = angle(vector(p, pts[i - 1]), vector(p, pts[i + 1]))
                if theta >= pref - 1e-3:
                    continue
                kind = (
                    "acute"
                    if theta < 89.999
                    else "near_right"
                    if theta <= 100.001
                    else "below_preference"
                )
                event = {**info, "kind": kind, "point_mm": p, "angle_deg": round(theta, 4)}
                record(event, [p])
            # Search for forward, parallel flanks separated by a short detour.
            for i in range(1, len(pts) - 2):
                p = pts[i]
                u = vector(pts[i - 1], p)
                if angle(u, vector(p, pts[i + 1])) < 0.05:
                    continue
                length, offsets, steps = 0.0, [], 0
                for j in range(i + 1, len(pts) - 1):
                    q = pts[j]
                    length += math.dist(q, pts[j - 1])
                    if length > span + EPS:
                        break
                    dx, dy = vector(p, q)
                    offsets.append((u[0] * dy - u[1] * dx) / math.hypot(*u))
                    if angle(u, vector(q, pts[j + 1])) > 0.05:
                        continue
                    height = max(map(abs, offsets))
                    if height <= 2 * grid:
                        continue
                    kind = "spike" if abs(offsets[-1]) <= 2 * grid else "short_step"
                    # An isolated parallel shift is ordinary fanout. Flag repeated steps.
                    if kind == "short_step":
                        if angle(vector(pts[j - 1], q), vector(q, pts[j + 1])) < 0.05:
                            continue
                        steps += 1
                        if steps < 2:
                            continue
                    event = {
                        **info,
                        "kind": kind,
                        "point_mm": p,
                        "end_mm": q,
                        "height_mm": round(height, 7),
                        "path_mm": round(length, 7),
                    }
                    record(event, pts[i : j + 1])
                    break
    return {
        "status": "review" if events or overlap else "unknown" if missing else "ok",
        "counts": dict(Counter(e["kind"] for e in events)),
        "findings": events,
        "on_terminal": excluded,
        "possible_terminal": ambiguous,
        "junctions": junctions,
        "overlap": overlap,
        "missing": sorted(set(missing)),
        "groups": len(groups),
        "scope": "line centerlines",
        "terminals_provided": any(lands.values()),
        "parameters": {"preferred_deg": pref, "jog_span_mm": span, "snap_mm": grid},
    }


if __name__ == "__main__":
    main("trace_corners", analyze)
