"""Check component bodies and pads against peers, board and keepouts."""

from pcb_common import EPS, main, number, parts, pins, require, scale


def analyze(data, base=None):
    from pcb_geometry import body, face, pad_shape, polygon
    from shapely import STRtree

    k, records = scale(data), parts(data)
    gap = {key: number(data.get(key, 0), key, 0) * k for key in ("body_gap", "pad_gap", "edge_gap")}
    issues, missing, shapes = [], [], {"body": [], "pad": []}
    scope = data.get("scope", "both")
    require(scope in ("both", "body", "pad"), "scope must be body, pad or both")
    outline = polygon(data["outline"], k) if data.get("outline") is not None else None
    if not records:
        missing.append("no parts")
    if data.get("partial") or data.get("staleRisk"):
        missing.append("partial or potentially stale capture")
    if "edge_gap" in data and outline is None:
        missing.append("edge_gap requires an outline")
    exclusions = [
        (str(r.get("id", i)), face(r.get("layer", "both")), polygon(r["polygon"], k))
        for i, r in enumerate(data.get("keepouts", []))
    ]
    for ref, part in records.items():
        side = face(part["layer"])
        require(side in ("top", "bottom", "both"), "use top, bottom or both for component layer")
        if scope != "pad":
            g, reliable = body(part, k)
            if not reliable:
                missing.append(ref + (": bbox proxy" if g is not None else ": no body"))
            if g is not None:
                shapes["body"].append((ref, ref, side, g, reliable))
        if scope != "body":
            if "pins" not in part and "pads" not in part:
                missing.append(ref + ": no pad data")
            for i, p in enumerate(pins(part)):
                label = ref + "." + str(p.get("n", i))
                g = pad_shape(p, k)
                if g is None:
                    missing.append(label + ": unsupported pad")
                    continue
                layer = face(p.get("layer", part["layer"]))
                require(layer in ("top", "bottom", "both"), "unknown pad layer")
                shapes["pad"].append((ref, label, layer, g, True))

    def same(a, b):
        return a == b or "both" in (a, b)

    def report(kind, a, b, rule, measured, required, exact):
        issues.append(
            dict(
                kind=kind,
                a=a,
                b=b,
                rule=rule,
                distance_mm=round(measured, 7),
                required_mm=round(required, 7),
                proxy=not exact,
            )
        )

    for kind, rows in shapes.items():
        tree = STRtree([row[3] for row in rows])
        spacing = gap[kind + "_gap"]
        for i, (ref, label, side, g, exact) in enumerate(rows):
            if outline is not None:
                d = outline.boundary.distance(g)
                if not outline.covers(g):
                    report(kind, label, "outline", "outside", d, gap["edge_gap"], exact)
                elif d + EPS < gap["edge_gap"]:
                    report(kind, label, "outline", "edge_gap", d, gap["edge_gap"], exact)
            for tag, where, area in exclusions:
                require(where in ("top", "bottom", "both"), "invalid keepout layer")
                if same(side, where) and area.intersects(g):
                    report(kind, label, tag, "keepout", 0, 0, exact)
            for j in sorted(tree.query(g, predicate="dwithin", distance=spacing)):
                if j <= i:
                    continue
                other, tag, where, h, truth = rows[j]
                if ref == other or not same(side, where):
                    continue
                d = g.distance(h)
                if g.intersects(h):
                    rule = "touch" if g.touches(h) else "overlap"
                elif d + EPS < spacing:
                    rule = "clearance"
                else:
                    continue
                report(kind, label, tag, rule, d, spacing, exact and truth)
    confirmed = sum(not item["proxy"] for item in issues)
    return {
        "status": "fail" if confirmed else "unknown" if missing else "ok",
        "scope": scope,
        "components": len(records),
        "outline_checked": outline is not None,
        "body_count": len(shapes["body"]),
        "pad_count": len(shapes["pad"]),
        "thresholds_mm": gap,
        "confirmed": confirmed,
        "issues": issues,
        "missing": missing,
    }


if __name__ == "__main__":
    main("component_collision", analyze)
