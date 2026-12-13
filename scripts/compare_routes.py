"""Compare the same nets in multiple snapshots, with hard gates before preferences."""

from collections import Counter
from pathlib import Path

import return_path
import trace_corners
from pcb_common import (
    EPS,
    digest,
    expand,
    layer,
    main,
    name,
    net_filter,
    number,
    require,
    scale,
    tracks,
    xy,
)


def net_geometry(d, groups, net):
    from pcb_geometry import lines, terminals
    from shapely import STRtree
    from shapely.geometry import LineString, Point

    k = scale(d)
    shapes, ids, endings, unresolved = [], [], [], []
    lengths, via_count, branch = {}, 0, False
    for (n, lid), rows in groups.items():
        if n != net:
            continue
        paths = lines(rows)
        lengths[lid] = sum(p.length for p in paths)
        deg = Counter(tuple(p.coords[i]) for p in paths for i in (0, -1))
        endings += [(lid, *pt) for pt, num in deg.items() if num == 1]
        branch |= any(val > 2 for val in deg.values())
        if any(width is None for _, _, width in rows):
            unresolved.append(f"{net}: missing width")
        for a, b, w in rows:
            path = LineString([a, b])
            shapes.append(({lid}, path.buffer(w / 2) if w else path))
    levels = set(lengths)
    for ref, p, shape in terminals(d, k):
        if p.get("net") != net:
            continue
        ids.append(ref + "." + str(p.get("n", "?")))
        if shape is None or p.get("layer") is None or p.get("n") is None:
            unresolved.append(f"{net}: pad geometry or id unavailable")
            continue
        lid = layer(p["layer"])
        shapes.append((levels if lid == "12" else {lid}, shape))
    if "vias" not in d:
        unresolved.append("via list not supplied")
    for v in d.get("vias", []):
        if v.get("net") != net:
            continue
        via_count += 1
        if not v.get("layers") or v.get("diameter") is None:
            unresolved.append(f"{net}: via span or diameter not supplied")
            continue
        radius = number(v["diameter"], "diameter", 0) * k / 2
        require(radius > 0, "invalid via")
        shapes.append(({layer(z) for z in v["layers"]}, Point(xy(v, k)).buffer(radius)))
    if not ids and len(levels) == 1:
        ids = [f"{lid}/{x:.6f}/{y:.6f}" for lid, x, y in endings]
    if len(ids) < 2 or len(set(ids)) != len(ids):
        unresolved.append(f"{net}: ambiguous or missing endpoints")
    tree = STRtree([g for _, g in shapes])
    seen, pending = set(), [0] if shapes else []
    while pending:
        i = pending.pop()
        if i in seen:
            continue
        seen.add(i)
        layers, shape = shapes[i]
        for j in tree.query(shape, predicate="dwithin", distance=EPS):
            if j not in seen and layers & shapes[j][0]:
                pending.append(j)
    if len(seen) != len(shapes):
        unresolved.append(f"{net}: disconnected or missing copper in geometry")
    return {
        "terminals": sorted(ids),
        "length_by_layer_mm": lengths,
        "via_count": via_count,
        "length_mm": sum(lengths.values()),
        "branched": branch or len(ids) > 2,
    }, unresolved


def analyze(d, base=None):
    base = Path.cwd() if base is None else base
    unit, nets = d.get("unit"), net_filter(d)
    require(nets, "declare the same nets for all candidates")
    scale(d)
    choices = d["candidates"]
    require(isinstance(choices, list) and len(choices) >= 2, "need at least two candidates")
    require(
        len({name(c["name"], "name") for c in choices}) == len(choices), "duplicate candidate names"
    )
    pairs = d.get("pairs", [])
    for p, n in pairs:
        require(p in nets and n in nets and p != n, "invalid pair")
    forbidden = {
        "planes",
        "checks",
        "parts",
        "lines",
        "vias",
        "source",
        "tracks",
        "components",
    } & d.keys()
    require(not forbidden, "provide evidence inside each candidate")
    ref_eval = bool(d.get("references"))
    rows = []
    for candidate in choices:
        data = expand(candidate, base)
        require(data.get("unit", unit) == unit, "candidate units differ")
        if "nets" in data:
            require(net_filter(data) == nets, "candidate net selection differs")
        data.update(unit=unit, nets=sorted(nets))
        for key in (
            "preferred_deg",
            "snap_mm",
            "jog_span_mm",
            "references",
            "alternate",
            "layer_order",
            "max_stitch_distance",
        ):
            if key in data:
                require(key in d and d[key] == data[key], f"use shared {key}")
            if key in d:
                data[key] = d[key]
        groups, missing = tracks(data)
        failed, details = [], {}
        checks = data.get("checks", {})
        revision = data.get("revision")
        if type(revision) not in (int, str) or revision == "" or checks.get("revision") != revision:
            missing.append("checks need a matching revision")
        for key in ("failed_items", "violations", "ratlines"):
            v = checks.get(key)
            if type(v) is not int or v < 0:
                missing.append("missing check: " + key)
            elif v:
                (missing if key == "failed_items" else failed).append(f"{key}={v}")
        if checks.get("drc") == "failed":
            failed.append("DRC failed")
        elif checks.get("drc") != "passed":
            missing.append("no complete DRC pass")
        if checks.get("connected") is False:
            failed.append("disconnected net")
        elif checks.get("connected") is not True:
            missing.append("connectivity unverified")
        for n in sorted(nets):
            details[n], lack = net_geometry(data, groups, n)
            missing.extend(lack)
        corners = trace_corners.analyze(data)
        missing.extend(corners["missing"])
        counts = corners["counts"]
        metrics = {
            "length_mm": round(sum(v["length_mm"] for v in details.values()), 7),
            "vias": sum(v["via_count"] for v in details.values()),
            "acute": counts.get("acute", 0),
            "near_right": counts.get("near_right", 0),
            "below_preference": counts.get("below_preference", 0),
            "spikes": counts.get("spike", 0),
            "short_steps": counts.get("short_step", 0),
            "overlap_mm": sum(o["repeated_length_mm"] for o in corners["overlap"]),
        }
        if pairs:
            if any(details[n]["branched"] for pair in pairs for n in pair):
                missing.append("pair skew requires unbranched nets")
            metrics["max_planar_skew_mm"] = round(
                max(abs(details[p]["length_mm"] - details[n]["length_mm"]) for p, n in pairs), 7
            )
        reference = None
        if data.get("planes") is not None and not ref_eval:
            missing.append("supply shared references to compare these planes")
        if ref_eval:
            reference = return_path.analyze(data, base)
            missing.extend(reference["missing"])
            metrics.update(
                uncovered_mm=sum(z["uncovered_mm"] for z in reference["segments"]),
                longest_gap_mm=max([z["longest_gap_mm"] for z in reference["segments"]], default=0.0),
                uncovered_band_mm2=sum(z["uncovered_band_mm2"] or 0 for z in reference["segments"]),
                return_alerts=len(reference["alerts"]),
            )
        for key, bound in d.get("limits", {}).items():
            require(key in metrics, "unknown or unavailable metric " + key)
            if metrics[key] > number(bound, key, 0) + EPS:
                failed.append("exceeds " + key)
        if ref_eval and reference["missing"]:
            for key in ("uncovered_mm", "longest_gap_mm", "uncovered_band_mm2", "return_alerts"):
                metrics[key] = None
        rows.append(
            {
                "name": candidate["name"],
                "revision": revision,
                "input_sha256": digest(data),
                "metrics": metrics,
                "nets": details,
                "checks": checks,
                "failed": failed,
                "missing": sorted(set(missing)),
                "return_alerts": reference["alerts"] if reference else None,
            }
        )
    signatures = {
        tuple((n, tuple(v["terminals"])) for n, v in r["nets"].items())
        for r in rows
        if not r["missing"] and not r["failed"]
    }
    for r in rows:
        if len(signatures) > 1:
            r["missing"].append("terminal sets differ across candidates")
        r["status"] = "fail" if r["failed"] else "unknown" if r["missing"] else "ok"
    allowed = [r for r in rows if r["status"] == "ok"]
    keys = d.get("objectives", list(rows[0]["metrics"]))
    require(
        isinstance(keys, list) and keys and set(keys) <= rows[0]["metrics"].keys(), "invalid objectives"
    )

    def dominates(a, b):
        delta = [a["metrics"][i] - b["metrics"][i] for i in keys]
        return max(delta) <= EPS and min(delta) < -EPS

    front = [x["name"] for x in allowed if not any(dominates(y, x) for y in allowed)]
    status = "ok" if len(allowed) >= 2 else "unknown"
    if not allowed and all(r["status"] == "fail" for r in rows):
        status = "fail"
    return {
        "status": status,
        "scope": "selected planar traces; no delay or vertical length",
        "objectives": keys,
        "reference_evaluated": ref_eval,
        "candidates": rows,
        "eligible": [r["name"] for r in allowed],
        "pareto": front if len(allowed) >= 2 else [],
    }


if __name__ == "__main__":
    main("compare_routes", analyze)
