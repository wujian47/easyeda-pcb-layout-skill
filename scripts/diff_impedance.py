"""2-D electrostatic odd-mode solver for symmetric edge-coupled trace pairs."""

import math
import os

from pcb_common import main, number, positive, require, scale


def capacitance(x, y, eps, metal):
    """Per-unit-length C/eps0. One half of the pair at 1 V, symmetry wall at 0 V."""
    import numpy as np

    dx, dy = np.diff(x), np.diff(y)
    require(min(dx.min(), dy.min()) > 0, "degenerate mesh")
    # Each rectangular cell contributes half of each edge's conductance.
    gx = np.zeros((len(y), len(x) - 1))
    gy = np.zeros((len(y) - 1, len(x)))
    gx[:-1] += (eps * dy)[:, None] / (2 * dx)
    gx[1:] += (eps * dy)[:, None] / (2 * dx)
    gy[:, :-1] += (eps / dy)[:, None] * dx / 2
    gy[:, 1:] += (eps / dy)[:, None] * dx / 2

    diag, rhs = np.zeros_like(metal, dtype=float), np.zeros_like(metal, dtype=float)
    for coeff, left, right in ((gx, np.s_[:, :-1], np.s_[:, 1:]), (gy, np.s_[:-1, :], np.s_[1:, :])):
        diag[left] += coeff
        diag[right] += coeff
        rhs[left] += coeff * metal[right]
        rhs[right] += coeff * metal[left]
    diag[metal], rhs[metal] = 1.0, 1.0
    # Eliminate the grounded boundary and prescribed-potential conductor.
    horizontal = (gx * ~(metal[:, :-1] | metal[:, 1:]))[1:-1, 1:-1]
    vertical = (gy * ~(metal[:-1] | metal[1:]))[:, 1:-1]
    rows = []
    for i, h in enumerate(horizontal, 1):
        a = np.diag(diag[i, 1:-1]) - np.diag(h, 1) - np.diag(h, -1)
        b = rhs[i, 1:-1].copy()
        if rows:
            a -= vertical[i - 1, :, None] * rows[-1][:, :-1]
            b += vertical[i - 1] * rows[-1][:, -1]
        rows.append(np.linalg.solve(a, np.column_stack((np.diag(vertical[i]), b))))
    v = np.zeros_like(diag)
    for i in range(len(rows), 0, -1):
        mat = rows[i - 1]
        v[i, 1:-1] = mat[:, -1] + mat[:, :-1] @ v[i + 1, 1:-1]
    return float((gx * np.diff(v, axis=1) ** 2).sum() + (gy * np.diff(v, axis=0) ** 2).sum())


def solve(w, gap, t, er, top, mask, dk_mask, n):
    import numpy as np

    # All dimensions relative to the substrate height. Exact conductor edges.
    def graded(length, count):
        return length * (1 - np.cos(np.linspace(0, math.pi, count + 1))) / 2

    def outside(length):
        u = np.linspace(0, 1, 2 * n + 1)
        return length * np.expm1(7 * u) / math.expm1(7)

    a, b = gap / 2, gap / 2 + w
    far = 18 * max(1, b, 1 + t + mask)
    x = np.r_[graded(a, n), a + graded(w, 2 * n)[1:], b + outside(far)[1:]]
    y = graded(1.0, n)
    if t:
        y = np.r_[y, 1 + graded(t, max(n // 2, 4))[1:]]
    if top is None:
        if mask:
            y = np.r_[y, 1 + t + graded(mask, max(n // 2, 4))[1:]]
        y = np.r_[y, 1 + t + mask + outside(far)[1:]]
        mid = (y[1:] + y[:-1]) / 2
        eps = np.where(mid < 1, er, np.where(mid < 1 + t + mask, dk_mask, 1.0))
    else:
        y = np.r_[y, 1 + t + graded(top, n)[1:]]
        eps = np.full(len(y) - 1, er)
    metal = np.outer((y >= 1) & (y <= 1 + t), (x >= a) & (x <= b))
    c0 = capacitance(x, y, np.ones_like(eps), metal)
    c = c0 * er if top is not None else capacitance(x, y, eps, metal)
    # Zodd = 1/(c_light * sqrt(Codd * Codd_vacuum)).
    return 2 * 376.730313668 / math.sqrt(c0 * c), c / c0, [len(x), len(y)]


def analyze(d, base=None):
    k = scale(d)
    model = d.get("model")
    require(model in ("microstrip", "stripline"), "model must be microstrip or stripline")
    needed = ["width", "gap", "height", "thickness", "er"]
    if model == "stripline":
        needed += ["top_height"]
        require("mask" not in d and "mask_er" not in d, "mask only supported on microstrip")
    else:
        require("top_height" not in d, "microstrip has no top plane")
        if d.get("mask"):
            needed += ["mask_er"]
        else:
            require("mask_er" not in d, "missing positive mask thickness")
    missing = [s for s in needed if d.get(s) is None]
    if missing:
        return {"status": "unknown", "missing": missing, "zdiff_ohm": None}
    h = positive(d["height"], "height")
    er = number(d["er"], "er", 1)
    w, gap = [positive(d[s], s) / h for s in ("width", "gap")]
    t = number(d["thickness"], "thickness", 0) / h
    top = positive(d["top_height"], "top_height") / h if model == "stripline" else None
    mask = number(d.get("mask", 0), "mask", 0) / h
    dk_mask = number(d.get("mask_er", 1), "mask_er", 1)
    n = d.get("resolution", 32)
    require(type(n) is int and 8 <= n <= 40, "resolution must be an integer from 8 to 40")
    coarse = solve(w, gap, t, er, top, mask, dk_mask, n // 2)[0]
    fine, effective, grid = solve(w, gap, t, er, top, mask, dk_mask, n)
    delta = abs(coarse - fine)
    require(math.isfinite(fine) and fine > 0, "invalid numerical solution")
    target, tol = d.get("target_ohm"), d.get("tolerance_pct")
    result = {
        "status": "ok",
        "model": model,
        "height_mm": h * k,
        "zdiff_ohm": round(fine, 5),
        "zodd_ohm": round(fine / 2, 5),
        "effective_er_odd": round(effective, 6),
        "mesh_nodes": grid,
        "refinement_delta_ohm": round(delta, 6),
        "estimate_only": True,
        "within_target": None,
    }
    if target is not None:
        target = positive(target, "target_ohm")
        result["offset_pct"] = round(100 * (fine / target - 1), 4)
        if tol is not None:
            window = number(tol, "tolerance_pct", 0) * target / 100
            result["within_target"] = abs(fine - target) <= window
            if not result["within_target"]:
                result["status"] = "review"
            if abs(abs(fine - target) - window) <= delta:
                result["status"] = "review"
                result["near_tolerance_boundary"] = True
    else:
        require(tol is None, "tolerance_pct requires target_ohm")
    if delta / fine > 0.01:
        result.update(status="review", refine_mesh=True)
    return result


if __name__ == "__main__":
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    main("diff_impedance", analyze)
