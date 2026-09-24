from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "convert_review_export_to_listening_ledger.py"
)
SPEC = importlib.util.spec_from_file_location(
    "convert_review_export_to_listening_ledger", SCRIPT
)
converter = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(converter)
PROTOCOL = (
    Path(__file__).resolve().parents[1]
    / "sources"
    / "queryable_listening_review_protocol_v1.json"
)


class ReviewExportConverterTests(unittest.TestCase):
    def write_inputs(self, root: Path, rows):
        sheet = root / "review.tsv"
        export = root / "review.jsonl"
        sheet.write_text(
            "review_index\tid\n"
            + "".join(f"{index}\t{row['id']}\n" for index, row in enumerate(rows, 1)),
            encoding="utf-8",
        )
        export.write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
            encoding="utf-8",
        )
        return sheet, export

    def args(self, root: Path, sheet: Path, export: Path) -> Namespace:
        return Namespace(
            review_export=export,
            review_export_sha256=converter.sha256_file(export),
            source_review_sheet=sheet,
            source_review_sheet_sha256=converter.sha256_file(sheet),
            reviewer_id="reviewer-pseudonym-1",
            reviewed_at="2026-07-15T12:30:00+05:45",
            review_protocol_version="nepali_clean_tts_listening_v1",
            review_protocol=PROTOCOL,
            review_protocol_sha256=converter.sha256_file(PROTOCOL),
            segment_prefix="iv_",
            output=root / "ledger.jsonl",
            summary=root / "summary.json",
        )

    def labels(self, item_id: str, **overrides):
        row = {
            "id": item_id,
            "full_playback_confirmed": True,
            "label_audio_clean": "pass",
            "label_text_match": "pass",
            "label_single_speaker": "pass",
            "label_speaker_suitable_tts": "pass",
        }
        row.update(overrides)
        return row

    def test_pass_labels_create_deterministic_provenance_ledger(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            sheet, export = self.write_inputs(root, [self.labels("segment-1")])
            args = self.args(root, sheet, export)
            report = converter.convert(args)
            ledger_bytes = args.output.read_bytes()
            row = json.loads(ledger_bytes)
        self.assertEqual(row["segment_id"], "iv_segment-1")
        self.assertEqual(row["review_status"], "human_pass")
        self.assertTrue(row["label_speaker_suitable_tts"])
        self.assertTrue(row["full_playback_confirmed"])
        self.assertEqual(row["reviewer_id"], "reviewer-pseudonym-1")
        self.assertEqual(row["review_protocol_sha256"], report["review_protocol_sha256"])
        self.assertEqual(
            report["output_ledger_sha256"], hashlib.sha256(ledger_bytes).hexdigest()
        )
        self.assertEqual(report["final_accepted_hours"], 0.0)

    def test_any_failed_label_creates_human_reject(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            sheet, export = self.write_inputs(
                root,
                [self.labels("segment-1", label_speaker_suitable_tts="fail")],
            )
            args = self.args(root, sheet, export)
            report = converter.convert(args)
            row = json.loads(args.output.read_text(encoding="utf-8"))
        self.assertEqual(row["review_status"], "human_reject")
        self.assertEqual(report["status_counts"], {"human_reject": 1})

    def test_blank_review_or_unknown_label_fails_closed(self):
        bad_values = ("", "review", "unknown")
        for value in bad_values:
            with self.subTest(value=value), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                sheet, export = self.write_inputs(
                    root, [self.labels("segment-1", label_text_match=value)]
                )
                with self.assertRaisesRegex(ValueError, "must be pass or fail"):
                    converter.convert(self.args(root, sheet, export))

    def test_full_playback_requires_explicit_json_true(self):
        for value in (False, 1, "true", None):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                row = self.labels("segment-1", full_playback_confirmed=value)
                sheet, export = self.write_inputs(root, [row])
                with self.assertRaisesRegex(ValueError, "JSON boolean true"):
                    converter.convert(self.args(root, sheet, export))
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            row = self.labels("segment-1")
            row.pop("full_playback_confirmed")
            sheet, export = self.write_inputs(root, [row])
            with self.assertRaisesRegex(ValueError, "JSON boolean true"):
                converter.convert(self.args(root, sheet, export))

    def test_duplicate_export_ids_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            sheet = root / "review.tsv"
            export = root / "review.jsonl"
            sheet.write_text("review_index\tid\n1\tsegment-1\n", encoding="utf-8")
            rows = [self.labels("segment-1"), self.labels("segment-1")]
            export.write_text(
                "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "duplicate IDs"):
                converter.convert(self.args(root, sheet, export))


if __name__ == "__main__":
    unittest.main()
