from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_empty_source_card.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_empty_source_card", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


def git_blob(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()


class HfEmptySourceCardTests(unittest.TestCase):
    def fixture(self, root: Path):
        data = b"---\nlicense: unknown\n---\n"
        card = root / "README.md"
        card.write_bytes(data)
        inventory = root / "inventory.json"
        inventory.write_text(
            json.dumps(
                {
                    "status": "verified",
                    "repo_id": "owner/repo",
                    "requested_revision": "a" * 40,
                    "resolved_revision": "a" * 40,
                    "payload_retrieval_status": "not_retrieved",
                    "license_tags": ["unknown"],
                    "repository_files": 2,
                    "repository_bytes": 100,
                    "support_files": [
                        {
                            "path": "README.md",
                            "size": len(data),
                            "blob_id": git_blob(data),
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        manifest = root / "retrieval.jsonl"
        manifest.write_text(
            json.dumps(
                {
                    "source_path": "README.md",
                    "status": "verified",
                    "expected_git_blob_sha1": git_blob(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )
            + "\n",
            encoding="utf-8",
        )
        summary = root / "summary.json"
        summary.write_text(
            json.dumps(
                {
                    "status": "verified",
                    "repo_id": "owner/repo",
                    "revision": "a" * 40,
                    "credential_mode": "public_unauthenticated",
                    "credential_value_recorded": False,
                    "inventory_sha256": audit_script.sha256_file(inventory),
                    "manifest_sha256": audit_script.sha256_file(manifest),
                    "files": 1,
                }
            ),
            encoding="utf-8",
        )
        return inventory, manifest, summary, card

    def run_audit(self, root: Path):
        return audit_script.audit(
            *self.fixture(root),
            "owner/repo",
            "a" * 40,
            "unknown",
            root / "output.json",
        )

    def test_license_placeholder_card_is_provenance_blocked(self):
        with tempfile.TemporaryDirectory() as temporary:
            result = self.run_audit(Path(temporary))
        self.assertEqual(result["status"], "blocked_original_recording_provenance_missing")
        self.assertEqual(result["license_evidence_status"], "unresolved_placeholder")
        self.assertEqual(result["candidate_audio_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_nonempty_card_body_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture = list(self.fixture(root))
            fixture[3].write_text("---\nlicense: unknown\n---\nSource: somewhere\n")
            with self.assertRaisesRegex(ValueError, "byte size does not match"):
                audit_script.audit(
                    *fixture,
                    "owner/repo",
                    "a" * 40,
                    "unknown",
                    root / "output.json",
                )

    def test_extra_front_matter_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture = list(self.fixture(root))
            data = b"---\nlicense: unknown\nlanguage: ne\n---\n"
            fixture[3].write_bytes(data)
            inventory = json.loads(fixture[0].read_text(encoding="utf-8"))
            inventory["support_files"][0].update(size=len(data), blob_id=git_blob(data))
            fixture[0].write_text(json.dumps(inventory), encoding="utf-8")
            manifest_row = json.loads(fixture[1].read_text(encoding="utf-8"))
            manifest_row.update(
                expected_git_blob_sha1=git_blob(data),
                sha256=hashlib.sha256(data).hexdigest(),
            )
            fixture[1].write_text(json.dumps(manifest_row) + "\n", encoding="utf-8")
            summary = json.loads(fixture[2].read_text(encoding="utf-8"))
            summary.update(
                inventory_sha256=audit_script.sha256_file(fixture[0]),
                manifest_sha256=audit_script.sha256_file(fixture[1]),
            )
            fixture[2].write_text(json.dumps(summary), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "metadata beyond"):
                audit_script.audit(
                    *fixture,
                    "owner/repo",
                    "a" * 40,
                    "unknown",
                    root / "output.json",
                )


if __name__ == "__main__":
    unittest.main()
