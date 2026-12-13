"""Score measurable placement goals after checking hard geometry constraints."""

import math
from collections import defaultdict

import component_collision
from pcb_common import EPS, main, name, parts, pins, positive, require, scale


def analyze(data, base=None):
    from pcb_geometry import body, position

    k, records = scale(data), parts(data)
    check = component_collision.analyze(data)
    endpoints, nets = defaultdict(list), defaultdict(list)
    for ref, p in records.items():
        for pin in pins(p):
            pt = position(pin, k)
            if pin.get("n") is not None:
                endpoints[f"{ref}.{pin['n']}"].append(pt)
            if pin.get("net"):
                nets[pin["net"]].append(pt)

    def span(values):
        return max(values) - min(values)

    hpwl = {
        n: sum(span(axis) for axis in zip(*pts, strict=True))
        for n, pts in nets.items()
        if len(pts) >= 2
    }
    goals = data.get("goals", [])
    require(isinstance(goals, list), "goals must be an array")
    missing, violations, metrics = list(check["missing"]), [], []
    if not goals:
        missing.append("no scoring goals")
    for goal in goals:
        kind = name(goal["kind"], "kind")
        target = positive(goal["target"], "target") * k
        weight = positive(goal.get("weight", 1), "weight")
        value = None
        if kind == "pin_distance":
            a, b = goal["pins"]
            if len(endpoints[a]) == len(endpoints[b]) == 1:
                require(a != b, "identical endpoints")
                value = math.dist(endpoints[a][0], endpoints[b][0])
        elif kind == "hpwl":
            value = hpwl.get(goal["net"])
        elif kind in ("align_x", "align_y", "gap"):
            refs = goal["refs"]
            require(isinstance(refs, list) and len(set(refs)) >= 2, "need distinct refs")
            if all(r in records for r in refs):
                if kind == "gap":
                    a, b = [body(records[r], k) for r in refs]
                    if a[1] and b[1]:
                        value = a[0].distance(b[0])
                else:
                    value = span([position(records[r], k)[int(kind == "align_y")] for r in refs])
        else:
            raise ValueError("unsupported goal " + kind)
        result = {"goal": goal, "value_mm": value, "weight": weight, "points": None}
        if value is None:
            missing.append(f"missing or ambiguous goal input {len(metrics)}")
        else:
            larger = kind == "gap"
            fraction = value / target if larger else target / max(value, EPS)
            result["points"] = 100 * min(1, fraction)
            if goal.get("limit") is not None:
                bound = positive(goal["limit"], "limit") * k
                outside = value + EPS < bound if larger else value > bound + EPS
                if outside:
                    violations.append(len(metrics))
        metrics.append(result)
    known = all(row["points"] is not None for row in metrics)
    score = None
    if metrics and known:
        score = round(
            sum(r["points"] * r["weight"] for r in metrics) / sum(r["weight"] for r in metrics), 3
        )
    failed = check["status"] == "fail" or violations
    status = "fail" if failed else "unknown" if missing else "ok"
    return {
        "status": status,
        "score": score if status == "ok" else None,
        "soft_score": score,
        "goals": metrics,
        "hard_goal_violations": violations,
        "hpwl_mm": {n: round(v, 6) for n, v in hpwl.items()},
        "geometry": {i: v for i, v in check.items() if i != "missing"},
        "missing": missing,
    }


if __name__ == "__main__":
    main("layout_score", analyze)
