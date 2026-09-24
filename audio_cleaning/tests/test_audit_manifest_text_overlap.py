from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_manifest_text_overlap.py"
SPEC = importlib.util.spec_from_file_location("audit_manifest_text_overlap", SCRIPT)
overlap = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(overlap)


class ManifestTextOverlapTests(unittest.TestCase):
    def test_audit_accounts_overlap_and_nonoverlap_hours(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.jsonl"
            reference = root / "reference.jsonl"
            source.write_text(
                "\n".join(
                    [
                        json.dumps({"id": "s1", "text": "same  text", "duration_sec": 3}),
                        json.dumps({"id": "s2", "text": "new", "duration_sec": 5}),
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            reference.write_text(
                json.dumps({"id": "r1", "sentence": "same\ttext", "duration_sec": 4})
                + "\n",
                encoding="utf-8",
            )
            summary = overlap.audit(
                source,
                [reference],
                root / "hits.jsonl",
                root / "summary.json",
                root / "job.json",
            )
        self.assertEqual(summary["source_rows"], 2)
        self.assertEqual(summary["source_overlap_rows"], 1)
        self.assertAlmostEqual(summary["source_overlap_hours"], 3 / 3600, places=6)
        self.assertEqual(summary["source_nonoverlap_rows"], 1)
        self.assertAlmostEqual(summary["source_nonoverlap_hours"], 5 / 3600, places=6)
        self.assertEqual(summary["counted_hours"], 0.0)

    def test_two_column_tsv_source_is_supported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "line_index.tsv"
            reference = root / "reference.jsonl"
            source.write_text("clip_a\t साझा   पाठ \nclip_b\tफरक\n", encoding="utf-8")
            reference.write_text(
                json.dumps({"id": "ref_a", "text": "साझा पाठ"}, ensure_ascii=False)
                + "\n",
                encoding="utf-8",
            )
            summary = overlap.audit(
                source,
                [reference],
                root / "hits.jsonl",
                root / "summary.json",
                root / "job.json",
            )

        self.assertEqual(summary["source_rows"], 2)
        self.assertEqual(summary["source_overlap_rows"], 1)
        self.assertEqual(summary["source_nonoverlap_rows"], 1)


if __name__ == "__main__":
    unittest.main()
