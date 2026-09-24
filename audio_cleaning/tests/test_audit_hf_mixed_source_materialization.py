import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_mixed_source_materialization.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_mixed_source_materialization", SCRIPT)
assert SPEC and SPEC.loader
audit_script = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit_script)


class MixedSourceMaterializationAuditTests(unittest.TestCase):
    def write_json(self, path: Path, value):
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def write_inputs(self, root: Path):
        repo_id = "owner/mixed"
        revision = "a" * 40
        card = root / "README.md"
        card.write_text(
            """---
license: mit
---

Audio samples were collected from various open-source platforms and other publicly available sources.
The collection contains approximately 22.87 hours.

| Dataset | Audio size (Hrs) |
| --- | --- |
| Common Voice 20 | 1.71 |
| Google Fleurs | 14.38 |
| OpenSLR 143 | 1.24 |
| OpenSLR 43 | 2.80 |
| Nepali Parliament Audio | 2.74 |
""",
            encoding="utf-8",
        )
        card_blob = audit_script.git_blob_sha1(card)
        card_hash = audit_script.sha256_file(card)
        payload_paths = [
            *(f"data/test-{index:05d}-of-00002.parquet" for index in range(2)),
            *(f"data/train-{index:05d}-of-00012.parquet" for index in range(12)),
        ]
        payload_size = 100
        payload_bytes = payload_size * len(payload_paths)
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
                    "repository_files": 16,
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
                            {"name": "train", "num_examples": 7481},
                            {"name": "test", "num_examples": 726},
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
            "rows_written": 8207,
            "parquet_files": 14,
            "parquet_bytes": payload_bytes,
            "file_rows": [{"filename": path, "size": payload_size} for path in payload_paths],
            "duration_hours": 22.064526,
            "samplerates": audit_script.EXPECTED_SAMPLE_RATES,
            "channels": {"1": 8207},
            "formats": {"WAV": 8207},
            "unique_audio_sha256": 8207,
            "exact_audio_duplicate_surplus_rows": 0,
            "missing_audio_rows": 0,
            "decode_error_rows": 0,
            "errors": [],
            "counted_clean_hours": 0.0,
        }
        internal_value = {
            "status": "ok_full_internal_dedupe_measured",
            "source_label": repo_id,
            "rows": 8207,
            "duration_hours": 22.064526,
            "unique_audio_sha256": 8207,
            "unique_audio_duration_hours": 22.064526,
            "exact_audio_duplicate_surplus_rows": 0,
            "counted_clean_hours": 0.0,
        }
        cross_value = {
            "status": "ok_no_cross_corpus_pcm_overlap",
            "source_label": repo_id,
            "source_summary": {"rows": 8207, "unique_pcm_sha256": 8207},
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
                    "audited_rows": 8207,
                    "risk_rows": 5526,
                    "risk_hours": 13.68676,
                    "missing_audio_files": 0,
                    "decode_error_rows": 0,
                }
            ],
            "counted_clean_hours": 0.0,
        }
        shunyalabs_value = {
            "status": "ok",
            "source": repo_id,
            "reference": "shunyalabs/nepali-speech-dataset",
            "source_rows": 8207,
            "source_hours": 22.064526,
            "audio_overlap_rows": 4363,
            "audio_overlap_hours": 14.509983,
            "audio_or_text_overlap_rows": 4363,
            "audio_or_text_overlap_hours": 14.509983,
            "fresh_after_audio_or_text_overlap_rows": 3844,
            "fresh_after_audio_or_text_overlap_hours": 7.554543,
            "counted_clean_hours": 0.0,
        }
        materialization = self.write_json(root / "materialization.json", materialization_value)
        internal = self.write_json(root / "internal.json", internal_value)
        cross = self.write_json(root / "cross.json", cross_value)
        quality = self.write_json(root / "quality.json", quality_value)
        shunyalabs = self.write_json(root / "shunyalabs.json", shunyalabs_value)
        candidate = self.write_json(
            root / "candidate.json",
            {
                "repo_id": repo_id,
                "hf_sha": revision,
                "license_tag": "mit",
                "card_license": "mit",
                "source_signals": {
                    "named_upstream_source": True,
                    "attribution_detail": True,
                    "consent_or_rights_detail": False,
                    "non_metadata_body": True,
                },
                "source_provenance_status": "upstream_source_incomplete",
                "status": "full_materialized_nonadditive_policy_review_required",
                "effective_unique_audio_hours": 22.064526,
                "effective_candidate_hours": 7.554543,
                "effective_candidate_basis": "k2_full_internal_dedupe_minus_direct_shunyalabs_audio_or_text_overlap",
                "counted_clean_hours": 0.0,
                "k2_full_materialization": materialization_value,
                "k2_full_internal_dedupe": internal_value,
                "k2_cross_corpus_pcm_dedupe": cross_value,
                "k2_audio_quality": quality_value,
                "shunyalabs_direct_overlap": shunyalabs_value,
            },
        )
        reference_hash = "c" * 64
        fleurs_metadata = self.write_json(
            root / "fleurs_metadata.json",
            {
                "status": "complete",
                "repo_id": "google/fleurs",
                "rows": 4363,
                "metadata_hours": 14.509983,
                "sample_rate": 16000,
                "license": "cc-by-4.0",
                "unresolved_audio_rows": 4363,
                "final_accepted_hours": 0.0,
            },
        )
        fleurs_keys = self.write_json(
            root / "fleurs_keys.json",
            {
                "status": "complete",
                "source_rows": 4363,
                "source_overlap_rows": 4363,
                "source_nonoverlap_rows": 0,
                "source_overlap_hours": 14.509983,
                "source_nonoverlap_hours": 0.0,
                "source_rows_with_full_comparison_match": 4363,
                "comparison_result_counts": {
                    "num_samples=frames:equal": 4363,
                    "sample_rate=samplerate:equal": 4363,
                },
                "reference_manifests": [{"sha256": reference_hash}],
                "counted_hours": 0.0,
            },
        )
        openslr43 = self.write_json(
            root / "openslr43.json",
            {
                "status": "complete",
                "source_rows": 2064,
                "source_overlap_rows": 2064,
                "source_nonoverlap_rows": 0,
                "reference_manifests": [{"sha256": reference_hash}],
                "counted_hours": 0.0,
            },
        )
        openslr143 = self.write_json(
            root / "openslr143.json",
            {
                "status": "complete",
                "source_rows": 675,
                "source_overlap_rows": 675,
                "source_nonoverlap_rows": 0,
                "source_overlap_hours": 1.241604,
                "source_nonoverlap_hours": 0.0,
                "reference_manifests": [{"sha256": reference_hash}],
                "counted_hours": 0.0,
            },
        )
        common_voice = self.write_json(
            root / "common_voice.json",
            {
                "status": "complete",
                "input_rows": 8207,
                "selected_rows": 772,
                "selected_hours": 0.8151,
                "input_manifest_sha256": reference_hash,
                "duplicate_selected_values": 0,
                "blank_field_rows": 0,
                "counted_hours": 0.0,
            },
        )
        policy = self.write_json(
            root / "policy.json",
            {
                "version": "queryable_source_policy_v7",
                "sources": {
                    "mixed": {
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
                "by_source": [{"source": "mixed", "rows": 8207, "hours": 22.064526}],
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
            "materialization": materialization,
            "internal": internal,
            "cross": cross,
            "quality": quality,
            "shunyalabs": shunyalabs,
            "fleurs_metadata": fleurs_metadata,
            "fleurs_keys": fleurs_keys,
            "openslr43": openslr43,
            "openslr143": openslr143,
            "common_voice": common_voice,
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
            inputs["shunyalabs"],
            inputs["fleurs_metadata"],
            inputs["fleurs_keys"],
            inputs["openslr43"],
            inputs["openslr143"],
            inputs["common_voice"],
            inputs["publisher"],
            inputs["policy"],
            "mixed",
            "owner/mixed",
            "a" * 40,
            8207,
            14,
            inputs["payload_bytes"],
            22.064526,
            4363,
            14.509983,
            3844,
            7.554543,
            5526,
            13.68676,
            root / "audit.json",
        )

    def update_json(self, path: Path, callback):
        value = json.loads(path.read_text(encoding="utf-8"))
        callback(value)
        path.write_text(json.dumps(value), encoding="utf-8")

    def test_existing_mixed_source_aggregate_remains_nonadditive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(result["historical_shunyalabs_fresh_hours"], 7.554543)
        self.assertEqual(result["prior_disjoint_additive_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_repository_lfs_size_drift_is_rejected(self):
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

            def change(value):
                value["file_rows"][0]["size"] = 99

            self.update_json(inputs["materialization"], change)
            materialization = json.loads(inputs["materialization"].read_text(encoding="utf-8"))
            self.update_json(inputs["candidate"], lambda value: value.update(k2_full_materialization=materialization))
            with self.assertRaisesRegex(ValueError, "shard inventory does not match exact revision"):
                self.run_audit(root, inputs)

    def test_fleurs_mapping_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            self.update_json(inputs["fleurs_keys"], lambda value: value.update(source_overlap_rows=4362))
            with self.assertRaisesRegex(ValueError, "FLEURS source-key audit overlap row count mismatch"):
                self.run_audit(root, inputs)

    def test_repository_license_does_not_override_source_policy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            self.update_json(
                inputs["policy"],
                lambda value: value["sources"]["mixed"].update(rights_status="redistributable"),
            )
            with self.assertRaisesRegex(ValueError, "source policy rights state mismatch"):
                self.run_audit(root, inputs)

    def test_publisher_aggregate_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            self.update_json(inputs["publisher"], lambda value: value["by_source"][0].update(rows=8206))
            with self.assertRaisesRegex(ValueError, "publisher source row count mismatch"):
                self.run_audit(root, inputs)

    def test_nonzero_final_hours_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            self.update_json(inputs["publisher"], lambda value: value.update(final_accepted_hours=1.0))
            with self.assertRaisesRegex(ValueError, "records nonzero final_accepted_hours"):
                self.run_audit(root, inputs)

    def test_quality_risk_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            self.update_json(inputs["quality"], lambda value: value["rows"][0].update(risk_rows=5525))
            quality = json.loads(inputs["quality"].read_text(encoding="utf-8"))
            self.update_json(inputs["candidate"], lambda value: value.update(k2_audio_quality=quality))
            with self.assertRaisesRegex(ValueError, "quality audit risk row count mismatch"):
                self.run_audit(root, inputs)


if __name__ == "__main__":
    unittest.main()
