"""Offline EasyEDA Pro transfer and physical stack checks. No editor operations."""

import json
from collections import Counter, defaultdict
from pathlib import Path

from pcb_common import (
    digest,
    layer,
    local_file,
    main,
    name,
    number,
    positive,
    require,
    scale,
)


def unique_keys(pairs):
    obj = {}
    for k, value in pairs:
        require(k not in obj, f"duplicate JSON key {k}")
        obj[k] = value
    return obj


def records(value, base):
    """Accept inline data or a trusted, explicitly named local export."""
    if isinstance(value, str):
        suffix = Path(value).suffix.lower()
        require(suffix in (".json", ".net"), "export must be .json or JSON .net")
        text = local_file(base, value, suffix).read_text(encoding="utf-8-sig")
        return json.loads(text, object_pairs_hook=unique_keys)
    return value


class Check:
    def __init__(self):
        self.findings = []
        self.missing = []
        self.alerts = []

    def issue(self, code, **where):
        self.findings.append(dict(code=code, **where))

    def result(self, **stats):
        state = "review" if self.alerts else "ok"
        if self.missing:
            state = "unknown"
        if self.findings:
            state = "fail"
        return dict(
            status=state, findings=self.findings, missing=self.missing, alerts=self.alerts, **stats
        )


def net_value(value, at, check):
    # Empty strings refer to explicitly unassigned numbers. They do not prove an NC marker.
    if value is None:
        check.missing.append(f"{at}: net")
    else:
        require(isinstance(value, str) and value == value.strip(), f"{at}: invalid net")
    return value


def netlist(doc, side, check):
    components, pins = {}, {}
    if doc is None:
        return components, pins
    items = doc.get("components")
    require(isinstance(items, dict), f"{side}: expected components map")
    if doc.get("partial") or doc.get("staleRisk"):
        check.missing.append(f"{side}: partial or stale capture")
    for key, row in items.items():
        p = row["props"]
        if side == "schematic" and p.get("Convert to PCB") == "no":
            continue
        ref = name(p.get("Designator"), "Designator")
        require(ref == ref.strip(), "ambiguous designator")
        if "?" in ref:
            check.missing.append(f"{side} {ref}: designator not assigned")
        if ref in components:
            check.issue("duplicate_designator", side=side, ref=ref)
            continue
        components[ref] = p
        uid = p.get("Unique ID")
        if not isinstance(uid, str) or not uid.strip():
            check.missing.append(f"{side} {ref}: Unique ID")
        elif uid != key:
            check.issue("inconsistent_uid", side=side, ref=ref)
        if not isinstance(p.get("Footprint"), str) or not p["Footprint"].strip():
            check.missing.append(f"{side} {ref}: Footprint")
        for field in ("Add into BOM", "Convert to PCB"):
            if p.get(field) not in ("yes", "no"):
                check.missing.append(f"{side} {ref}: {field}")
        if side == "pcb" and p.get("Convert to PCB") == "no":
            check.issue("board_part_excluded", ref=ref)
        info = row.get("pinInfoMap")
        if not info:
            check.missing.append(f"{side} {ref}: pinInfoMap")
            continue
        for pin, entry in info.items():
            name(pin, "pin number")
            if "number" not in entry:
                check.missing.append(f"{side} {ref}.{pin}: number")
            elif pin != entry["number"]:
                check.issue("inconsistent_pin_number", side=side, ref=ref, pin=pin)
            pins[ref, pin] = net_value(entry.get("net"), f"{side} {ref}.{pin}", check)
    if not components:
        check.missing.append(f"{side}: no transferable components")
    return components, pins


def compare_pins(a, b, side, check):
    for ref, pin in sorted(a.keys() | b.keys()):
        k = (ref, pin)
        if k not in a or k not in b:
            check.issue(
                "extra_pin" if k not in a else "missing_pin",
                side=side,
                ref=ref,
                pin=pin,
            )
        elif a[k] is not None and b[k] is not None and a[k] != b[k]:
            check.issue("net_mismatch", side=side, ref=ref, pin=pin, expected=a[k], actual=b[k])


def possible_splits(parts, pins):
    """Separate exports may agree on the same bad split. A dotted name alone is not evidence."""
    groups = defaultdict(list)
    by_part = defaultdict(set)
    for ref, pin in pins:
        by_part[ref].add(pin)
    for ref, props in parts.items():
        stem, dot, suffix = ref.rpartition(".")
        if dot and stem and suffix.isdigit() and props.get("Footprint") and props.get("Device"):
            groups[stem, props["Device"], props["Footprint"]].append(ref)
    for (stem, _, _), refs in groups.items():
        numbers = [by_part[r] for r in refs]
        if len(refs) > 1 and all(numbers) and len(set.union(*numbers)) == sum(map(len, numbers)):
            yield dict(code="possible_split_device", base=stem, refs=sorted(refs))


def transfer(data):
    c = Check()
    a, b = data.get("schematic"), data.get("pcb")
    src, sp = netlist(a, "schematic", c)
    dst, bp = netlist(b, "pcb", c)
    if a and b and a.get("revision") and b.get("revision") and a["revision"] != b["revision"]:
        c.missing.append("netlists have different revisions")
    if "intent" not in data:
        c.alerts.extend(possible_splits(src, sp) if src else possible_splits(dst, bp))
    if "intent" in data:
        intent = {}
        for ref, row in data["intent"].items():
            name(ref, "intent ref")
            for pin, net in row.items():
                name(pin, "intent pin")
                intent[ref, pin] = net_value(net, f"intent {ref}.{pin}", c)
        require(intent, "intent must contain all intended board pins")
        if a is not None:
            compare_pins(intent, sp, "schematic", c)
        elif b is not None:
            compare_pins(intent, bp, "pcb", c)
    if a is not None and b is not None:
        if any(
            not isinstance(o.get("projectId"), str) or not o["projectId"].strip() for o in (a, b)
        ):
            c.missing.append("projectId")
        elif a["projectId"] != b["projectId"]:
            c.issue("different_project")
        for ref in sorted(src.keys() ^ dst.keys()):
            c.issue("missing_part" if ref in src else "extra_part", ref=ref)
        for ref in sorted(src.keys() & dst.keys()):
            for key in (
                "Unique ID",
                "Footprint",
                "Device",
                "Add into BOM",
                "Convert to PCB",
                "Supplier Part",
                "Manufacturer Part",
                "Name",
            ):
                x, y = src[ref].get(key), dst[ref].get(key)
                if (x or "") != (y or ""):
                    c.issue("property_mismatch", ref=ref, field=key)
        compare_pins(sp, bp, "pcb", c)
    elif "intent" not in data or (a is None and b is None):
        c.missing.append("need two netlists or one netlist and independent intent")
    if ("schematic" in data and a is None) or ("pcb" in data and b is None):
        c.missing.append("null netlist")
    pins = bp if b is not None else sp
    result = c.result(
        schematic_parts=len(src) if a is not None else None,
        pcb_parts=len(dst) if b is not None else None,
        logical_pins=len(pins),
        named_nets=len({v for v in pins.values() if v}),
        unassigned=sum(v == "" for v in pins.values()),
        intent_checked="intent" in data and bool(pins),
    )
    return result, bp


def pad_check(data, pins):
    c = Check()
    pads = data.get("pads")
    if not pins or not pads:
        c.missing.append("need PCB netlist and complete numbered pad list")
        return c.result()
    require(isinstance(pads, list), "pads must be a list")
    if data["pcb"].get("partial") or data["pcb"].get("staleRisk"):
        c.missing.append("partial or stale PCB capture")
    counts = Counter()
    seen = set()
    for row in pads:
        ref = name(row.get("ref"), "pad ref")
        pin = name(row.get("pin"), "pad number")
        uid = name(row.get("id"), "pad id")
        if (ref, uid) in seen:
            c.issue("repeated_pad_record", ref=ref, pin=pin)
            continue
        seen.add((ref, uid))
        counts[ref, pin] += 1
        net = net_value(row.get("net"), f"{ref}.{pin} pad {uid}", c)
        if (ref, pin) not in pins:
            c.issue("unexpected_pad", ref=ref, pin=pin)
        elif pins[ref, pin] is None:
            c.missing.append(f"{ref}.{pin}: board net")
        elif net is not None and net != pins[ref, pin]:
            c.issue(
                "pad_net_mismatch",
                ref=ref,
                pin=pin,
                id=uid,
                expected=pins[ref, pin],
                actual=net,
            )
    expected = {k: 1 for k in pins}
    for ref, fields in data.get("pad_counts", {}).items():
        for pin, n in fields.items():
            require(
                type(n) is int and n > 0,
                "expected pad counts must be positive integers",
            )
            if (ref, pin) not in pins:
                c.issue("expected_pin_missing", ref=ref, pin=pin)
                continue
            expected[ref, pin] = n
    for (ref, pin), n in sorted(expected.items()):
        if counts[ref, pin] != n:
            c.issue("pad_count", ref=ref, pin=pin, expected=n, actual=counts[ref, pin])
    return c.result(
        physical_pads=len(seen),
        numbered_groups=len(counts),
        shared_numbers=sum(n > 1 for n in counts.values()),
    )


def stack_check(data):
    c = Check()
    stack = data.get("stackup") or {}
    active = data.get("active_copper")
    if "unit" in data:
        require(stack.get("unit", data["unit"]) == data["unit"], "stackup unit conflict")
        stack = {**stack, "unit": data["unit"]}
    rows = stack.get("layers")
    if not rows or not active or not stack.get("unit"):
        c.missing.append("need active_copper IDs, stackup.layers and stackup.unit")
        return c.result()
    require(
        isinstance(rows, list) and isinstance(active, list),
        "layers and active_copper must be arrays",
    )
    if stack.get("partial") or stack.get("staleRisk"):
        c.missing.append("partial or stale stackup")
    factor = scale(stack)
    active = [layer(i) for i in active]
    require(len(active) == len(set(active)), "duplicate active copper ID")
    order = sorted(rows, key=lambda a: number(a["zIndex"], "zIndex"))
    require(len({x["zIndex"] for x in order}) == len(order), "ambiguous zIndex")
    keep = [i for i, x in enumerate(order) if x["kind"] == "copper"]
    if not keep:
        c.missing.append("physical copper rows")
        return c.result()
    # Exclude exterior printing and mask. Preserve multiple dielectric plies.
    depth, previous = 0.0, None
    ids, centres, gaps = [], [], []
    for x in order[keep[0] : keep[-1] + 1]:
        thick = positive(x["thickness"], "physical thickness") * factor
        if x["kind"] == "copper":
            lid = layer(x["layerId"])
            if previous is not None:
                gaps.append(round(depth - previous, 7))
                if depth <= previous:
                    c.issue("no_dielectric", layers=[ids[-1], lid])
            centres.append(depth + thick / 2)
            ids.append(lid)
            previous = depth + thick
        else:
            require(x["kind"] == "dielectric", "unresolved material between copper layers")
        depth += thick
    require(len(ids) == len(set(ids)), "duplicate physical copper ID")
    if set(ids) != set(active):
        c.issue("copper_set_mismatch", active=active, physical=ids)
    if "expected_order" in data:
        expected = data["expected_order"]
        require(isinstance(expected, list) and expected, "expected_order must be a list")
        if ids != [layer(i) for i in expected]:
            c.issue("unexpected_layer_order", physical=ids)
    if "expected_gaps_mm" in data:
        require(isinstance(data["expected_gaps_mm"], list), "expected_gaps_mm must be a list")
        targets = [positive(x, "expected gap") for x in data["expected_gaps_mm"]]
        tol = number(data["gap_tolerance_mm"], "gap tolerance", 0)
        if len(gaps) != len(targets) or any(
            abs(a - b) > tol + 1e-10 for a, b in zip(gaps, targets, strict=True)
        ):
            c.issue("dielectric_mismatch", expected_mm=targets, actual_mm=gaps)
    return c.result(
        physical_order=ids,
        gaps_mm=gaps,
        centres_mm=[round(z - centres[0], 7) for z in centres],
        copper_and_dielectric_mm=round(depth, 7),
    )


def analyze(data, base=None):
    base = base or Path.cwd()
    keys = ("schematic", "pcb", "pads", "stackup", "intent")
    d = {**data, **{k: records(data[k], base) for k in keys if k in data}}
    results = {}
    missing = []
    if d.get("partial") or d.get("staleRisk"):
        missing.append("partial or stale input")
    for k in ("schematic", "pcb", "stackup"):
        source = d.get(k)
        if (
            source
            and d.get("revision")
            and source.get("revision")
            and source["revision"] != d["revision"]
        ):
            missing.append(f"{k}: revision differs from requested revision")
    if any(k in d for k in ("schematic", "pcb", "intent")):
        results["transfer"], board = transfer(d)
    else:
        board = {}
    if "pads" in d or "pad_counts" in d:
        results["pads"] = pad_check(d, board)
    if any(k in d for k in ("active_copper", "stackup", "expected_order", "expected_gaps_mm")):
        results["stackup"] = stack_check(d)
    require(results, "supply netlists, pad records or a physical stack")
    limit = d.get("detail_limit", 20)
    require(
        limit is None or type(limit) is int and limit >= 0,
        "detail_limit must be null or a nonnegative integer",
    )
    for result in results.values():
        result["finding_counts"] = dict(Counter(item["code"] for item in result["findings"]))
        result["missing_count"] = len(result["missing"])
        result["alert_count"] = len(result["alerts"])
        for k in ("missing", "findings", "alerts"):
            result[k] = result[k][:limit]
    statuses = {v["status"] for v in results.values()}
    if missing:
        statuses.add("unknown")
    status = next(k for k in ("fail", "unknown", "review", "ok") if k in statuses)
    return {
        "status": status,
        "checks": results,
        "missing": missing,
        "not_checked": sorted({"transfer", "pads", "stackup"} - results.keys()),
        "evidence_sha256": {k: digest(d[k]) for k in keys if k in d},
        "scope": "selected records only; no copper connectivity, DRC or fabrication check",
    }


if __name__ == "__main__":
    main("board_preflight", analyze, object_pairs_hook=unique_keys)
