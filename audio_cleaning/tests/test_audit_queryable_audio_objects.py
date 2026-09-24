from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


SCRIPT = (
    Path(__file__).resolve().parents[1] / "scripts" / "audit_queryable_audio_objects.py"
)
SPEC = importlib.util.spec_from_file_location("audit_queryable_audio_objects", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


def segment_row(**overrides):
    row = {
        "id": "segment-1",
        "final_accepted": True,
        "audio_resolved_ref": "accepted:segment-1",
        "retrieval_id": "retrieval:segment-1",
        "audio_fingerprint": "pcm-sha256:segment-1",
        "sample_rate": 48000,
        "channels": 1,
    }
    row.update(overrides)
    return row


class AudioObjectAuditorTests(unittest.TestCase):
    def write_case(self, root: Path, segment_rows, ledger_rows, files):
        segments = root / "segments.parquet"
        ledger = root / "objects.jsonl"
        audio_root = root / "audio"
        audio_root.mkdir()
        pq.write_table(pa.Table.from_pylist(segment_rows), segments)
        for relative, content in files.items():
            path = audio_root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        ledger.write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in ledger_rows),
            encoding="utf-8",
        )
        return segments, ledger, audio_root

    def ledger_row(self, content=b"audio", **overrides):
        row = {
            "audio_resolved_ref": "accepted:segment-1",
            "retrieval_id": "retrieval:segment-1",
            "audio_fingerprint": "pcm-sha256:segment-1",
            "object_path": "segment-1.wav",
            "object_sha256": hashlib.sha256(content).hexdigest(),
            "size_bytes": len(content),
            "sample_rate": 48000,
            "channels": 1,
        }
        row.update(overrides)
        return row

    def test_valid_object_store_passes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, ledger, audio_root = self.write_case(
                root,
                [segment_row()],
                [self.ledger_row()],
                {"segment-1.wav": b"audio"},
            )
            report = auditor.audit(segments, ledger, audio_root, batch_size=1)
            self.assertTrue(report["ready_for_counting"])
            self.assertEqual(report["content_hash_verified_objects"], 1)
            self.assertEqual(report["issue_count"], 0)

    def test_missing_reference_and_orphan_ledger_reference_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, ledger, audio_root = self.write_case(
                root,
                [segment_row(audio_resolved_ref="accepted:missing")],
                [self.ledger_row()],
                {"segment-1.wav": b"audio"},
            )
            report = auditor.audit(segments, ledger, audio_root)
            self.assertFalse(report["ready_for_counting"])
            self.assertEqual(report["issue_counts"]["unresolved_final_audio_ref"], 1)
            self.assertEqual(report["issue_counts"]["orphan_ledger_reference"], 1)

    def test_unledgered_file_and_bad_hash_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, ledger, audio_root = self.write_case(
                root,
                [segment_row()],
                [self.ledger_row(object_sha256="0" * 64)],
                {"segment-1.wav": b"audio", "orphan.wav": b"orphan"},
            )
            report = auditor.audit(segments, ledger, audio_root)
            self.assertFalse(report["ready_for_counting"])
            self.assertEqual(report["issue_counts"]["object_sha256_mismatch"], 1)
            self.assertEqual(report["issue_counts"]["orphan_disk_object"], 1)

    def test_skipped_content_hashes_never_pass_counting_gate(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, ledger, audio_root = self.write_case(
                root,
                [segment_row()],
                [self.ledger_row()],
                {"segment-1.wav": b"audio"},
            )
            report = auditor.audit(
                segments, ledger, audio_root, verify_content_hashes=False
            )
            self.assertFalse(report["ready_for_counting"])
            self.assertEqual(report["issue_count"], 0)

    def test_uppercase_object_hash_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, ledger, audio_root = self.write_case(
                root,
                [segment_row()],
                [
                    self.ledger_row(
                        object_sha256=hashlib.sha256(b"audio").hexdigest().upper()
                    )
                ],
                {"segment-1.wav": b"audio"},
            )
            report = auditor.audit(segments, ledger, audio_root)
            self.assertFalse(report["ready_for_counting"])
            self.assertEqual(report["issue_counts"]["invalid_object_sha256"], 1)
            self.assertEqual(report["content_hash_verified_objects"], 0)

    def test_non_integer_object_sizes_are_rejected(self):
        for invalid_size in (5.0, True):
            with self.subTest(invalid_size=invalid_size):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    segments, ledger, audio_root = self.write_case(
                        root,
                        [segment_row()],
                        [self.ledger_row(size_bytes=invalid_size)],
                        {"segment-1.wav": b"audio"},
                    )
                    report = auditor.audit(segments, ledger, audio_root)
                    self.assertFalse(report["ready_for_counting"])
                    self.assertEqual(report["issue_counts"]["invalid_object_size"], 1)
                    self.assertEqual(report["content_hash_verified_objects"], 0)

    def test_non_integer_ledger_sample_rate_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, ledger, audio_root = self.write_case(
                root,
                [segment_row()],
                [self.ledger_row(sample_rate=48000.0)],
                {"segment-1.wav": b"audio"},
            )
            report = auditor.audit(segments, ledger, audio_root)
            self.assertFalse(report["ready_for_counting"])
            self.assertEqual(report["issue_counts"]["invalid_ledger_sample_rate"], 1)

    def test_boolean_ledger_channel_count_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            segments, ledger, audio_root = self.write_case(
                root,
                [segment_row()],
                [self.ledger_row(channels=True)],
                {"segment-1.wav": b"audio"},
            )
            report = auditor.audit(segments, ledger, audio_root)
            self.assertFalse(report["ready_for_counting"])
            self.assertEqual(report["issue_counts"]["invalid_ledger_channels"], 1)


if __name__ == "__main__":
    unittest.main()
