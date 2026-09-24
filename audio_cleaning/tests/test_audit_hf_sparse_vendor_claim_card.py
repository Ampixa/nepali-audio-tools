from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_sparse_vendor_claim_card.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_sparse_vendor_claim_card", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


CARD = """# ID
King-ASR-665
# Language
India Nepali
# Duration
200 hours
# Speakers
400 People
# Parameters
16kHz, 16bits
# Recording Device
Mobile
# URL
https://example.com/datasets/nepali/
"""


class HfSparseVendorClaimCardTests(unittest.TestCase):
    def write_inputs(self, root: Path) -> dict[str, Path]:
        revision = "a" * 40
        repo_id = "owner/repo"
        card = root / "README.md"
        card.write_text(CARD, encoding="utf-8")
        card_sha256 = audit_script.sha256_file(card)
        card_blob = audit_script.git_blob_sha1(card)
        siblings = [
            {"rfilename": ".gitattributes", "size": 10, "blobId": "1" * 40},
            {"rfilename": "README.md", "size": card.stat().st_size, "blobId": card_blob},
        ]
        discovery = root / "discovery.jsonl"
        discovery.write_text(
            json.dumps(
                {
                    "repo_id": repo_id,
                    "revision": revision,
                    "repository_files": len(siblings),
                    "repository_bytes": sum(row["size"] for row in siblings),
                    "declared_license": None,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        repository_info = root / "repository_info.json"
        repository_info.write_text(
            json.dumps(
                {
                    "sha": revision,
                    "private": False,
                    "gated": False,
                    "tags": ["region:us"],
                    "siblings": siblings,
                }
            ),
            encoding="utf-8",
        )
        summary = root / "summary.json"
        summary.write_text(
            json.dumps(
                {
                    "status": "verified_revision_bound_retrieval",
                    "repo_id": repo_id,
                    "revision": revision,
                    "source_path": "README.md",
                    "credential_mode": "public_unauthenticated",
                    "credential_value_recorded": False,
                    "bytes": card.stat().st_size,
                    "sha256": card_sha256,
                    "response_headers": {
                        "x_repo_commit": revision,
                        "etag": f'"{card_blob}"',
                    },
                }
            ),
            encoding="utf-8",
        )
        return {
            "discovery": discovery,
            "repository_info": repository_info,
            "summary": summary,
            "card": card,
        }

    def run_audit(self, root: Path, inputs: dict[str, Path]):
        return audit_script.audit(
            inputs["discovery"],
            inputs["repository_info"],
            inputs["summary"],
            inputs["card"],
            "owner/repo",
            "a" * 40,
            "King-ASR-665",
            "India Nepali",
            200,
            400,
            16000,
            16,
            "Mobile",
            "https://example.com/datasets/nepali/",
            root / "audit.json",
        )

    def update_card_hashes(self, inputs: dict[str, Path]) -> None:
        card = inputs["card"]
        card_sha256 = audit_script.sha256_file(card)
        card_blob = audit_script.git_blob_sha1(card)
        repository = json.loads(inputs["repository_info"].read_text(encoding="utf-8"))
        repository["siblings"][1]["size"] = card.stat().st_size
        repository["siblings"][1]["blobId"] = card_blob
        inputs["repository_info"].write_text(json.dumps(repository), encoding="utf-8")
        discovery = json.loads(inputs["discovery"].read_text(encoding="utf-8"))
        discovery["repository_bytes"] = sum(row["size"] for row in repository["siblings"])
        inputs["discovery"].write_text(json.dumps(discovery) + "\n", encoding="utf-8")
        summary = json.loads(inputs["summary"].read_text(encoding="utf-8"))
        summary["bytes"] = card.stat().st_size
        summary["sha256"] = card_sha256
        summary["response_headers"]["etag"] = f'"{card_blob}"'
        inputs["summary"].write_text(json.dumps(summary), encoding="utf-8")

    def test_vendor_claim_is_blocked_at_zero_hours(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(result["source_card_claimed_hours"], 200.0)
        self.assertEqual(result["source_card_claimed_speakers"], 400)
        self.assertEqual(result["repository_payload_files"], 0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_duration_claim_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            inputs["card"].write_text(CARD.replace("200 hours", "201 hours"), encoding="utf-8")
            self.update_card_hashes(inputs)
            with self.assertRaisesRegex(ValueError, "duration claim mismatch"):
                self.run_audit(root, inputs)

    def test_rights_language_requires_separate_audit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            inputs["card"].write_text(CARD + "# License\nApache-2.0\n", encoding="utf-8")
            self.update_card_hashes(inputs)
            with self.assertRaisesRegex(ValueError, "rights evidence requiring a separate audit"):
                self.run_audit(root, inputs)

    def test_repository_payload_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            repository = json.loads(inputs["repository_info"].read_text(encoding="utf-8"))
            repository["siblings"].append(
                {"rfilename": "sample.wav", "size": 100, "blobId": "2" * 40}
            )
            inputs["repository_info"].write_text(json.dumps(repository), encoding="utf-8")
            discovery = json.loads(inputs["discovery"].read_text(encoding="utf-8"))
            discovery["repository_files"] = 3
            discovery["repository_bytes"] += 100
            inputs["discovery"].write_text(json.dumps(discovery) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unexpected payload"):
                self.run_audit(root, inputs)


if __name__ == "__main__":
    unittest.main()
