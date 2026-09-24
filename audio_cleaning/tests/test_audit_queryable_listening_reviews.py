from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "audit_queryable_listening_reviews.py"
)
SPEC = importlib.util.spec_from_file_location("audit_queryable_listening_reviews", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)
PROTOCOL = (
    Path(__file__).resolve().parents[1]
    / "sources"
    / "queryable_listening_review_protocol_v1.json"
)
PROTOCOL_SHA256 = auditor.sha256_file(PROTOCOL)


def segment(**overrides):
    row = {
        "id": "segment-1",
        "acceptance_status": "final_accepted",
        "review_status": "human_pass",
        "final_accepted": True,
    }
    row.update(overrides)
    return row


def review(**overrides):
    row = {
        "review_id": "review-1",
        "segment_id": "segment-1",
        "reviewer_id": "reviewer-a",
        "reviewed_at": "2026-07-15T00:00:00Z",
        "review_protocol_version": "nepali_clean_tts_listening_v1",
        "review_protocol_sha256": PROTOCOL_SHA256,
        "full_playback_confirmed": True,
        "review_status": "human_pass",
        "label_audio_clean": True,
        "label_text_match": True,
        "label_single_speaker": True,
    }
    row.update(overrides)
    return row


class ListeningReviewAuditorTests(unittest.TestCase):
    def write_case(self, root: Path, segments, reviews):
        segments_path = root / "segments.parquet"
        reviews_path = root / "reviews.jsonl"
        pq.write_table(pa.Table.from_pylist(segments), segments_path)
        reviews_path.write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in reviews),
            encoding="utf-8",
        )
        return segments_path, reviews_path

    def test_valid_final_review_passes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            segments, reviews = self.write_case(
                Path(temp_dir), [segment()], [review()]
            )
            report = auditor.audit(
                segments, reviews, batch_size=1, review_protocol_paths=[PROTOCOL]
            )
            self.assertTrue(report["ready_for_counting"])
            self.assertEqual(report["final_rows_with_required_passes"], 1)
            self.assertEqual(report["issue_count"], 0)

    def test_minimum_independent_passes_is_enforced(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            segments, reviews = self.write_case(
                Path(temp_dir),
                [segment()],
                [
                    review(),
                    review(review_id="review-2", reviewer_id="reviewer-b"),
                ],
            )
            report = auditor.audit(
                segments,
                reviews,
                minimum_passes=2,
                review_protocol_paths=[PROTOCOL],
            )
            self.assertTrue(report["ready_for_counting"])
            self.assertEqual(report["reviewer_count"], 2)

    def test_missing_pass_and_stale_human_pass_status_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            segments, reviews = self.write_case(Path(temp_dir), [segment()], [])
            report = auditor.audit(segments, reviews, review_protocol_paths=[PROTOCOL])
            self.assertFalse(report["ready_for_counting"])
            self.assertEqual(report["issue_counts"]["insufficient_final_passes"], 1)
            self.assertEqual(
                report["issue_counts"]["human_pass_status_without_ledger_passes"], 1
            )

    def test_reject_and_inconsistent_labels_fail_final_row(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            segments, reviews = self.write_case(
                Path(temp_dir),
                [segment()],
                [
                    review(
                        review_status="human_reject",
                        label_audio_clean=False,
                    )
                ],
            )
            report = auditor.audit(segments, reviews, review_protocol_paths=[PROTOCOL])
            self.assertFalse(report["ready_for_counting"])
            self.assertEqual(report["issue_counts"]["final_segment_has_reject"], 1)

    def test_pass_requires_all_boolean_labels(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            segments, reviews = self.write_case(
                Path(temp_dir),
                [segment()],
                [review(label_text_match=False)],
            )
            report = auditor.audit(segments, reviews, review_protocol_paths=[PROTOCOL])
            self.assertFalse(report["ready_for_counting"])
            self.assertEqual(report["issue_counts"]["inconsistent_pass_labels"], 1)

    def test_optional_tts_suitability_label_participates_in_decision(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            segments, reviews = self.write_case(
                Path(temp_dir),
                [segment(review_status="human_reject", final_accepted=False)],
                [
                    review(
                        review_status="human_reject",
                        label_speaker_suitable_tts=False,
                    )
                ],
            )
            report = auditor.audit(segments, reviews, review_protocol_paths=[PROTOCOL])
            self.assertTrue(report["ready_for_counting"])
            self.assertNotIn("inconsistent_reject_labels", report["issue_counts"])

    def test_unknown_protocol_hash_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            segments, reviews = self.write_case(
                Path(temp_dir), [segment()], [review(review_protocol_sha256="b" * 64)]
            )
            report = auditor.audit(segments, reviews, review_protocol_paths=[PROTOCOL])
            self.assertFalse(report["ready_for_counting"])
            self.assertEqual(report["issue_counts"]["unknown_review_protocol_sha256"], 1)

    def test_full_playback_requires_explicit_json_true(self):
        for value in (False, 1, "true", None):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as temp_dir:
                segments, reviews = self.write_case(
                    Path(temp_dir),
                    [segment()],
                    [review(full_playback_confirmed=value)],
                )
                report = auditor.audit(
                    segments, reviews, review_protocol_paths=[PROTOCOL]
                )
                self.assertFalse(report["ready_for_counting"])
                self.assertEqual(
                    report["issue_counts"]["full_playback_not_confirmed"], 1
                )


if __name__ == "__main__":
    unittest.main()
