"""Common read-only JSON I/O. Geometry is normalized to millimetres."""

import argparse
import hashlib
import json
import math
import sys
from collections import defaultdict
from itertools import pairwise
from pathlib import Path

EPS = 1e-8


def require(test, message):
    if not test:
        raise ValueError(message)


def number(x, name, minimum=None):
    require(type(x) in (int, float) and math.isfinite(x), f"{name}: expected finite number")
    if minimum is not None:
        require(x >= minimum, f"{name} must be >= {minimum}")
    return float(x)


def positive(x, name):
    x = number(x, name)
    require(x > 0, f"{name} must be positive")
    return x


def scale(data):
    unit = data.get("unit")
    require(unit in ("mm", "mil"), "declare unit=mm or mil, or use --unit")
    return 1.0 if unit == "mm" else 0.0254


def xy(p, k=1.0):
    if isinstance(p, dict):
        p = [p["x"], p["y"]]
    require(isinstance(p, (list, tuple)) and len(p) == 2, "point must be [x,y]")
    return tuple(number(v, "coordinate") * k for v in p)


def name(x, field):
    require(isinstance(x, str) and x.strip(), f"missing {field}")
    return x


def layer(v):
    require(type(v) in (int, str) and str(v).strip(), "invalid layer")
    return str(v)


def local_file(base, value, suffix):
    p = Path(name(value, "filename"))
    require(
        p.suffix.lower() == suffix and not str(p).startswith(("\\\\", "//")),
        f"expected a local {suffix} file",
    )
    return (base / p).resolve()


def expand(record, base, *, object_pairs_hook=None):
    require(isinstance(record, dict), "expected a JSON object")
    if "source" not in record:
        return record
    data = json.loads(
        local_file(base, record["source"], ".json").read_text(encoding="utf-8-sig"),
        object_pairs_hook=object_pairs_hook,
    )
    if isinstance(data, list):
        data = {"parts": data}
    require(isinstance(data, dict), "invalid source")
    for key in (
        "unit",
        "revision",
        "board",
        "lines",
        "parts",
        "vias",
        "components",
        "tracks",
        "checks",
    ):
        if key in data and key in record:
            require(data[key] == record[key], f"source conflict: {key}")
    return {**data, **record}


def parts(data):
    entries = data.get("parts", data.get("components", []))
    require(isinstance(entries, list), "parts must be an array")
    out = {}
    for p in entries:
        ref = name(p.get("ref", p.get("designator")), "part ref")
        require(ref not in out, f"duplicate component {ref}")
        out[ref] = p
    return out


def pins(part):
    return part.get("pins", part.get("pads", []))


def net_filter(data):
    nets = data.get("nets")
    if nets is None:
        return None
    require(isinstance(nets, list) and nets, "nets must be a nonempty array")
    return set(name(n, "net") for n in nets)


def tracks(data):
    """Return (net, layer) -> [(a,b,width-or-None)], and evidence gaps."""
    k, selected = scale(data), net_filter(data)
    groups, missing = defaultdict(list), []
    require(not (data.get("lines") and data.get("tracks")), "provide lines or tracks, not both")
    rows = data.get("lines") or data.get("tracks", [])
    require(isinstance(rows, list), "lines must be an array")
    for rec in rows:
        net = name(rec.get("net"), "track net")
        if selected and net not in selected:
            continue
        layer_id = layer(rec["layer"])
        coords = rec.get("points")
        if coords is None:
            coords = [rec["a"], rec["b"]]
        require(isinstance(coords, list) and len(coords) >= 2, "track needs two or more points")
        points = [xy(p, k) for p in coords]
        w = rec.get("width")
        if w is not None:
            w = positive(w, "width") * k
        for a, b in pairwise(points):
            if math.dist(a, b) <= EPS:
                missing.append(f"zero-length segment {net}@{layer_id}")
            else:
                groups[net, layer_id].append((a, b, w))
    if not groups:
        missing.append("no matching line segments")
    if selected:
        missing.extend("no segments for " + n for n in sorted(selected - {key[0] for key in groups}))
    if data.get("arcs"):
        missing.append("native arcs not included; supply verified polylines separately")
    if data.get("partial") or data.get("staleRisk"):
        missing.append("partial or potentially stale capture")
    return groups, sorted(set(missing))


def digest(data):
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def main(tool, analyze, *, object_pairs_hook=None):
    parser = argparse.ArgumentParser(description=tool + " / local JSON, no editor access")
    parser.add_argument("input", nargs="?", default="-", help="JSON file or - for stdin")
    parser.add_argument("--unit", choices=("mil", "mm"), help="only for unlabelled data")
    parser.add_argument("--nets", nargs="+", help="net filter for routing tools")
    args = parser.parse_args()
    try:
        if args.input == "-":
            base, raw = Path.cwd(), sys.stdin.buffer.read()
        else:
            path = Path(args.input).resolve()
            base, raw = path.parent, path.read_bytes()
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=object_pairs_hook)
        if isinstance(data, list):
            data = {"parts": data}
        data = expand(data, base, object_pairs_hook=object_pairs_hook)
        if args.unit:
            require(data.get("unit", args.unit) == args.unit, "unit conflict")
            data["unit"] = args.unit
        if args.nets:
            require(tool in ("trace_corners", "return_path", "compare_routes"), "--nets not supported")
            data["nets"] = args.nets
        report = {
            "tool": tool,
            "input_sha256": digest(data),
            "revision": data.get("revision"),
            "input_unit": data.get("unit"),
            **analyze(data, base),
        }
        print(json.dumps(report, allow_nan=False, ensure_ascii=True))
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OSError,
        AttributeError,
        ArithmeticError,
        ImportError,
        RuntimeError,
    ) as exc:
        print(json.dumps({"tool": tool, "status": "error", "error": f"{type(exc).__name__}: {exc}"}))
        sys.exit(2)
