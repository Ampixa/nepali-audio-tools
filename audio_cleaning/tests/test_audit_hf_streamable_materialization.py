from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_streamable_materialization.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_streamable_materialization", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


CARD = """---
license: apache-2.0
configs:
- config_name: default
  data_files:
  - split: train
    path: data/train-*
dataset_info:
  features:
  - name: audio
    dtype:
      audio:
        sampling_rate: 24000
  - name: text
    dtype: string
  splits:
  - name: train
    num_bytes: 100.0
    num_examples: 4
  download_size: 1000
  dataset_size: 100.0
---
"""


class HfStreamableMaterializationTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def write_inputs(self, root: Path) -> dict[str, Path]:
        repo_id = "owner/streamable"
        revision = "a" * 40
        card = root / "README.md"
        card.write_text(CARD, encoding="utf-8")
        card_hash = audit_script.sha256_file(card)
        card_blob = audit_script.git_blob_sha1(card)
        siblings = [
            {"rfilename": ".gitattributes", "size": 10, "blobId": "1" * 40},
            {"rfilename": "README.md", "size": card.stat().st_size, "blobId": card_blob},
            {
                "rfilename": "data/train-00000-of-00002.parquet",
                "size": 400,
                "blobId": "2" * 40,
                "lfs": {"sha256": "3" * 64, "size": 400},
            },
            {
                "rfilename": "data/train-00001-of-00002.parquet",
                "size": 600,
                "blobId": "4" * 40,
                "lfs": {"sha256": "5" * 64, "size": 600},
            },
        ]
        discovery = root / "discovery.jsonl"
        discovery.write_text(
            json.dumps(
                {
                    "repo_id": repo_id,
                    "revision": revision,
                    "repository_files": 4,
                    "repository_bytes": sum(row["size"] for row in siblings),
                    "declared_license": "apache-2.0",
                    "gated": "False",
                    "private": False,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        repository = self.write_json(
            root / "repository.json",
            {
                "id": repo_id,
                "sha": revision,
                "private": False,
                "gated": False,
                "tags": ["license:apache-2.0"],
                "cardData": {"license": "apache-2.0"},
                "siblings": siblings,
            },
        )
        retrieval = self.write_json(
            root / "retrieval.json",
            {
                "status": "verified_revision_bound_retrieval",
                "repo_id": repo_id,
                "revision": revision,
                "source_path": "README.md",
                "credential_mode": "public_unauthenticated",
                "credential_value_recorded": False,
                "bytes": card.stat().st_size,
                "sha256": card_hash,
                "response_headers": {"x_repo_commit": revision, "etag": f'"{card_blob}"'},
            },
        )
        candidate = self.write_json(
            root / "candidate.json",
            {
                "repo_id": repo_id,
                "hf_sha": revision,
                "license_tag": "apache-2.0",
                "card_license": "apache-2.0",
                "source_signals": {
                    "named_upstream_source": False,
                    "attribution_detail": False,
                    "consent_or_rights_detail": False,
                    "non_metadata_body": False,
                },
                "source_provenance_status": "upstream_source_incomplete",
                "metadata_rows": 4,
                "parquet_files": 2,
                "parquet_bytes": 1000,
                "status": "full_materialized_policy_review_required",
                "counted_clean_hours": 0.0,
            },
        )
        materialization = self.write_json(
            root / "materialization.json",
            {
                "status": "ok_full_materialized",
                "repo_id": repo_id,
                "hf_sha": revision,
                "rows_written": 4,
                "parquet_files": 2,
                "parquet_bytes": 1000,
                "duration_hours": 0.004,
                "unique_audio_sha256": 3,
                "exact_audio_duplicate_surplus_rows": 1,
                "samplerates": {"24000": 4},
                "channels": {"1": 4},
                "formats": {"WAV": 4},
                "errors": [],
                "counted_clean_hours": 0.0,
            },
        )
        internal = self.write_json(
            root / "internal.json",
            {
                "status": "ok_full_internal_dedupe_measured",
                "repo_id": repo_id,
                "rows": 4,
                "duration_hours": 0.004,
                "unique_audio_sha256": 3,
                "unique_audio_duration_hours": 0.003,
                "exact_audio_duplicate_surplus_rows": 1,
                "counted_clean_hours": 0.0,
            },
        )
        cross = self.write_json(
            root / "cross.json",
            {
                "status": "ok_no_cross_corpus_pcm_overlap",
                "source_label": repo_id,
                "source_summary": {"rows": 4, "unique_pcm_sha256": 3},
                "overlap_rows": 0,
                "overlap_source_duration_hours": 0.0,
                "counted_clean_hours": 0.0,
            },
        )
        listening = self.write_json(
            root / "listening.json",
            {
                "review_rows": 2,
                "labeled_rows": 0,
                "unlabeled_rows": 2,
                "decision_counts": {"unlabeled": 2},
            },
        )
        policy = self.write_json(
            root / "policy.json",
            {
                "version": "queryable_source_policy_v7",
                "sources": {
                    "streamable": {
                        "source_url": f"https://huggingface.co/datasets/{repo_id}",
                        "rights_evidence_url": f"https://huggingface.co/datasets/{repo_id}",
                        "rights_status": "unknown_do_not_train",
                        "license": None,
                    }
                },
            },
        )
        publisher = self.write_json(
            root / "publisher.json",
            {
                "status": "complete",
                "publisher_version": "queryable_corpus_publisher_v3",
                "by_source": [{"source": "streamable", "rows": 4, "hours": 0.004}],
                "contract_complete_rows": 0,
                "final_accepted_hours": 0.0,
                "out_segments_sha256": "6" * 64,
            },
        )
        return {
            "discovery": discovery,
            "repository": repository,
            "retrieval": retrieval,
            "card": card,
            "candidate": candidate,
            "materialization": materialization,
            "internal": internal,
            "cross": cross,
            "listening": listening,
            "policy": policy,
            "publisher": publisher,
        }

    def run_audit(self, root: Path, inputs: dict[str, Path]):
        return audit_script.audit(
            inputs["discovery"],
            inputs["repository"],
            inputs["retrieval"],
            inputs["card"],
            inputs["candidate"],
            inputs["materialization"],
            inputs["internal"],
            inputs["cross"],
            inputs["listening"],
            inputs["publisher"],
            inputs["policy"],
            "streamable",
            "owner/streamable",
            "a" * 40,
            4,
            24000,
            2,
            1000,
            0.004,
            3,
            0.003,
            2,
            root / "audit.json",
        )

    def test_existing_source_aggregate_remains_nonadditive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(result["measured_gross_audio_hours"], 0.004)
        self.assertEqual(result["measured_unique_audio_hours"], 0.003)
        self.assertEqual(result["prior_disjoint_additive_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_publisher_aggregate_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            publisher = json.loads(inputs["publisher"].read_text(encoding="utf-8"))
            publisher["by_source"][0]["rows"] = 3
            inputs["publisher"].write_text(json.dumps(publisher), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "publisher source row count mismatch"):
                self.run_audit(root, inputs)

    def test_nonzero_final_hours_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            publisher = json.loads(inputs["publisher"].read_text(encoding="utf-8"))
            publisher["final_accepted_hours"] = 0.003
            inputs["publisher"].write_text(json.dumps(publisher), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "records nonzero final_accepted_hours"):
                self.run_audit(root, inputs)

    def test_completed_listening_requires_a_different_decision(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            listening = json.loads(inputs["listening"].read_text(encoding="utf-8"))
            listening["labeled_rows"] = 1
            inputs["listening"].write_text(json.dumps(listening), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unexpectedly contains labels"):
                self.run_audit(root, inputs)

    def test_repository_license_does_not_override_policy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            policy = json.loads(inputs["policy"].read_text(encoding="utf-8"))
            policy["sources"]["streamable"]["rights_status"] = "redistributable"
            inputs["policy"].write_text(json.dumps(policy), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "source policy rights state mismatch"):
                self.run_audit(root, inputs)


if __name__ == "__main__":
    unittest.main()
