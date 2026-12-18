"""Offline SP MCP contract tests. Invented payloads contain no regulatory text."""
from copy import deepcopy
from pathlib import Path
import json
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "russian-architecture"
if not SKILL.is_dir():
    SKILL = ROOT / "skills" / "rusp-base"
sys.path.insert(0, str(SKILL / "scripts"))
from sp_evidence import review

CODE = "СП 59.13330.2020"
ON = "2025-03-10"
NUMBER = "5.1.14"
CAPTION = "Таблица 5.1"


def sample():
    stamp = "2025-03-10T18:55:36+03:00"
    p = dict(checked_at=stamp, source_url="https://meganorm.ru/example", sha256="a"*64, extraction_sha256="b"*64)
    snap = "c"*32
    return dict(
        document=dict(code=CODE, snapshot_id=snap, provenance=p.copy(), text_status="extracted_html"),
        status=dict(checked_at=stamp, code=CODE, snapshot_id=snap, as_of=ON, territory="RU",
                    verification="confirmed", document_status="active",
                    text_revision_status="amendments_accounted_for",
                    required_changes=[1], missing_changes=[], unknown_changes=[], undated_changes=[],
                    other_changes=[], conflicts=[], unresolved=[], source_errors=[],
                    source_coverage={k: dict(complete=True) for k in ("rosstandard", "gostinfo")},
                    publisher=dict(complete=True, errors=[], unmatched_files=[], amendments=[])),
        clause=dict(provenance=p.copy(), number=NUMBER, status="found", occurrences=[dict(text="Example")]),
        table=dict(provenance=p.copy(), row_offset=0, next_row_offset=None,
                   caption=CAPTION, total_rows=2, rows=[[dict(text="A")], [dict(text="B")]]))


class TestSpEvidence(unittest.TestCase):
    def examine(self, bundle, on=ON, table=CAPTION):
        result = review(CODE, on, NUMBER, bundle, table)
        self.assertEqual(result["applicability"], "unverified")
        self.assertEqual(result["compliance"], "not_established")
        self.assertEqual(result["result"], "review" if result["issues"] else "candidate")
        return result["issues"]

    def test_candidate_does_not_certify_the_project(self):
        raw = sample()
        original = deepcopy(raw)
        self.assertEqual(self.examine(raw), [])
        self.assertEqual(raw, original)
        del raw["table"]
        self.assertEqual(self.examine(raw, table=None), [])
        self.assertIn("table", self.examine(raw))

    def test_wrong_date_or_snapshot(self):
        raw = sample()
        for d in ("2025-03-09", "2025-03-11", None, "2025-02-30", "2099-12-31"):
            self.assertIn("date", self.examine(raw, d))
        raw["status"].update(snapshot_id="other", code="СП 30.13330.2020")
        self.assertTrue({"designation", "snapshot"}.issubset(self.examine(raw)))

    def test_mixed_versions_and_truncated_table(self):
        for part in ("clause", "table"):
            for key in ("source_url", "sha256", "extraction_sha256"):
                raw = sample()
                raw[part]["provenance"][key] = "d"*64
                self.assertIn(part, self.examine(raw))
        for change in (dict(caption="Таблица 5.10"), dict(next_row_offset=2),
                       dict(row_offset=1), dict(total_rows=3), dict(rows=[])):
            raw = sample()
            raw["table"].update(change)
            self.assertIn("table", self.examine(raw))

    def test_visual_content_is_not_a_complete_numeric_table(self):
        raw = sample()
        raw["table"]["rows"][1][0]["text"] = "40 … [ИЗОБРАЖЕНИЕ: A]"
        self.assertIn("visual_check", self.examine(raw))
        raw["clause"]["occurrences"][0]["text"] = "[изображение: B]"
        self.assertIn("visual_check", self.examine(raw, table=None))
        raw["table"]["rows"][0] = []
        self.assertIn("cells", self.examine(raw))

    def test_missing_or_unusable_check_timestamp(self):
        for value in (None, "2024-12-27", "unknown", "2099-12-12T08:18:30+00:00"):
            raw = sample()
            raw["status"]["checked_at"] = value
            self.assertIn("checked_at", self.examine(raw))

    def test_partial_sources_and_corrections(self):
        for key in ("source_errors", "missing_changes", "unknown_changes", "undated_changes",
                    "other_changes", "conflicts", "unresolved"):
            raw = sample()
            raw["status"][key] = [1]
            self.assertIn(key, self.examine(raw))
        raw = sample()
        raw["status"]["source_coverage"]["rosstandard"]["complete"] = False
        raw["status"]["publisher"]["amendments"] = [dict(files=[
            dict(effective_date_disagreement=True, approval_date_disagreement=False)])]
        self.assertTrue({"coverage", "publisher_dates"}.issubset(self.examine(raw)))

    def test_catalogue_and_text_are_independent(self):
        raw = sample()
        raw["status"].update(text_revision_status="outdated", missing_changes=[3, 4])
        self.assertTrue({"edition", "missing_changes"}.issubset(self.examine(raw)))
        raw = sample()
        raw["document"].update(text_status="metadata_only")
        self.assertTrue({"text", "table"}.issubset(self.examine(raw)))
        raw = sample()
        raw["clause"]["occurrences"] *= 2
        self.assertIn("clause", self.examine(raw))

    def test_unavailable_or_malformed(self):
        for missing in (None, {}, [], "503", dict(status={"error_code": "TIMEOUT"})):
            self.assertIn("catalogue", self.examine(missing))
        raw = sample()
        raw["document"].update(text_status="extracted_pdf", identity_verified_from_cover=False)
        self.assertIn("text", self.examine(raw))
        raw["clause"]["status"] = "clause_not_found_in_extracted_blocks"
        self.assertIn("clause", self.examine(raw))

    def test_cli_reads_stdin_without_echoing_content(self):
        args = [sys.executable, "-B", "-X", "utf8", str(SKILL/"scripts/sp_evidence.py"),
                CODE, "--on", ON, "--clause", NUMBER, "--table", CAPTION]
        result = subprocess.run(args, input=json.dumps(sample()), text=True, encoding="utf-8",
                                capture_output=True, check=True, timeout=15)
        self.assertEqual(json.loads(result.stdout)["result"], "candidate")
        self.assertNotIn("Example", result.stdout)


if __name__ == "__main__":
    unittest.main()
