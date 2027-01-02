"""Measure projected signal coverage over supplied filled reference copper."""

from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from pcb_common import (
    EPS,
    layer,
    local_file,
    main,
    name,
    positive,
    require,
    scale,
    tracks,
    xy,
)


def pieces(geom):
    if geom.is_empty:
        return []
    if geom.geom_type in ("LineString", "LinearRing"):
        return [geom]
    return [p for g in getattr(geom, "geoms", []) for p in pieces(g)]


def band_gaps(uncovered, center_gaps, alternate):
    """Locate connected areas of unsupported trace copper, including edge-only gaps."""
    todo = [uncovered]
    rows = []
    while todo:
        piece = todo.pop()
        if piece.is_empty or piece.area <= EPS:
            continue
        if piece.geom_type != "Polygon":
            todo.extend(getattr(piece, "geoms", ()))
            continue
        rows.append(
            dict(
                area_mm2=piece.area,
                bounds_mm=piece.bounds,
                sample_mm=piece.representative_point().coords[0],
                edge_only=piece.intersection(center_gaps).length <= EPS,
                alternate_mm2=None if alternate is None else piece.intersection(alternate).area,
            )
        )
    return sorted(rows, key=lambda row: (-row["area_mm2"], row["bounds_mm"]))


def analyze(d, base=None):
    from pcb_geometry import polygon
    from shapely import from_wkb
    from shapely.geometry import LineString, Point
    from shapely.ops import linemerge, unary_union

    base = Path.cwd() if base is None else base
    groups, missing = tracks(d)
    k = scale(d)
    refs = {layer(a): layer(b) for a, b in d.get("references", {}).items()}
    alt = {layer(a): layer(b) for a, b in d.get("alternate", {}).items()}
    planes = {layer(a): b for a, b in d.get("planes", {}).items()}
    fingerprints, geometric, found = {}, {}, []
    order = [layer(v) for v in d.get("layer_order", [])]
    require(len(order) == len(set(order)), "duplicate layer")
    alerts = []

    @lru_cache(None)
    def copper(lid):
        row = planes.get(lid)
        if row is None:
            missing.append(f"missing reference copper on {lid}")
            return None
        name(row.get("net"), f"reference net {lid}")
        if row.get("connected") is not True:
            missing.append(f"{lid}: connectivity to reference net not verified")
        if row.get("connected") is False:
            alerts.append(f"{lid}: disconnected reference")
        if "wkb_mm" in row:
            require("polygons" not in row, "choose one copper source per layer")
            raw = local_file(base, row["wkb_mm"], ".wkb").read_bytes()
            try:
                geom = from_wkb(raw)
            except Exception as e:
                raise ValueError("invalid WKB") from e
        elif "polygons" in row:
            require(isinstance(row["polygons"], list), "polygons must be a list")
            geom = unary_union([polygon(p, k) for p in row["polygons"]])
        else:
            missing.append(f"{lid}: need filled polygons or WKB, not a pour outline")
            return None
        require(
            geom.is_valid and (geom.is_empty or geom.geom_type in ("Polygon", "MultiPolygon")),
            "reference copper must be valid polygons",
        )
        fingerprints[lid] = sha256(geom.wkb).hexdigest()
        return geom

    for (net, lid), segments in sorted(groups.items()):
        center = unary_union([LineString([a, b]) for a, b, _ in segments])
        geometric[net, lid] = center
        primary = refs.get(lid)
        if primary is None:
            missing.append(f"{net}@{lid}: reference layer unknown")
            continue
        require(primary != lid, "signal and reference layer must differ")
        if order:
            require(lid in order and primary in order, "unknown layer in layer_order")
            if abs(order.index(lid) - order.index(primary)) != 1:
                alerts.append(f"{net}@{lid}: nonadjacent reference {primary}")
        plane = copper(primary)
        if plane is None:
            continue
        gap = center.difference(plane)
        spans = pieces(gap)
        if len(spans) > 1:
            spans = pieces(linemerge(spans))
        spans.sort(key=lambda line: -line.length)
        fallback = alt.get(lid)
        require(fallback not in (lid, primary), "alternate reference must be distinct")
        other = copper(fallback) if fallback is not None else None
        area = frac = regions = None
        if any(width is None for _, _, width in segments):
            missing.append(f"{net}@{lid}: missing trace width")
        else:
            band = unary_union(
                [LineString([a, b]).buffer(width / 2, quad_segs=16) for a, b, width in segments]
            )
            uncovered = band.difference(plane)
            area = uncovered.area
            frac = 1 - area / band.area
            regions = band_gaps(uncovered, gap, other)
        if gap.length > EPS or (area is not None and area > EPS):
            alerts.append(f"{net}@{lid}: uncovered copper")
        found.append(
            dict(
                net=net,
                layer=lid,
                reference=primary,
                reference_net=planes[primary]["net"],
                length_mm=center.length,
                uncovered_mm=gap.length,
                longest_gap_mm=spans[0].length if spans else 0,
                uncovered_band_mm2=area,
                band_fraction_covered=frac,
                band_gaps=regions,
                alternate=fallback,
                gaps=[
                    dict(
                        length_mm=g.length,
                        start_mm=g.coords[0],
                        end_mm=g.coords[-1],
                        alternate_mm=None if other is None else g.intersection(other).length,
                    )
                    for g in spans
                    if g.length > EPS
                ],
            )
        )

    # Each via can serve many transitions. Never share results across board reads.
    @lru_cache(None)
    def ring_contact(lid, center_xy, radius, drill_radius):
        pt = Point(center_xy)
        ring = pt.buffer(radius).difference(pt.buffer(drill_radius))
        return ring.intersection(copper(lid)).area > EPS

    # Coincident traces outside a blind/buried via's accessible layers do not join it.
    vias = d.get("vias", [])
    transitions = list(d.get("transitions", []))
    explicit = "transitions" in d
    signal_sites = defaultdict(list)
    signal_nets = {net for net, _ in geometric}
    for via in vias:
        net = via.get("net")
        if net not in signal_nets:
            continue
        point = Point(xy(via, k))
        allowed = via.get("layers")
        require(allowed is None or isinstance(allowed, (list, tuple)), "via layers must be a list")
        accessible = {layer(s) for s in (allowed or [])}
        signal_sites[net].append((point, accessible))
        hits = {
            lid for (n, lid), path in geometric.items() if n == net and path.distance(point) <= 1e-5
        }
        if len(hits) < 2:
            continue
        if not accessible:
            missing.append(f"{net}: signal via layers unknown at {xy(via, k)} mm")
            continue
        joined = [lid for n, lid in geometric if n == net and lid in (hits & accessible)]
        if len(joined) < 2:
            continue
        if explicit:
            covered_here = {
                layer(z[field])
                for z in transitions
                if z.get("net") == net and point.distance(Point(xy(z["at"], k))) <= 1e-5
                for field in ("from", "to")
            }
            if not set(joined) <= covered_here:
                missing.append(f"{net}: incomplete transitions at {xy(via, k)} mm")
        elif len(joined) == 2:
            transitions.append({"net": net, "at": via, "from": joined[0], "to": joined[1]})
        else:
            missing.append(f"{net}: specify multi-branch transitions at {xy(via, k)} mm")
    joins = []
    max_dist = d.get("max_stitch_distance")
    max_dist = None if max_dist is None else positive(max_dist, "max_stitch_distance") * k
    for z in transitions:
        net = name(z.get("net"), "transition net")
        a, b = layer(z["from"]), layer(z["to"])
        if (net, a) not in geometric and (net, b) not in geometric:
            if not d.get("nets") or net in d["nets"]:
                missing.append(f"{net}: transition without signal segments")
            continue
        pos = xy(z["at"], k)
        record = {"net": net, "at_mm": pos, "from": a, "to": b}
        record["signal_basis"] = "explicit" if explicit else "via_layers"
        joins.append(record)
        if a == b or not all(
            (net, lid) in geometric and geometric[net, lid].distance(Point(pos)) <= 1e-5
            for lid in (a, b)
        ):
            missing.append(f"{net}: transition endpoints not confirmed")
            record["status"] = "unknown"
            continue
        spans = [s for point, s in signal_sites[net] if point.distance(Point(pos)) <= 1e-5]
        if spans and not any({a, b} <= s for s in spans):
            missing.append(f"{net}: signal via does not confirm both layers at {pos} mm")
            record["status"] = "unknown"
            continue
        if isinstance(z["at"], dict) and "layers" in z["at"]:
            claimed = z["at"]["layers"]
            require(isinstance(claimed, (list, tuple)), "transition layers must be a list")
            if not {a, b} <= {layer(s) for s in claimed}:
                missing.append(f"{net}: declared span does not cover both layers at {pos} mm")
                record["status"] = "unknown"
                continue
        u, v = refs.get(a), refs.get(b)
        if None in (u, v) or copper(u) is None or copper(v) is None:
            record["status"] = "unknown"
            missing.append(f"{net}: unknown transition references")
            continue
        if u == v:
            record["status"] = "same_reference"
            continue
        if planes[u]["net"] != planes[v]["net"]:
            record["status"] = "different_reference_nets"
            alerts.append(f"{net}: check different reference networks")
            continue
        candidates = []
        at_point = Point(pos)
        for g in vias:
            if g.get("net") != planes[u]["net"] or not g.get("layers"):
                continue
            if not {u, v} <= {layer(s) for s in g["layers"]}:
                continue
            if not all(key in g for key in ("diameter", "hole")):
                continue
            r = positive(g["diameter"], "diameter") * k / 2
            hole = positive(g["hole"], "hole") * k / 2
            require(hole < r, "invalid annular ring")
            center_xy = xy(g, k)
            if all(ring_contact(lid, center_xy, r, hole) for lid in (u, v)):
                candidates.append((Point(center_xy).distance(at_point), list(center_xy)))
        if not candidates:
            record["status"] = "unverified"
            missing.append(f"{net}: no stitching via verified on both references")
            continue
        distance, at = min(candidates)
        record.update(nearest_mm=distance, via_mm=at, status="ring_contact")
        if max_dist is not None and distance > max_dist + EPS:
            record["status"] = "too_far"
            alerts.append(f"{net}: stitching distance above target")
    many = defaultdict(set)
    for net, lid in groups:
        many[net].add(lid)
    for net, ids in many.items():
        covered = {
            z[side] for z in joins if z["net"] == net and z["status"] != "unknown"
            for side in ("from", "to")
        }
        if len(ids) > 1 and not ids <= covered:
            missing.append(f"{net}: not all signal layers have a known transition")
    return {
        "status": "review" if alerts else "unknown" if missing else "ok",
        "scope": "projection and identified transitions only",
        "segments": found,
        "transitions": joins,
        "alerts": sorted(set(alerts)),
        "missing": sorted(set(missing)),
        "plane_sha256": fingerprints,
    }


if __name__ == "__main__":
    main("return_path", analyze)
