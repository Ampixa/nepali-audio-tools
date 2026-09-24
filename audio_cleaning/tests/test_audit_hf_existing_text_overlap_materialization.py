import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_existing_text_overlap_materialization.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_existing_text_overlap_materialization", SCRIPT)
assert SPEC and SPEC.loader
audit_script = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit_script)


class ExistingTextOverlapMaterializationAuditTests(unittest.TestCase):
    def write_json(self, path: Path, value):
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def update_json(self, path: Path, callback):
        value = json.loads(path.read_text(encoding="utf-8"))
        callback(value)
        path.write_text(json.dumps(value), encoding="utf-8")

    def write_inputs(self, root: Path):
        repo_id = "owner/existing"
        revision = "a" * 40
        card = root / "README.md"
        card.write_text(
            """---
license: mit
dataset_info:
  features:
  - name: audio
    dtype: audio
  - name: transcription
    dtype: string
---
""",
            encoding="utf-8",
        )
        card_blob = audit_script.git_blob_sha1(card)
        card_hash = audit_script.sha256_file(card)
        payload_paths = [f"data/train.{index}-00000-of-00001.parquet" for index in range(3)]
        payload_size = 100
        payload_bytes = payload_size * 3
        siblings = [
            {"rfilename": ".gitattributes", "size": 10, "blobId": "b" * 40},
            {"rfilename": "README.md", "size": card.stat().st_size, "blobId": card_blob},
        ]
        for index, path in enumerate(payload_paths, 1):
            siblings.append(
                {
                    "rfilename": path,
                    "size": payload_size,
                    "blobId": f"{index:040x}",
                    "lfs": {"sha256": f"{index:064x}", "size": payload_size},
                }
            )
        repository_bytes = sum(row["size"] for row in siblings)
        discovery = root / "discovery.jsonl"
        discovery.write_text(
            json.dumps(
                {
                    "repo_id": repo_id,
                    "revision": revision,
                    "declared_license": "mit",
                    "gated": "False",
                    "private": False,
                    "repository_files": 5,
                    "repository_bytes": repository_bytes,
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
                "tags": ["license:mit"],
                "cardData": {
                    "license": "mit",
                    "dataset_info": {
                        "features": [{"name": "audio"}, {"name": "transcription"}],
                        "splits": [
                            {"name": "train.0", "num_examples": 1000},
                            {"name": "train.1", "num_examples": 1000},
                            {"name": "train.2", "num_examples": 650},
                        ],
                        "download_size": payload_bytes,
                    },
                },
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
        materialization_value = {
            "status": "ok_full_materialized",
            "repo_id": repo_id,
            "hf_sha": revision,
            "rows_written": 2650,
            "parquet_files": 3,
            "parquet_bytes": payload_bytes,
            "file_rows": [{"filename": path, "size": payload_size} for path in payload_paths],
            "duration_hours": 3.404901,
            "samplerates": audit_script.EXPECTED_SAMPLE_RATES,
            "formats": audit_script.EXPECTED_FORMATS,
            "channels": {"1": 2650},
            "unique_audio_sha256": 2650,
            "exact_audio_duplicate_surplus_rows": 0,
            "missing_audio_rows": 0,
            "decode_error_rows": 0,
            "errors": [],
            "counted_clean_hours": 0.0,
        }
        internal_value = {
            "status": "ok_full_internal_dedupe_measured",
            "source_label": repo_id,
            "rows": 2650,
            "duration_hours": 3.404901,
            "unique_audio_sha256": 2650,
            "unique_audio_duration_hours": 3.404901,
            "exact_audio_duplicate_surplus_rows": 0,
            "counted_clean_hours": 0.0,
        }
        cross_value = {
            "status": "ok_no_cross_corpus_pcm_overlap",
            "source_label": repo_id,
            "source_summary": {"rows": 2650, "unique_pcm_sha256": 2650},
            "reference_rows": 272400,
            "overlap_rows": 0,
            "overlap_source_rows": 0,
            "overlap_unique_hashes": 0,
            "overlap_source_duration_hours": 0.0,
            "counted_clean_hours": 0.0,
        }
        quality_value = {
            "status": "risk_rows_found",
            "rows": [
                {
                    "lane": repo_id,
                    "audited_rows": 2650,
                    "risk_rows": 2650,
                    "risk_hours": 3.404901,
                    "sample_rate_bad_rows": 2650,
                    "missing_audio_files": 0,
                    "decode_error_rows": 0,
                }
            ],
            "counted_clean_hours": 0.0,
        }
        text_value = {
            "status": "exact_text_overlap_found",
            "source_label": repo_id,
            "rows": 2650,
            "duration_hours": 3.404901,
            "reference_text_hashes": 271271,
            "local_catalog_exact_text_overlap_rows": 2650,
            "local_catalog_exact_text_overlap_hours": 3.404901,
            "locally_fresh_after_text_overlap_rows": 0,
            "locally_fresh_after_text_overlap_hours": 0.0,
            "counted_clean_hours": 0.0,
        }
        random_pack_value = {
            "status": "ready_for_human_review",
            "repo_id": repo_id,
            "source_label": repo_id,
            "target_rows": 160,
            "sample_rows": 160,
            "sample_hours": 0.242929,
            "copied_audio_files": 160,
            "labeled_rows": 0,
            "unlabeled_rows": 160,
            "missing_audio_files": 0,
            "counted_clean_hours": 0.0,
        }
        random_labels_value = {
            "review_rows": 160,
            "labeled_rows": 0,
            "unlabeled_rows": 160,
            "decision_counts": {"unlabeled": 160},
            "duration_hours_by_decision": {"unlabeled": 0.242929},
        }
        risk_pack_value = {
            "status": "ready_for_human_review",
            "target_rows": 160,
            "sample_rows": 160,
            "sample_hours": 0.193807,
            "copied_audio_files": 160,
            "labeled_rows": 0,
            "unlabeled_rows": 160,
            "missing_audio_files": 0,
            "risk_population_rows": 2650,
            "counted_clean_hours": 0.0,
        }
        risk_labels_value = {
            "review_rows": 160,
            "labeled_rows": 0,
            "unlabeled_rows": 160,
            "decision_counts": {"unlabeled": 160},
            "duration_hours_by_decision": {"unlabeled": 0.193807},
        }
        values = {
            "materialization": materialization_value,
            "internal": internal_value,
            "cross": cross_value,
            "quality": quality_value,
            "text": text_value,
            "random_pack": random_pack_value,
            "random_labels": random_labels_value,
            "risk_pack": risk_pack_value,
            "risk_labels": risk_labels_value,
        }
        paths = {key: self.write_json(root / f"{key}.json", value) for key, value in values.items()}
        candidate = self.write_json(
            root / "candidate.json",
            {
                "repo_id": repo_id,
                "status": "full_materialized_nonadditive_policy_review_required",
                "license_policy_status": "policy_review_required_license_tag",
                "source_provenance_status": "upstream_source_incomplete",
                "duration_hours": 3.404901,
                "effective_unique_audio_hours": 3.404901,
                "effective_candidate_rows": 0,
                "effective_candidate_hours": 0.0,
                "effective_candidate_basis": "full_unique_audio_minus_exact_local_catalog_text_overlap",
                "counted_clean_hours": 0.0,
                "k2_full_materialization": materialization_value,
                "k2_full_internal_dedupe": internal_value,
                "k2_cross_corpus_pcm_dedupe": cross_value,
                "k2_audio_quality": quality_value,
                "k2_text_overlap": text_value,
                "listening_pack": random_pack_value,
                "listening_labels": random_labels_value,
                "qc_risk_pack": risk_pack_value,
                "qc_risk_labels": risk_labels_value,
            },
        )
        policy = self.write_json(
            root / "policy.json",
            {
                "version": "queryable_source_policy_v7",
                "sources": {
                    "existing": {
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
                "by_source": [{"source": "existing", "rows": 2650, "hours": 3.404901}],
                "contract_complete_rows": 0,
                "final_accepted_hours": 0.0,
                "out_segments_sha256": "d" * 64,
            },
        )
        return {
            "discovery": discovery,
            "repository": repository,
            "retrieval": retrieval,
            "card": card,
            "candidate": candidate,
            **paths,
            "publisher": publisher,
            "policy": policy,
            "payload_bytes": payload_bytes,
        }

    def run_audit(self, root: Path, inputs):
        return audit_script.audit(
            inputs["discovery"],
            inputs["repository"],
            inputs["retrieval"],
            inputs["card"],
            inputs["candidate"],
            inputs["materialization"],
            inputs["internal"],
            inputs["cross"],
            inputs["quality"],
            inputs["text"],
            inputs["random_pack"],
            inputs["random_labels"],
            inputs["risk_pack"],
            inputs["risk_labels"],
            inputs["publisher"],
            inputs["policy"],
            "existing",
            "owner/existing",
            "a" * 40,
            2650,
            3,
            inputs["payload_bytes"],
            3.404901,
            160,
            0.242929,
            0.193807,
            root / "audit.json",
        )

    def test_existing_text_overlapped_source_remains_nonadditive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(result["locally_fresh_after_text_overlap_rows"], 0)
        self.assertEqual(result["prior_disjoint_additive_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_repository_lfs_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            self.update_json(inputs["repository"], lambda value: value["siblings"][2]["lfs"].update(size=99))
            with self.assertRaisesRegex(ValueError, "repository payload LFS size mismatch"):
                self.run_audit(root, inputs)

    def test_materialization_shard_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            self.update_json(inputs["materialization"], lambda value: value["file_rows"][0].update(size=99))
            materialization = json.loads(inputs["materialization"].read_text(encoding="utf-8"))
            self.update_json(inputs["candidate"], lambda value: value.update(k2_full_materialization=materialization))
            with self.assertRaisesRegex(ValueError, "shard inventory does not match exact revision"):
                self.run_audit(root, inputs)

    def test_fresh_text_row_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            self.update_json(inputs["text"], lambda value: value.update(locally_fresh_after_text_overlap_rows=1))
            text = json.loads(inputs["text"].read_text(encoding="utf-8"))
            self.update_json(inputs["candidate"], lambda value: value.update(k2_text_overlap=text))
            with self.assertRaisesRegex(ValueError, "unexpectedly records fresh material"):
                self.run_audit(root, inputs)

    def test_repository_license_does_not_override_policy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            self.update_json(
                inputs["policy"],
                lambda value: value["sources"]["existing"].update(rights_status="redistributable"),
            )
            with self.assertRaisesRegex(ValueError, "source policy rights state mismatch"):
                self.run_audit(root, inputs)

    def test_completed_listening_requires_a_new_decision(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            self.update_json(inputs["random_labels"], lambda value: value.update(labeled_rows=1, unlabeled_rows=159))
            labels = json.loads(inputs["random_labels"].read_text(encoding="utf-8"))
            self.update_json(inputs["candidate"], lambda value: value.update(listening_labels=labels))
            with self.assertRaisesRegex(ValueError, "random listening label state mismatch"):
                self.run_audit(root, inputs)

    def test_publisher_aggregate_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            self.update_json(inputs["publisher"], lambda value: value["by_source"][0].update(rows=2649))
            with self.assertRaisesRegex(ValueError, "publisher source row count mismatch"):
                self.run_audit(root, inputs)

    def test_quality_risk_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            self.update_json(inputs["quality"], lambda value: value["rows"][0].update(risk_rows=2649))
            quality = json.loads(inputs["quality"].read_text(encoding="utf-8"))
            self.update_json(inputs["candidate"], lambda value: value.update(k2_audio_quality=quality))
            with self.assertRaisesRegex(ValueError, "quality audit risk row count mismatch"):
                self.run_audit(root, inputs)


if __name__ == "__main__":
    unittest.main()
