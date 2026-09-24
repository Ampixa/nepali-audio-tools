from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_aadarsh_source_card.py"
SPEC = importlib.util.spec_from_file_location("audit_aadarsh_source_card", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


def git_blob(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()


class AadarshSourceCardTests(unittest.TestCase):
    def fixture(self, root: Path) -> tuple[Path, Path, Path, Path]:
        card = root / "README.md"
        data = (
            b"---\ndataset_info:\n  features:\n  - name: audio\n    dtype: large_string\n"
            b"  - name: text\n    dtype: large_string\n  splits:\n  - name: train\n"
            b"    num_examples: 49216\n  download_size: 2785290\n  dataset_size: 17310317\n"
            b"configs:\n- config_name: default\n---\n"
        )
        card.write_bytes(data)
        files = [
            {"path": ".gitattributes", "size": 1, "blob_id": "a", "lfs_sha256": None},
            {"path": "README.md", "size": len(data), "blob_id": git_blob(data), "lfs_sha256": None},
        ]
        for index in range(34):
            files.append(
                {
                    "path": f"arrow_dataset/data-{index:05d}-of-00034.arrow",
                    "size": 100,
                    "blob_id": f"arrow-{index}",
                    "lfs_sha256": "a" * 64,
                }
            )
        for path in (
            "arrow_dataset/dataset_info.json",
            "arrow_dataset/state.json",
            "data/train-00000-of-00001.parquet",
            "nepali_asr_dataset.parquet",
        ):
            files.append({"path": path, "size": 1, "blob_id": path, "lfs_sha256": None})
        inventory = root / "inventory.json"
        inventory.write_text(
            json.dumps(
                {
                    "status": "verified",
                    "repo_id": audit_script.EXPECTED_REPO,
                    "resolved_revision": audit_script.EXPECTED_REVISION,
                    "repository_files": 40,
                    "repository_bytes": sum(row["size"] for row in files),
                    "license_tags": [],
                    "gated": "auto",
                    "files": files,
                }
            )
        )
        retrieval = root / "retrieval.jsonl"
        retrieval.write_text(
            json.dumps(
                {
                    "source_path": "README.md",
                    "local_path": str(card.resolve()),
                    "status": "verified",
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )
            + "\n"
        )
        access = root / "access.json"
        access.write_text(
            json.dumps(
                {
                    "status": "verified",
                    "inventory_sha256": hashlib.sha256(inventory.read_bytes()).hexdigest(),
                    "access_status": "credential_not_authorized",
                    "http_status": 403,
                    "payload_retrieved": False,
                }
            )
        )
        return inventory, retrieval, card, access

    def test_minimal_gated_card_is_blocked_at_zero_hours(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = audit_script.audit(*self.fixture(root), root / "output.json")
        self.assertEqual(result["status"], "blocked_missing_access_license_and_provenance")
        self.assertEqual(result["source_card_rows"], 49216)
        self.assertEqual(result["arrow_shards"], 34)
        self.assertEqual(result["rights_status"], "unknown_do_not_train")
        self.assertEqual(result["candidate_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_changed_gate_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture = self.fixture(root)
            access = json.loads(fixture[3].read_text())
            access["access_status"] = "authorized_dry_run"
            access["http_status"] = 200
            fixture[3].write_text(json.dumps(access))
            with self.assertRaisesRegex(ValueError, "no longer fail-closed"):
                audit_script.audit(*fixture, root / "output.json")


if __name__ == "__main__":
    unittest.main()
