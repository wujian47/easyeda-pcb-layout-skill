"""Synthetic regressions for board preflight. No network or editor access."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import board_preflight as check  # noqa: E402


def sample():
    return json.loads((ROOT / "assets" / "board-preflight.json").read_text(encoding="utf-8"))


def cli(payload):
    p = subprocess.run(
        [sys.executable, "-B", str(ROOT / "scripts" / "board_preflight.py"), "-"],
        input=payload.encode(),
        capture_output=True,
    )
    return p.returncode, json.loads(p.stdout)


class Transfer(unittest.TestCase):
    def setUp(self):
        self.d = sample()
        self.parts = self.d["pcb"]["components"]

    def test_shared_pad_and_unassigned_pin(self):
        out = check.analyze(self.d)
        self.assertEqual(out["status"], "ok")
        logical = out["checks"]["transfer"]
        self.assertEqual(
            (logical["logical_pins"], logical["named_nets"], logical["unassigned"]), (5, 2, 1)
        )
        self.assertEqual(out["checks"]["pads"]["physical_pads"], 6)
        self.assertEqual(out["checks"]["pads"]["shared_numbers"], 1)

    def test_extra_unit_detected_before_board_exists(self):
        a = self.d["schematic"]
        chip = a["components"]["chip"]
        unit = copy.deepcopy(chip)
        chip["props"]["Designator"] = "U1.1"
        unit["props"].update({"Unique ID": "chip2", "Designator": "U1.2"})
        unit["pinInfoMap"] = {"B1": chip["pinInfoMap"].pop("B1")}
        a["components"]["chip2"] = unit
        res = check.analyze(dict(schematic=a, intent=self.d["intent"]))
        self.assertEqual(res["status"], "fail")
        self.assertEqual(res["checks"]["transfer"]["finding_counts"]["missing_pin"], 3)
        self.assertEqual(res["not_checked"], ["pads", "stackup"])

    def test_same_split_in_two_exports_needs_review_not_an_automatic_merge(self):
        a = self.d["schematic"]
        chip = a["components"]["chip"]
        chip["props"].update(Designator="U1.1", Device="symbol")
        unit = copy.deepcopy(chip)
        unit["props"].update({"Unique ID": "second", "Designator": "U1.2"})
        unit["pinInfoMap"] = {"A2": chip["pinInfoMap"].pop("A2")}
        a["components"]["second"] = unit
        r = check.analyze(dict(schematic=a, pcb=copy.deepcopy(a)))
        self.assertEqual(r["status"], "review")
        self.assertEqual(r["checks"]["transfer"]["alerts"][0]["refs"], ["U1.1", "U1.2"])
        self.assertEqual(chip["props"]["Designator"], "U1.1")
        # Two intentionally numbered instances of the same part share their pin numbers.
        unit["pinInfoMap"] = copy.deepcopy(chip["pinInfoMap"])
        self.assertEqual(check.analyze(dict(schematic=a, pcb=a))["status"], "ok")

    def test_swap_with_equal_counts_and_both_netlists_wrong(self):
        for doc in ("schematic", "pcb"):
            u = self.d[doc]["components"]["chip"]["pinInfoMap"]
            u["A1"]["net"], u["A2"]["net"] = u["A2"]["net"], u["A1"]["net"]
        out = check.analyze(self.d)
        self.assertEqual(out["checks"]["transfer"]["finding_counts"]["net_mismatch"], 2)
        self.assertEqual(out["checks"]["pads"]["finding_counts"]["pad_net_mismatch"], 2)

    def test_one_shared_pad_wrong_or_lost(self):
        self.d["pads"][-1]["net"] = "LINK"
        info = check.analyze(self.d)["checks"]["pads"]
        self.assertEqual(info["findings"][0]["id"], "tab-right")
        self.assertEqual(info["status"], "fail")
        self.d["pads"].pop()
        self.assertEqual(
            check.analyze(self.d)["checks"]["pads"]["finding_counts"], {"pad_count": 1}
        )

    def test_duplicate_id_cannot_count_as_two_contacts(self):
        self.d["pads"][-1] = self.d["pads"][-2].copy()
        codes = check.analyze(self.d)["checks"]["pads"]["finding_counts"]
        self.assertEqual(codes, {"repeated_pad_record": 1, "pad_count": 1})

    def test_bom_and_transfer_are_independent(self):
        # Explicit schematic-only item is excluded. J1 must stay on the PCB even if absent from the BOM.
        self.d["schematic"]["components"]["test"] = {"props": {"Convert to PCB": "no"}}
        self.assertEqual(check.analyze(self.d)["status"], "ok")
        self.parts.pop("port")
        self.assertIn("missing_part", check.analyze(self.d)["checks"]["transfer"]["finding_counts"])

    def test_missing_net_is_not_an_explicit_empty_net(self):
        self.parts["chip"]["pinInfoMap"]["B1"].pop("net")
        self.assertEqual(check.analyze(self.d)["status"], "unknown")
        self.parts["chip"]["pinInfoMap"]["B1"]["net"] = "GND"
        self.assertEqual(check.analyze(self.d)["status"], "fail")

    def test_check_identity_and_properties_independently(self):
        for field, value in [
            ("Unique ID", "new"),
            ("Footprint", "unexpected"),
            ("Supplier Part", "X1"),
            ("Add into BOM", "yes"),
            ("Designator", "U1"),
        ]:
            d = sample()
            d["pcb"]["components"]["port"]["props"][field] = value
            r = check.analyze(dict(schematic=d["schematic"], pcb=d["pcb"]))
            self.assertEqual(r["status"], "fail", field)
        self.d["pcb"]["projectId"] = "other"
        self.assertIn(
            "different_project", check.analyze(self.d)["checks"]["transfer"]["finding_counts"]
        )

    def test_revision_mismatch_cannot_certify(self):
        self.d["schematic"]["revision"] = "old"
        self.d["pcb"]["revision"] = "new"
        self.assertEqual(check.analyze(self.d)["status"], "unknown")
        self.d["schematic"]["revision"] = "new"
        self.assertEqual(check.analyze(self.d)["status"], "unknown")

    def test_compact_report_does_not_hide_the_verdict(self):
        self.d["detail_limit"] = 0
        self.parts["chip"]["pinInfoMap"]["A1"]["net"] = "GND"
        z = check.analyze(self.d)["checks"]["transfer"]
        self.assertEqual(z["findings"], [])
        self.assertEqual(z["status"], "fail")
        self.assertEqual(z["finding_counts"], {"net_mismatch": 1})

    def test_native_file_and_digest_invalidation(self):
        with tempfile.TemporaryDirectory() as temp:
            f = Path(temp) / "board.net"
            f.write_text(json.dumps(self.d["pcb"]), encoding="utf-8-sig")
            self.d["pcb"] = f.name
            a = check.analyze(self.d, f.parent)
            self.assertEqual(a["status"], "ok")
            f.write_text(f.read_text("utf-8-sig").replace("LINK", "D0"), encoding="utf8")
            b = check.analyze(self.d, f.parent)
            self.assertNotEqual(a["evidence_sha256"]["pcb"], b["evidence_sha256"]["pcb"])
            self.assertEqual(b["status"], "fail")
            f.write_text('{"components":{"u":{},"u":{}}}', encoding="utf8")
            with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
                check.analyze(self.d, f.parent)

    def test_stale_and_incomplete_snapshots(self):
        for k in ("partial", "staleRisk"):
            d = sample()
            d["pcb"][k] = True
            self.assertEqual(check.analyze(d)["status"], "unknown")
        self.assertEqual(check.analyze({"schematic": self.d["schematic"]})["status"], "unknown")
        self.assertEqual(
            check.analyze({"pcb": {"components": {}}, "schematic": {"components": {}}})["status"],
            "unknown",
        )


class Stackup(unittest.TestCase):
    def setUp(self):
        self.d = {
            k: v
            for k, v in sample().items()
            if k
            in (
                "active_copper",
                "stackup",
                "expected_order",
                "expected_gaps_mm",
                "gap_tolerance_mm",
            )
        }
        self.s = self.d["stackup"]
        self.rows = self.s["layers"]

    def test_measure_centres_and_convert_mil(self):
        self.s["unit"] = "mil"
        for row in self.rows:
            row["thickness"] /= 0.0254
        self.rows.reverse()
        self.rows.append(dict(kind="other", thickness=0.4, zIndex=0))
        q = check.analyze(self.d)
        geom = q["checks"]["stackup"]
        self.assertEqual(q["status"], "ok")
        self.assertEqual(q["not_checked"], ["pads", "transfer"])
        self.assertEqual(geom["centres_mm"], [0, 0.1245, 0.6897, 0.8137, 1.3789, 1.5034])
        self.assertAlmostEqual(geom["copper_and_dielectric_mm"], 1.5384)

    def test_units_and_tolerance_must_not_be_guessed(self):
        self.d["unit"] = "mil"
        with self.assertRaisesRegex(ValueError, "unit conflict"):
            check.analyze(self.d)
        self.d["unit"] = "mm"
        self.s.pop("unit")
        self.assertEqual(check.analyze(self.d)["status"], "ok")
        self.d.pop("gap_tolerance_mm")
        self.assertEqual(cli(json.dumps(self.d))[0], 2)

    def test_stale_two_layer_template(self):
        self.s["layers"] = [self.rows[0], self.rows[1], self.rows[-1]]
        result = check.analyze(self.d)["checks"]["stackup"]
        self.assertEqual(result["status"], "fail")
        self.assertIn("copper_set_mismatch", result["finding_counts"])

    def test_same_count_changed_order_and_spacing(self):
        self.rows[2]["layerId"], self.rows[4]["layerId"] = 16, 15
        self.rows[3]["thickness"] -= 0.01
        self.rows[5]["thickness"] += 0.01
        z = check.analyze(self.d)["checks"]["stackup"]
        self.assertEqual(
            z["finding_counts"], {"unexpected_layer_order": 1, "dielectric_mismatch": 1}
        )

    def test_multiple_plies_one_gap(self):
        self.rows[1]["thickness"] = 0.06
        self.rows.append(dict(kind="dielectric", zIndex=2.5, thickness=0.0394))
        self.assertEqual(check.analyze(self.d)["status"], "ok")

    def test_empty_or_ambiguous_table(self):
        self.assertEqual(check.analyze({"active_copper": [1, 2]})["status"], "unknown")
        self.rows[1]["zIndex"] = 1
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            check.analyze(self.d)

    def test_cli_status_and_duplicate_keys(self):
        code, v = cli(json.dumps(self.d))
        self.assertEqual((code, v["status"]), (0, "ok"))
        code, v = cli('{"pcb":{"components":{}},"pcb":{"components":{}}}')
        self.assertEqual((code, v["status"]), (2, "error"))
        self.assertIn("duplicate JSON key", v["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
