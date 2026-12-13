"""Common polygon and landed terminal geometry. All results in mm."""

from pcb_common import layer, number, parts, pins, positive, require, xy
from shapely import affinity, set_precision
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import linemerge, unary_union


def polygon(obj, k):
    shell, holes = (obj["outer"], obj.get("holes", [])) if isinstance(obj, dict) else (obj, [])

    def ring(row):
        return [xy(p, k) for p in row]

    shape = Polygon(ring(shell), [ring(h) for h in holes])
    require(shape.is_valid and shape.area > 0, "invalid polygon or cutout")
    return shape


def rect(pt, dims, angle, k):
    w, h = xy(dims, k)
    x, y = pt
    require(min(w, h) > 0, "invalid rectangular dimensions")
    g = box(x - w / 2, y - h / 2, x + w / 2, y + h / 2)
    return affinity.rotate(g, angle, origin=pt) if angle else g


def position(row, k):
    return xy(row.get("center", row), k)


def body(part, k):
    if "body_polygon" in part:
        return polygon(part["body_polygon"], k), True
    if part.get("body") is not None:
        angle = number(part.get("rot", part.get("rotation", 0)), "rotation")
        return rect(position(part, k), part["body"], angle, k), True
    b = part.get("bbox")
    if b:
        x, y = xy([b["minX"], b["minY"]], k)
        r, t = xy([b["maxX"], b["maxY"]], k)
        require(x < r and y < t, "invalid bbox")
        return box(x, y, r, t), False
    return None, False


def pad_shape(p, k):
    if "polygon" in p:
        return polygon(p["polygon"], k)
    s = p.get("shape")
    if not isinstance(s, list) or len(s) < 3:
        return None
    if s[0] not in ("RECT", "ELLIPSE", "OVAL"):
        return None
    w, h = positive(s[1], "pad width") * k, positive(s[2], "pad height") * k
    x, y = pt = position(p, k)
    angle = number(p.get("rot", p.get("rotation", 0)), "pad rotation")
    if s[0] == "RECT":
        if len(s) > 3 and s[3]:
            return None  # corner format varies by source
        return rect(pt, (w, h), angle, 1)
    if s[0] == "ELLIPSE":
        g = affinity.scale(Point(pt).buffer(1, quad_segs=48), w / 2, h / 2, origin=pt)
    elif s[0] == "OVAL":
        dx, dy = max(0, w - h) / 2, max(0, h - w) / 2
        g = LineString([(x - dx, y - dy), (x + dx, y + dy)]).buffer(min(w, h) / 2, quad_segs=48)
    else:
        return None
    return affinity.rotate(g, angle, origin=pt) if angle else g


def face(v):
    value = layer(v)
    return {"1": "top", "2": "bottom", "12": "both"}.get(value, value.lower())


def covers_layer(item, wanted):
    if item.get("layers") is not None:
        return wanted in {layer(s) for s in item["layers"]}
    return "layer" in item and (layer(item["layer"]) == wanted or str(item["layer"]) == "12")


def terminals(data, k):
    for ref, part in parts(data).items():
        for p in pins(part):
            yield ref, {**p, "layer": p.get("layer", part.get("layer"))}, pad_shape(p, k)


def lines(parts_in_mm, grid=1e-7):
    # Split intersections and merge only through degree-two nodes.
    raw = [set_precision(LineString([a, b]), grid) for a, b, _ in parts_in_mm]
    merged = unary_union(raw)
    if merged.is_empty:
        return []
    if merged.geom_type == "LineString":
        return [merged]
    path = linemerge(merged)
    return [path] if path.geom_type == "LineString" else list(path.geoms)
