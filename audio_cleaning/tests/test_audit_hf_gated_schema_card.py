from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_gated_schema_card.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_gated_schema_card", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


CARD = """---
dataset_info:
  features:
  - name: path
    dtype: string
  - name: audio
    dtype:
      audio:
        sampling_rate: 48000
  - name: age
    dtype: string
  - name: gender
    dtype: string
  - name: accent
    dtype: string
  - name: speaker_id
    dtype: int64
  - name: text
    dtype: string
  splits:
  - name: train
    num_bytes: 20259966.0
    num_examples: 857
  download_size: 19997015
  dataset_size: 20259966.0
configs:
- config_name: default
  data_files:
  - split: train
    path: data/train-*
---
"""


class HfGatedSchemaCardTests(unittest.TestCase):
    def write_inputs(self, root: Path) -> dict[str, Path]:
        repo_id = "owner/repo"
        revision = "a" * 40
        payload_path = "data/train-00000-of-00001.parquet"
        card = root / "README.md"
        card.write_text(CARD, encoding="utf-8")
        card_sha256 = audit_script.sha256_file(card)
        card_blob = audit_script.git_blob_sha1(card)
        siblings = [
            {"rfilename": ".gitattributes", "size": 10, "blobId": "1" * 40},
            {"rfilename": "README.md", "size": card.stat().st_size, "blobId": card_blob},
            {
                "rfilename": payload_path,
                "size": 19997015,
                "blobId": "2" * 40,
                "lfs": {"sha256": "3" * 64, "size": 19997015},
            },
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
                    "gated": "manual",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        repository_info = root / "repository_info.json"
        repository_info.write_text(
            json.dumps(
                {
                    "id": repo_id,
                    "sha": revision,
                    "private": False,
                    "gated": "manual",
                    "tags": ["format:parquet"],
                    "cardData": None,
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
        access_job = root / "payload_access_job.json"
        access_job.write_text(
            json.dumps(
                {
                    "status": "failed",
                    "repo_id": repo_id,
                    "revision": revision,
                    "source_path": payload_path,
                    "max_bytes": 1024,
                    "error": "HTTPError: HTTP Error 401: Unauthorized",
                    "credential_mode": "public_unauthenticated",
                    "credential_value_recorded": False,
                }
            ),
            encoding="utf-8",
        )
        return {
            "discovery": discovery,
            "repository_info": repository_info,
            "summary": summary,
            "card": card,
            "access_job": access_job,
        }

    def run_audit(self, root: Path, inputs: dict[str, Path]):
        return audit_script.audit(
            inputs["discovery"],
            inputs["repository_info"],
            inputs["summary"],
            inputs["card"],
            inputs["access_job"],
            "owner/repo",
            "a" * 40,
            857,
            48000,
            "data/train-00000-of-00001.parquet",
            19997015,
            1024,
            root / "audit.json",
        )

    def update_card_hashes(self, inputs: dict[str, Path]) -> None:
        card = inputs["card"]
        digest = audit_script.sha256_file(card)
        blob = audit_script.git_blob_sha1(card)
        repository = json.loads(inputs["repository_info"].read_text(encoding="utf-8"))
        repository["siblings"][1]["size"] = card.stat().st_size
        repository["siblings"][1]["blobId"] = blob
        inputs["repository_info"].write_text(json.dumps(repository), encoding="utf-8")
        discovery = json.loads(inputs["discovery"].read_text(encoding="utf-8"))
        discovery["repository_bytes"] = sum(row["size"] for row in repository["siblings"])
        inputs["discovery"].write_text(json.dumps(discovery) + "\n", encoding="utf-8")
        summary = json.loads(inputs["summary"].read_text(encoding="utf-8"))
        summary["bytes"] = card.stat().st_size
        summary["sha256"] = digest
        summary["response_headers"]["etag"] = f'"{blob}"'
        inputs["summary"].write_text(json.dumps(summary), encoding="utf-8")

    def test_gated_schema_card_is_blocked_at_zero_hours(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(result["source_card_declared_rows"], 857)
        self.assertEqual(result["repository_access_status"], "manual_gate_public_probe_http_401")
        self.assertEqual(result["privacy_review_status"], "required_demographic_fields_declared")
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_gate_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            discovery = json.loads(inputs["discovery"].read_text(encoding="utf-8"))
            discovery["gated"] = "False"
            inputs["discovery"].write_text(json.dumps(discovery) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "does not record a manual gate"):
                self.run_audit(root, inputs)

    def test_license_evidence_requires_separate_audit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            inputs["card"].write_text(CARD.replace("dataset_info:", "license: apache-2.0\ndataset_info:"), encoding="utf-8")
            self.update_card_hashes(inputs)
            with self.assertRaisesRegex(ValueError, "license evidence requiring a separate audit"):
                self.run_audit(root, inputs)

    def test_successful_payload_probe_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            job = json.loads(inputs["access_job"].read_text(encoding="utf-8"))
            job["status"] = "complete"
            job.pop("error")
            inputs["access_job"].write_text(json.dumps(job), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "does not record an HTTP 401"):
                self.run_audit(root, inputs)


if __name__ == "__main__":
    unittest.main()
