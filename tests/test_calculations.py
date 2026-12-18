from datetime import date
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1] / "skills" / "rusp-base"
sys.path.insert(0, str(SKILL / "scripts"))
import check
from project_date import choose
import quality


def sample(name, **changes):
    return dict(check.read_input(SKILL / "examples" / (name + ".json")), **changes)


def run(name, **changes):
    return check.evaluate(sample(name, **changes), offline=True)


class Calculators(unittest.TestCase):
    def setUp(self):
        fixed = patch.object(check, "date", wraps=date)
        fixed.start().today.return_value = date(2026, 12, 18)
        self.addCleanup(fixed.stop)

    def test_examples_all_arithmetic_only(self):
        self.assertTrue(check.RULES)
        self.assertEqual(set(check.RULES), {p.stem for p in (SKILL / "examples").glob("*.json")})
        for name in check.RULES:
            with self.subTest(name=name):
                result = run(name)
                self.assertTrue(result["training"])
                self.assertEqual(result["applicability"], "unverified")
                self.assertEqual(result["object_compliance"], "not_assessed")
                self.assertFalse(result["sources"])
                self.assertIn(result["arithmetic_preview"]["state"], ("within", "different", "exceeds", "deviation"))

    def test_offline_never_connects(self):
        with patch.object(check, "Client", side_effect=AssertionError):
            self.assertTrue(run("door")["source_gaps"])

    def test_jurisdiction(self):
        for country in ("FR", None):
            with patch.object(check, "evidence", side_effect=AssertionError):
                r = check.evaluate(sample("ramp", country=country))
                self.assertNotEqual(r["technical_scope"], "within")
                self.assertFalse(r["sources"])

    def test_private_house(self):
        self.assertEqual(run("ramp", object="private_single_family")["technical_scope"], "outside")

    def test_ramp_boundary_and_gap(self):
        a = run("ramp", rise_mm=520, slope_permille=40)
        self.assertEqual(a["arithmetic_preview"]["state"], "ambiguous")
        b = run("ramp", rise_mm=786, slope_permille=60.5)
        self.assertEqual(b["arithmetic_preview"]["state"], "manual")

    def test_contradictory_slope(self):
        a = run("ramp", rise_mm=420, total_mm=4022, flight_mm=4022, slope_permille=50)
        self.assertEqual(a["arithmetic_preview"]["state"], "insufficient")
        self.assertGreater(a["geometry"]["slope_permille"], 104)
        self.assertTrue(any("slope_permille" in msg for msg in a["missing"]))

    def test_user_units(self):
        with self.assertRaises(ValueError):
            run("door", clear_m=1.1)
        self.assertEqual(str(quality.standardize({"clear_mm": 850})["clear_m"]), "0.85")
        self.assertEqual(run("door", clear_mm=210850)["technical_scope"], "unknown")

    def test_missing_data(self):
        a = run("exit_width", clear_mm=None, evacuees=None)
        self.assertEqual(a["arithmetic_preview"]["state"], "insufficient")
        self.assertTrue(any("evacuees" in x for x in a["missing"]))
        self.assertEqual(run("snow", mountain_or_unstudied=True)["arithmetic_preview"]["state"], "insufficient")

    def test_snow_distinct_quantities(self):
        a = run("snow")["arithmetic_preview"]
        self.assertEqual((float(a["s0_kpa"]), float(a["factored_single_action_kpa"])), (1.5, 2.1))
        self.assertEqual(a["state"], "different")

    def test_survey(self):
        a = run("survey")["arithmetic_preview"]
        self.assertNotEqual(a["due_on"], a["recommended_on"])
        self.assertNotEqual(run("survey", grounds_4_3={})["arithmetic_preview"]["state"], "within")

    def test_wrong_clause_and_grade(self):
        with self.assertRaises(ValueError):
            run("door", clause="6.1.4")
        self.assertEqual(run("exit_width", fire_class="Ф9")["technical_scope"], "unknown")
        self.assertEqual(run("reliability", limit_state=2)["technical_scope"], "outside")

    def test_date_window(self):
        for day in ("2024-12-01", "2026-12-19", None, "2024-02-31"):
            self.assertEqual(run("door", on=day)["arithmetic_preview"]["state"], "not_assessed")
        self.assertNotEqual(run("door", on="2025-03-10")["arithmetic_preview"]["state"], "not_assessed")

    def test_disputed_and_transition_date(self):
        ctx = dict(mode="nonlinear", gpzu_on="2024-08-31", received_on="2026-02-28")
        self.assertEqual(choose({"country": "RU", "date_context": ctx}, "2026-12-18")["regime"],
                         "legacy_article_6")
        ctx.update(gpzu_on="2024-09-01", received_on="2026-03-01")
        self.assertEqual(choose({"country": "RU", "date_context": ctx}, "2026-12-18")["on"], "2024-09-01")
        ctx["received_on"] = "2026-03-02"
        self.assertEqual(choose({"country": "RU", "date_context": ctx}, "2026-12-18")["on"], "2026-03-02")
        self.assertIsNone(run("door", date_context=ctx)["on"])

    def test_untrusted_project_fields_never_enter_query(self):
        data = sample("ramp", location="PRIVATE", measurement="PRIVATE", registry_extract={"status": "verified"})
        evidence = dict(code="СП 59.13330.2020", gaps=[], fund={"card": {"code": "СП"}, "events": []})
        with patch.object(check, "research", return_value=evidence) as query:
            r = check.evaluate(data, client=object())
            self.assertNotIn("PRIVATE", str(query.call_args))
            self.assertEqual(r["arithmetic_preview"]["state"], "not_assessed")
            self.assertEqual(r["applicability"], "unverified")

    def test_json_duplicate_and_nonfinite(self):
        from io import BytesIO
        for b in (b'{"rule":"a","rule":"b"}', b'{"a":NaN}', b'{"a":1e9999}'):
            with patch.object(sys, "stdin") as fake:
                fake.buffer = BytesIO(b)
                with self.assertRaises(ValueError):
                    check.read_input("-")

    def test_limit_cannot_be_rounded_away(self):
        for rise, length, slope in ((480, 6000, 80), (500, 5000, 100), (501, 10000, 49.99)):
            with self.subTest(slope=slope):
                r = run("ramp", rise_mm=rise, flight_mm=length, total_mm=length, slope_permille=slope,
                        assisted=True, constrained=True)
                self.assertEqual(r["arithmetic_preview"]["state"], "insufficient")
                self.assertGreater(r["geometry"]["slope_permille"], slope)

    def test_plan_and_slope_are_different(self):
        p = run("ramp", rise_mm=420, projection_mm=4022, total_mm=None, flight_mm=None, slope_permille=50)
        s = run("ramp", rise_mm=420, total_mm=4022, flight_mm=4022, slope_permille=50)
        self.assertAlmostEqual(p["geometry"]["slope_permille"], 104.4257, places=3)
        self.assertAlmostEqual(s["geometry"]["slope_permille"], 105, places=2)
        self.assertEqual(p["arithmetic_preview"]["state"], "insufficient")
        brief = check.evaluate(dict(rule="ramp", country="RU"), offline=True)
        self.assertTrue(any("measurement" in gap for gap in brief["missing"]))

    def test_contradictory_evacuation(self):
        a = run("exit_width", evacuees=49, room="single_workplace", clear_mm=600)
        b = run("accessible_exit", m2_m4=0, m4=True)
        self.assertEqual(a["arithmetic_preview"]["state"], "manual")
        self.assertEqual(b["arithmetic_preview"]["state"], "manual")
        self.assertEqual(run("exit_width", evacuees=1, room="single_workplace", clear_mm=600)
                         ["arithmetic_preview"]["state"], "within")

    def test_small_units_cannot_disagree(self):
        for key in ("opening", "joint"):
            with self.assertRaises(ValueError):
                quality.standardize({key + "_mm": 10, key + "_m": 1})
            self.assertEqual(quality.standardize({key + "_m": 0.01})[key + "_mm"], 10)

    def test_special_conditions(self):
        for r in (run("ramp", special_conditions=True), run("snow", special_conditions=True),
                  run("ramp", accessible_route=False)):
            self.assertEqual(r["technical_scope"], "unknown")

    def test_unsupported_date_evidence(self):
        for ctx in (dict(mode="amended_positive", initial_requirements_on="2026-12-01",
                         initial_registry_regime_confirmed=True, positive_opinion="false"),
                    dict(mode="linear_no_plan", received_on="2026-12-01", exemption_basis=" ")):
            r = run("door", date_context=ctx)
            self.assertTrue(r["date_context"]["gaps"])
            self.assertEqual(r["arithmetic_preview"]["state"], "not_assessed")
        self.assertTrue(run("survey", date_context={"mode": "design", "basis": "test"})["date_context"]["gaps"])

    def test_incomplete_change_chain_stops_comparison(self):
        for danger in ("partial", "date_conflict", "correction", "future"):
            changes = [dict(number=str(i + 1), phase="by_date", flags=[]) for i in range(4)]
            changes[-1].update(flags=[danger])
            data = dict(code="СП 59.13330.2020", fund=dict(card={"code": "СП"}, events=changes,
                        gaps=[] if danger == "correction" else ["review"]), gaps=["review"],
                        registry=[{"candidate": 11}])
            with patch.object(check, "research", return_value=data):
                r = check.evaluate(sample("ramp_width", width_mm=1500), client=object())
            self.assertEqual(r["arithmetic_preview"]["state"], "not_assessed")

    def test_invalid_unicode(self):
        from io import BytesIO
        with patch.object(sys, "stdin") as fake:
            fake.buffer = BytesIO(b'{"mode":"\\ud800"}')
            with self.assertRaises(ValueError):
                check.read_input("-")

    def test_complete_metadata_is_not_compliance(self):
        changes = [dict(number=str(i + 1), phase="by_date", flags=[]) for i in range(4)]
        data = dict(code="СП 59.13330.2020", fund=dict(card={"code":"СП"}, events=changes, gaps=[]),
                    registry=[{"candidate": 11}], gaps=[])
        with patch.object(check, "research", return_value=data):
            r = check.evaluate(sample("ramp_width", width_mm=1500), client=object())
        self.assertEqual(r["arithmetic_preview"]["state"], "within")
        self.assertEqual(r["applicability"], "unverified")
        self.assertEqual(r["object_compliance"], "not_assessed")
