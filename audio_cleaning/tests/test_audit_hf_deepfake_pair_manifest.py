from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_deepfake_pair_manifest.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_deepfake_pair_manifest", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_blob(path: Path) -> str:
    data = path.read_bytes()
    return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()


class HfDeepfakePairManifestTests(unittest.TestCase):
    def write_inputs(self, root: Path) -> dict[str, Path]:
        metadata = root / "dataset.csv"
        with metadata.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=["filepath", "label"])
            writer.writeheader()
            writer.writerow({"filepath": "/root/real/a.wav", "label": "0"})
            writer.writerow({"filepath": "/root/fake/a.wav", "label": "1"})
        inventory = root / "inventory.json"
        inventory.write_text(
            json.dumps(
                {
                    "status": "blocked",
                    "repo_id": "owner/repo",
                    "resolved_revision": "1" * 40,
                    "repository_files": 4,
                    "repository_bytes": 100,
                    "audio_files": [{"path": "real/a.wav"}, {"path": "fake/a.wav"}],
                    "audio_bytes": 80,
                    "license_tags": [],
                    "support_files": [],
                    "problems": ["readme_missing_or_duplicated"],
                    "payload_retrieval_status": "not_retrieved",
                }
            ),
            encoding="utf-8",
        )
        retrieval_manifest = root / "retrieval.jsonl"
        retrieval_manifest.write_text(
            json.dumps(
                {
                    "source_path": "dataset.csv",
                    "bytes": metadata.stat().st_size,
                    "sha256": sha256(metadata),
                    "git_blob_sha1": git_blob(metadata),
                }
            )
            + "\n",
            encoding="utf-8",
        )
        retrieval_summary = root / "summary.json"
        retrieval_summary.write_text(
            json.dumps(
                {
                    "status": "verified",
                    "files": 1,
                    "repo_id": "owner/repo",
                    "revision": "1" * 40,
                    "inventory_sha256": sha256(inventory),
                    "manifest_sha256": sha256(retrieval_manifest),
                }
            ),
            encoding="utf-8",
        )
        canonical = root / "canonical.tsv"
        canonical.write_text("a\ttext\n", encoding="utf-8")
        return {
            "metadata": metadata,
            "inventory": inventory,
            "retrieval_manifest": retrieval_manifest,
            "retrieval_summary": retrieval_summary,
            "canonical": canonical,
        }

    def run_audit(self, root: Path, inputs: dict[str, Path]):
        return audit_script.audit(
            inputs["inventory"],
            inputs["retrieval_summary"],
            inputs["retrieval_manifest"],
            inputs["metadata"],
            inputs["canonical"],
            "owner/repo",
            "1" * 40,
            1,
            root / "audit.json",
        )

    def refresh_retrieval_hashes(self, inputs: dict[str, Path]) -> None:
        row = {
            "source_path": "dataset.csv",
            "bytes": inputs["metadata"].stat().st_size,
            "sha256": sha256(inputs["metadata"]),
            "git_blob_sha1": git_blob(inputs["metadata"]),
        }
        inputs["retrieval_manifest"].write_text(json.dumps(row) + "\n", encoding="utf-8")
        summary = json.loads(inputs["retrieval_summary"].read_text(encoding="utf-8"))
        summary["manifest_sha256"] = sha256(inputs["retrieval_manifest"])
        inputs["retrieval_summary"].write_text(json.dumps(summary), encoding="utf-8")

    def test_exact_pair_and_canonical_key_match_are_zero_hour(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(result["real_fake_pairs"], 1)
        self.assertEqual(result["canonical_filename_matches"], 1)
        self.assertEqual(result["final_accepted_hours"], 0.0)
        self.assertFalse(result["payload_audio_retrieved"])

    def test_wrong_fake_label_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            text = inputs["metadata"].read_text(encoding="utf-8").replace("fake/a.wav,1", "fake/a.wav,0")
            inputs["metadata"].write_text(text, encoding="utf-8")
            self.refresh_retrieval_hashes(inputs)
            with self.assertRaisesRegex(ValueError, "label does not match"):
                self.run_audit(root, inputs)

    def test_canonical_key_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            inputs["canonical"].write_text("b\ttext\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "canonical key index"):
                self.run_audit(root, inputs)


if __name__ == "__main__":
    unittest.main()
