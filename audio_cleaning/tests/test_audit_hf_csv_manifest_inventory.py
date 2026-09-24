from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_csv_manifest_inventory.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_csv_manifest_inventory", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_blob(path: Path) -> str:
    data = path.read_bytes()
    return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()


class HfCsvManifestInventoryTests(unittest.TestCase):
    def write_inputs(self, root: Path) -> dict[str, Path]:
        dataset_manifest = root / "dataset_manifest.csv"
        with dataset_manifest.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=audit_script.MANIFEST_FIELDS)
            writer.writeheader()
            writer.writerow(
                {
                    "original_path": "raw/a.wav",
                    "processed_path": "processed/a.wav",
                    "transcription": "text a",
                    "dataset": "common_voice",
                    "filename": "a.wav",
                }
            )
            writer.writerow(
                {
                    "original_path": "raw/b.wav",
                    "processed_path": "processed/b.wav",
                    "transcription": "text b",
                    "dataset": "final",
                    "filename": "b.wav",
                }
            )

        training_data = root / "training_data.csv"
        with training_data.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=audit_script.TRAINING_FIELDS)
            writer.writeheader()
            writer.writerow({"audio": "a.wav", "text": "text a"})
            writer.writerow({"audio": "b.wav", "text": "text b"})

        inventory = root / "inventory.json"
        inventory.write_text(
            json.dumps(
                {
                    "status": "blocked",
                    "repo_id": "owner/repo",
                    "resolved_revision": "1" * 40,
                    "repository_files": 4,
                    "repository_bytes": 100,
                    "audio_files": [{"path": "audio/a.wav"}],
                    "audio_bytes": 50,
                    "license_tags": [],
                    "support_files": [],
                    "problems": ["readme_missing_or_duplicated"],
                    "payload_retrieval_status": "not_retrieved",
                }
            ),
            encoding="utf-8",
        )

        retrieval_manifest = root / "retrieval.jsonl"
        retrieval_rows = []
        for path in (dataset_manifest, training_data):
            retrieval_rows.append(
                {
                    "source_path": path.name,
                    "bytes": path.stat().st_size,
                    "sha256": sha256(path),
                    "git_blob_sha1": git_blob(path),
                }
            )
        retrieval_manifest.write_text(
            "".join(json.dumps(row) + "\n" for row in retrieval_rows), encoding="utf-8"
        )
        retrieval_summary = root / "retrieval_summary.json"
        retrieval_summary.write_text(
            json.dumps(
                {
                    "status": "verified",
                    "repo_id": "owner/repo",
                    "revision": "1" * 40,
                    "inventory_sha256": sha256(inventory),
                    "manifest_sha256": sha256(retrieval_manifest),
                    "files": 2,
                }
            ),
            encoding="utf-8",
        )
        return {
            "inventory": inventory,
            "retrieval_summary": retrieval_summary,
            "retrieval_manifest": retrieval_manifest,
            "dataset_manifest": dataset_manifest,
            "training_data": training_data,
        }

    def run_audit(self, root: Path, inputs: dict[str, Path]):
        return audit_script.audit(
            inputs["inventory"],
            inputs["retrieval_summary"],
            inputs["retrieval_manifest"],
            inputs["dataset_manifest"],
            inputs["training_data"],
            "owner/repo",
            "1" * 40,
            ["readme_missing_or_duplicated"],
            root / "audit.json",
        )

    def test_missing_audio_and_source_counts_are_fail_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(result["manifest_rows"], 2)
        self.assertEqual(result["manifest_rows_with_repository_audio"], 1)
        self.assertEqual(result["manifest_rows_missing_repository_audio"], 1)
        self.assertEqual(result["available_source_counts"], {"common_voice": 1})
        self.assertIn("original_recording_rights_missing", result["block_reasons"])
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_paired_text_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            text = inputs["training_data"].read_text(encoding="utf-8").replace(
                "text b", "different"
            )
            inputs["training_data"].write_text(text, encoding="utf-8")
            retrieval_rows = load_rows(inputs["retrieval_manifest"])
            retrieval_rows[1].update(
                bytes=inputs["training_data"].stat().st_size,
                sha256=sha256(inputs["training_data"]),
                git_blob_sha1=git_blob(inputs["training_data"]),
            )
            inputs["retrieval_manifest"].write_text(
                "".join(json.dumps(row) + "\n" for row in retrieval_rows),
                encoding="utf-8",
            )
            summary = json.loads(inputs["retrieval_summary"].read_text(encoding="utf-8"))
            summary["manifest_sha256"] = sha256(inputs["retrieval_manifest"])
            inputs["retrieval_summary"].write_text(json.dumps(summary), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "do not align"):
                self.run_audit(root, inputs)

    def test_retrieved_file_hash_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            inputs["dataset_manifest"].write_text("changed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "byte count mismatch|SHA-256 mismatch"):
                self.run_audit(root, inputs)


def load_rows(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


if __name__ == "__main__":
    unittest.main()
