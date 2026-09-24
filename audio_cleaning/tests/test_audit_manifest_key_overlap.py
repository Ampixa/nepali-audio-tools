from __future__ import annotations

import argparse
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_manifest_key_overlap.py"
SPEC = importlib.util.spec_from_file_location("audit_manifest_key_overlap", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


def write_jsonl(path: Path, rows: list[dict]):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


class ManifestKeyOverlapTests(unittest.TestCase):
    def test_exact_key_and_comparison_match(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.jsonl"
            reference = root / "reference.jsonl"
            write_jsonl(
                source,
                [
                    {
                        "id": "s1",
                        "filename": "one.wav",
                        "num_samples": 16000,
                        "sample_rate": 16000,
                        "duration_sec": 1.0,
                    },
                    {
                        "id": "s2",
                        "filename": "two.wav",
                        "num_samples": 8000,
                        "sample_rate": 16000,
                        "duration_sec": 0.5,
                    },
                ],
            )
            write_jsonl(
                reference,
                [
                    {
                        "id": "r1",
                        "path": "one.wav",
                        "frames": 16000,
                        "samplerate": 16000,
                        "duration_sec": 1.0,
                    }
                ],
            )
            summary = auditor.audit(
                source,
                "filename",
                [reference],
                "path",
                "exact",
                [("num_samples", "frames"), ("sample_rate", "samplerate")],
                root / "hits.jsonl",
                root / "summary.json",
                root / "job.json",
            )

        self.assertEqual(summary["source_overlap_rows"], 1)
        self.assertEqual(summary["source_nonoverlap_rows"], 1)
        self.assertEqual(summary["source_rows_with_full_comparison_match"], 1)
        self.assertEqual(summary["comparison_result_counts"]["num_samples=frames:equal"], 1)

    def test_key_match_with_comparison_mismatch_is_not_full_match(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.jsonl"
            reference = root / "reference.jsonl"
            write_jsonl(source, [{"id": "s", "filename": "a.wav", "frames": 1}])
            write_jsonl(reference, [{"id": "r", "path": "a.wav", "frames": 2}])
            summary = auditor.audit(
                source,
                "filename",
                [reference],
                "path",
                "exact",
                [("frames", "frames")],
                root / "hits.jsonl",
                root / "summary.json",
                root / "job.json",
            )

        self.assertEqual(summary["source_overlap_rows"], 1)
        self.assertEqual(summary["source_rows_with_full_comparison_match"], 0)

    def test_basename_normalization(self):
        self.assertEqual(auditor.normalize_key("folder/a.wav", "basename"), "a.wav")

    def test_invalid_comparison_is_rejected(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            auditor.parse_comparison("frames")


if __name__ == "__main__":
    unittest.main()
