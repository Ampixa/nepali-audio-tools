from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_recorded_prose_card.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_recorded_prose_card", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


class HfRecordedProseCardTests(unittest.TestCase):
    def write_inputs(self, root: Path) -> dict[str, Path]:
        revision = "a" * 40
        discovery = root / "discovery.jsonl"
        discovery.write_text(
            json.dumps(
                {
                    "repo_id": "owner/repo",
                    "revision": revision,
                    "repository_files": 3,
                    "repository_bytes": 1000,
                    "declared_license": None,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        card = root / "README.md"
        card.write_text(
            "Dataset\n\n"
            "- 93 Nepali audio recordings\n"
            "- 16kHz WAV audio format\n\n"
            "Data Collection Process\n\n"
            "AI-assisted generation of medicinal plant descriptions\n"
            "Native Nepali speakers recorded each sentence\n"
            "Manual quality verification of all recordings\n"
            "All recordings are clean, single-speaker clips\n\n"
            "License\n\nCC-BY-4.0\nFree to use with attribution.\n",
            encoding="utf-8",
        )
        summary = root / "summary.json"
        summary.write_text(
            json.dumps(
                {
                    "status": "verified_revision_bound_retrieval",
                    "repo_id": "owner/repo",
                    "revision": revision,
                    "source_path": "README.md",
                    "credential_mode": "public_unauthenticated",
                    "credential_value_recorded": False,
                    "bytes": card.stat().st_size,
                    "sha256": audit_script.sha256_file(card),
                    "response_headers": {"x_repo_commit": revision},
                }
            ),
            encoding="utf-8",
        )
        return {"discovery": discovery, "card": card, "summary": summary}

    def run_audit(self, root: Path, inputs: dict[str, Path]):
        return audit_script.audit(
            inputs["discovery"],
            inputs["summary"],
            inputs["card"],
            "owner/repo",
            "a" * 40,
            93,
            "CC-BY-4.0",
            root / "audit.json",
        )

    def refresh_summary(self, inputs: dict[str, Path]) -> None:
        summary = json.loads(inputs["summary"].read_text(encoding="utf-8"))
        summary["bytes"] = inputs["card"].stat().st_size
        summary["sha256"] = audit_script.sha256_file(inputs["card"])
        inputs["summary"].write_text(json.dumps(summary), encoding="utf-8")

    def test_recording_claim_is_blocked_at_zero_hours(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(result["source_card_declared_recordings"], 93)
        self.assertEqual(
            result["license_evidence_status"], "prose_claim_only_hub_license_tag_absent"
        )
        self.assertEqual(result["final_accepted_hours"], 0.0)
        self.assertFalse(result["payload_audio_retrieved"])

    def test_response_commit_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            summary = json.loads(inputs["summary"].read_text(encoding="utf-8"))
            summary["response_headers"]["x_repo_commit"] = "b" * 40
            inputs["summary"].write_text(json.dumps(summary), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "does not confirm"):
                self.run_audit(root, inputs)

    def test_new_rights_detail_requires_new_review(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            inputs["card"].write_text(
                inputs["card"].read_text(encoding="utf-8")
                + "Each speaker signed a recording release.\n",
                encoding="utf-8",
            )
            self.refresh_summary(inputs)
            with self.assertRaisesRegex(ValueError, "new review required"):
                self.run_audit(root, inputs)

    def test_new_hub_license_tag_requires_policy_review(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            row = json.loads(inputs["discovery"].read_text(encoding="utf-8"))
            row["declared_license"] = "cc-by-4.0"
            inputs["discovery"].write_text(json.dumps(row) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "policy review"):
                self.run_audit(root, inputs)


if __name__ == "__main__":
    unittest.main()
