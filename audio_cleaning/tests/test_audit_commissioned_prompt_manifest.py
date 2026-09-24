from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "audit_commissioned_prompt_manifest.py"
)
SPEC = importlib.util.spec_from_file_location("audit_commissioned_prompt_manifest", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)
PROTOCOL = (
    Path(__file__).resolve().parents[1]
    / "sources"
    / "commissioned_prompt_review_protocol_v1.json"
)
PROTOCOL_SHA256 = auditor.sha256_file(PROTOCOL)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def row(text: str = "नमस्ते संसार।", **overrides):
    value = {
        "prompt_id": "prompt-1",
        "prompt_revision": "prompt-1-r1",
        "prompt_set_revision": "prompt-set-v1",
        "language": "ne-NP",
        "text": text,
        "text_sha256": digest(text),
        "normalized_text_sha256": digest(auditor.normalize_text(text)),
        "prompt_family_id": "family-1",
        "split_group_id": "split-group-1",
        "intended_split": "train",
        "source_type": "commissioned_original",
        "source_locator": "rights-package/prompt-author-1",
        "source_revision": "source-r1",
        "license": "owned-for-project",
        "rights_status": "redistributable",
        "rights_evidence_id": "prompt-rights-1",
        "rights_policy_version": "queryable_source_policy_v7",
        "attribution": "not_required_owned_text",
        "text_language_review_status": "human_pass",
        "pii_review_status": "human_pass",
        "content_safety_review_status": "human_pass",
        "prompt_review_id": "prompt-review-1",
        "prompt_reviewer_id": "prompt-reviewer-1",
        "prompt_reviewed_at": "2026-07-15T12:00:00+05:45",
        "prompt_review_protocol_version": "commissioned_prompt_review_v1",
        "prompt_review_protocol_sha256": PROTOCOL_SHA256,
        "estimated_duration_sec": 3.0,
    }
    value.update(overrides)
    return value


class CommissionedPromptManifestAuditorTests(unittest.TestCase):
    def write_manifest(self, root: Path, rows) -> Path:
        path = root / "prompts.jsonl"
        path.write_text(
            "".join(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n" for value in rows),
            encoding="utf-8",
        )
        return path

    def test_valid_manifest_passes_without_counting_hours(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = auditor.audit(
                self.write_manifest(Path(temp_dir), [row()]),
                review_protocol_paths=[PROTOCOL],
            )
        self.assertTrue(report["ready_for_recording_assignment"])
        self.assertEqual(report["estimated_prompt_hours"], round(3 / 3600, 6))
        self.assertEqual(report["candidate_hours"], 0.0)
        self.assertEqual(report["final_accepted_hours"], 0.0)

    def test_text_hash_mismatch_and_normalized_duplicate_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            second = "नमस्ते   संसार।"
            report = auditor.audit(
                self.write_manifest(
                    root,
                    [
                        row(),
                        row(
                            second,
                            prompt_id="prompt-2",
                            prompt_revision="prompt-2-r1",
                            prompt_review_id="prompt-review-2",
                            prompt_family_id="family-2",
                            split_group_id="split-group-2",
                            text_sha256="0" * 64,
                            normalized_text_sha256=digest(auditor.normalize_text(second)),
                        ),
                    ],
                ),
                review_protocol_paths=[PROTOCOL],
            )
        self.assertFalse(report["ready_for_recording_assignment"])
        self.assertEqual(report["issue_counts"]["text_sha256_mismatch"], 1)
        self.assertEqual(report["issue_counts"]["duplicate_normalized_prompt_text"], 1)

    def test_rights_and_human_review_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = auditor.audit(
                self.write_manifest(
                    Path(temp_dir),
                    [
                        row(
                            rights_status="permission_required",
                            pii_review_status="not_reviewed",
                        )
                    ],
                ),
                review_protocol_paths=[PROTOCOL],
            )
        self.assertFalse(report["ready_for_recording_assignment"])
        self.assertEqual(report["issue_counts"]["prompt_rights_not_countable"], 1)
        self.assertEqual(report["issue_counts"]["human_prompt_review_not_passed"], 1)

    def test_split_group_cannot_cross_train_and_test(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            second = "आज मौसम सफा छ।"
            report = auditor.audit(
                self.write_manifest(
                    Path(temp_dir),
                    [
                        row(),
                        row(
                            second,
                            prompt_id="prompt-2",
                            prompt_revision="prompt-2-r1",
                            prompt_review_id="prompt-review-2",
                            prompt_family_id="family-2",
                            intended_split="test",
                            text_sha256=digest(second),
                            normalized_text_sha256=digest(auditor.normalize_text(second)),
                        ),
                    ],
                ),
                review_protocol_paths=[PROTOCOL],
            )
        self.assertFalse(report["ready_for_recording_assignment"])
        self.assertEqual(report["issue_counts"]["split_group_leakage"], 1)

    def test_unknown_prompt_review_protocol_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = auditor.audit(
                self.write_manifest(
                    Path(temp_dir),
                    [row(prompt_review_protocol_sha256="f" * 64)],
                ),
                review_protocol_paths=[PROTOCOL],
            )
        self.assertFalse(report["ready_for_recording_assignment"])
        self.assertEqual(
            report["issue_counts"]["unknown_prompt_review_protocol_sha256"], 1
        )


if __name__ == "__main__":
    unittest.main()
