"""Offline, synthetic regressions. No live EDA or network access."""

# ruff: noqa: E402
import json
import math
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import compare_routes as routes
import component_collision as collision
import diff_impedance as impedance
import layout_score as layout
import return_path as reference
import trace_corners as corners
import via_distribution


def load(asset):
    return json.loads((ROOT / "assets" / (asset + ".json")).read_text(encoding="utf-8"))


class Placement(unittest.TestCase):
    def setUp(self):
        self.d = load("placement")

    def test_sides(self):
        self.assertEqual(collision.analyze(self.d)["status"], "ok")
        self.d["parts"][2]["layer"] = 1
        self.assertEqual(collision.analyze(self.d)["confirmed"], 1)
        r = layout.analyze(self.d)
        self.assertIsNone(r["score"])
        self.assertIsNotNone(r["soft_score"])

    def test_rotation(self):
        d = dict(
            unit="mm",
            scope="body",
            parts=[
                dict(ref="U1", x=0, y=0, layer=1, body=[4, 1]),
                dict(ref="U2", x=0, y=1.7, layer=1, body=[1, 1]),
            ],
        )
        self.assertEqual(collision.analyze(d)["status"], "ok")
        d["parts"][0]["rot"] = 90
        self.assertEqual(collision.analyze(d)["issues"][0]["rule"], "overlap")

    def test_pad_clearance(self):
        self.d["pad_gap"] = 1.2
        self.assertEqual(collision.analyze(self.d)["issues"][0]["kind"], "pad")
        self.d["parts"][1]["pins"][0]["layer"] = 2
        self.assertEqual(collision.analyze(self.d)["status"], "ok")
        self.d["parts"][1]["pins"][0]["layer"] = 12
        self.assertEqual(collision.analyze(self.d)["confirmed"], 1)

    def test_proxy_and_unknown(self):
        p = self.d["parts"][0]
        del p["body"]
        p["bbox"] = dict(minX=0, minY=1, maxX=7, maxY=7)
        r = collision.analyze(self.d)
        self.assertEqual(r["status"], "unknown")
        self.assertTrue(r["issues"][0]["proxy"])
        self.assertIsNone(layout.analyze(self.d)["score"])

    def test_hole_and_keepout(self):
        self.d["outline"] = {"outer": self.d["outline"], "holes": [[[2, 3], [4, 3], [4, 4], [2, 4]]]}
        self.d["keepouts"] = [dict(id="J", layer=2, polygon=[[2, 3], [5, 3], [5, 5], [2, 5]])]
        r = collision.analyze(self.d)
        self.assertEqual({q["rule"] for q in r["issues"]}, {"outside", "keepout", "edge_gap"})
        edge = next(q for q in r["issues"] if q["rule"] == "edge_gap")
        self.assertEqual((edge["a"], edge["distance_mm"]), ("U1.1", 0.1))

    def test_goals(self):
        r = layout.analyze(self.d)
        self.assertAlmostEqual(r["score"], 84.594, places=3)
        self.assertAlmostEqual(r["hpwl_mm"]["VDD"], 1.8)
        self.d["goals"][0]["limit"] = 1
        self.assertEqual(layout.analyze(self.d)["status"], "fail")
        self.d["goals"][0]["pins"][0] = "X1.99"
        self.assertEqual(layout.analyze(self.d)["status"], "unknown")
        self.assertIsNone(layout.analyze(self.d)["soft_score"])

    def test_via_spread(self):
        d = load("vias")
        a = via_distribution.distribution(d)
        self.assertEqual(a["centroid_offset_mm"], [0, 0])
        d["vias"] = [[x / 5, y / 5] for x, y in d["vias"]]
        b = via_distribution.distribution(d)
        self.assertGreater(
            b["farthest_nearest_center"]["sample_mm"], a["farthest_nearest_center"]["sample_mm"]
        )


class Section(unittest.TestCase):
    def test_thin_line_reference(self):
        # Steer, Microwave and RF Design II, section 5.6, example 1.
        r = impedance.analyze(
            dict(unit="mm", model="microstrip", er=10, height=0.5, width=0.5, gap=0.25, thickness=0)
        )
        self.assertAlmostEqual(r["zodd_ohm"], 37, delta=0.6)
        self.assertAlmostEqual(r["zdiff_ohm"], 2 * r["zodd_ohm"], delta=0.0001)

    def test_stripline_scaling(self):
        d = dict(
            unit="mil",
            model="stripline",
            er=4.5,
            height=5.382,
            top_height=5.382,
            thickness=1.378,
            width=3.6,
            gap=6,
        )
        r = impedance.analyze(d)
        self.assertAlmostEqual(r["zdiff_ohm"], 85, delta=1)
        vacuum = impedance.analyze(dict(d, er=1))
        self.assertAlmostEqual(vacuum["zdiff_ohm"] / r["zdiff_ohm"], math.sqrt(4.5), places=5)

    def test_impedance_units_and_mask(self):
        d = load("impedance")
        a = impedance.analyze(d)
        mil = dict(d, unit="mil")
        for key in ("width", "gap", "thickness", "height", "mask"):
            mil[key] /= 0.0254
        self.assertAlmostEqual(a["zdiff_ohm"], impedance.analyze(mil)["zdiff_ohm"], places=4)
        del d["mask_er"]
        self.assertEqual(impedance.analyze(d)["status"], "unknown")
        del d["mask"]
        self.assertGreater(impedance.analyze(d)["zdiff_ohm"], a["zdiff_ohm"])

    def test_invalid_dimensions(self):
        with self.assertRaises(ValueError):
            impedance.analyze(dict(load("impedance"), gap=0))


class Copper(unittest.TestCase):
    def test_spike_and_step(self):
        r = corners.analyze(load("corners"))
        self.assertEqual(r["counts"], dict(acute=1, near_right=1, short_step=1, spike=1))
        hit = next(e for e in r["findings"] if e["kind"] == "spike")
        self.assertAlmostEqual(hit["height_mm"], 0.1)

    def test_junction_and_benign_shift(self):
        d = dict(
            unit="mm",
            lines=[
                dict(net="N", layer=1, points=[[0, 0], [1, 0], [1.1, 0.1], [2, 0.1]]),
                dict(net="N", layer=1, points=[[0.4, 0], [0.4, 1]]),
            ],
        )
        r = corners.analyze(d)
        self.assertFalse(r["findings"])
        self.assertEqual(r["junctions"][0]["arms"], 3)

    def test_unsorted_and_on_via(self):
        d = dict(
            unit="mm",
            lines=[
                dict(net="N", layer=1, a=[0, 0], b=[1, 0]),
                dict(net="N", layer=1, a=[1, 1], b=[1, 0]),
            ],
        )
        self.assertEqual(corners.analyze(d)["counts"], dict(near_right=1))
        d["vias"] = [dict(x=1, y=0, diameter=0.4, net="N")]
        self.assertEqual(len(corners.analyze(d)["possible_terminal"]), 1)
        d["vias"][0]["layers"] = [1, 2]
        self.assertEqual(len(corners.analyze(d)["on_terminal"]), 1)
        d["lines"][1]["layer"] = 2
        self.assertFalse(corners.analyze(d)["on_terminal"])

    def test_hole_and_alternate(self):
        d = load("return")
        r = reference.analyze(d)
        s = r["segments"][0]
        self.assertAlmostEqual(s["uncovered_mm"], 2)
        self.assertAlmostEqual(s["longest_gap_mm"], 2)
        self.assertAlmostEqual(s["gaps"][0]["alternate_mm"], 2)
        self.assertAlmostEqual(r["transitions"][0]["nearest_mm"], 0.7)
        d["vias"][1]["layers"] = [1, 15]
        self.assertEqual(reference.analyze(d)["transitions"][0]["status"], "unverified")

    def test_width_not_just_center(self):
        d = load("return")
        hole = d["planes"]["15"]["polygons"][0]["holes"][0]
        hole[0][1] = hole[1][1] = 0.02
        r = reference.analyze(d)
        seg = r["segments"][0]
        self.assertEqual(seg["uncovered_mm"], 0)
        self.assertGreater(seg["uncovered_band_mm2"], 0)
        del d["planes"]["15"]
        self.assertTrue(reference.analyze(d)["missing"])

    def test_no_shortcut_between_ground_and_power(self):
        d = load("return")
        d["planes"]["16"]["net"] = "VDD"
        self.assertEqual(reference.analyze(d)["transitions"][0]["status"], "different_reference_nets")

    def test_collinear_overlap(self):
        d = dict(unit="mm", lines=[dict(net="S", layer=1, points=[[0, 0], [1, 0], [0.6, 0]])])
        self.assertAlmostEqual(corners.analyze(d)["overlap"][0]["repeated_length_mm"], 0.4)

    def test_incomplete_geometry(self):
        self.assertEqual(corners.analyze(dict(unit="mm", lines=[]))["status"], "unknown")
        r = reference.analyze(dict(unit="mm", lines=[dict(net="S", layer=1, a=[0, 0], b=[1, 0])]))
        self.assertEqual(r["status"], "unknown")


class Comparisons(unittest.TestCase):
    def test_failed_shortest(self):
        r = routes.analyze(load("routes"))
        self.assertEqual(r["eligible"], ["A", "B"])
        self.assertEqual(r["pareto"], ["A"])

    def test_joint_objectives_and_explicit_limit(self):
        d = load("routes")
        d["candidates"][0]["lines"][0]["points"] = [[0, 0], [0, 0.1], [10, 0.1], [10, 0]]
        self.assertEqual(routes.analyze(d)["pareto"], ["A", "B"])
        d["limits"]["near_right"] = 0
        self.assertEqual(routes.analyze(d)["eligible"], ["B"])

    def test_missing_drc_stale_and_disconnect(self):
        for change in (
            {"drc": "incomplete"},
            {"revision": "old"},
            {"failed_items": 1},
            {"connected": False},
        ):
            d = load("routes")
            d["candidates"][0]["checks"].update(change)
            r = routes.analyze(d)
            self.assertEqual(r["eligible"], ["B"])
            self.assertEqual(r["pareto"], [])

    def test_empty_terminal_data_and_angle_policy(self):
        d = load("routes")
        baseline = dict(d["candidates"][0], unit="mm")
        self.assertFalse(corners.analyze(baseline)["terminals_provided"])
        d["preferred_deg"] = 180
        d["objectives"].append("below_preference")
        r = routes.analyze(d)
        self.assertEqual(r["candidates"][0]["metrics"]["below_preference"], 2)

    def test_reference_vs_distance(self):
        d = load("routes")
        d.update(references={"1": "15"}, objectives=["length_mm", "longest_gap_mm"])
        for opt in d["candidates"]:
            plane = load("return")["planes"]["15"]
            plane["polygons"][0]["holes"] = [[[4, -0.3], [6, -0.3], [6, 0.3], [4, 0.3]]]
            opt["planes"] = {"15": plane}
        d["candidates"][0]["lines"][0]["points"] = [[0, 0], [10, 0]]
        r = routes.analyze(d)
        self.assertAlmostEqual(r["candidates"][0]["metrics"]["longest_gap_mm"], 2)
        self.assertEqual(r["pareto"], ["A", "B"])
        d["limits"]["longest_gap_mm"] = 0
        self.assertEqual(routes.analyze(d)["eligible"], ["B"])

    def test_different_endpoints(self):
        d = load("routes")
        d["candidates"][1]["lines"][0]["points"][-1][0] = 12
        self.assertFalse(routes.analyze(d)["eligible"])

    def test_gap_despite_claim(self):
        d = load("routes")
        a = d["candidates"][0]
        a["lines"].append(dict(net="CLK", layer=1, a=[20, 0], b=[21, 0], width=0.14))
        self.assertNotIn("A", routes.analyze(d)["eligible"])


class CLI(unittest.TestCase):
    def test_cli(self):
        for cmd, fixture in (
            ("layout_score", "placement"),
            ("component_collision", "placement"),
            ("trace_corners", "corners"),
            ("return_path", "return"),
            ("diff_impedance", "impedance"),
            ("compare_routes", "routes"),
            ("via_distribution", "vias"),
        ):
            with self.subTest(cmd=cmd):
                args = [sys.executable, "-B", str(SCRIPTS / (cmd + ".py"))]
                p = subprocess.run(
                    args + [str(ROOT / "assets" / (fixture + ".json"))], capture_output=True
                )
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertTrue(json.loads(p.stdout))
                bad = subprocess.run(args, input=b'{"unit":"bogus"}', capture_output=True)
                self.assertEqual(bad.returncode, 2, bad.stdout + bad.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
