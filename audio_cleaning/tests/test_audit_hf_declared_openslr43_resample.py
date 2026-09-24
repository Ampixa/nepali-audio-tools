import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "audit_hf_declared_openslr43_resample.py"
)
SPEC = importlib.util.spec_from_file_location("audit_hf_declared_openslr43_resample", SCRIPT)
assert SPEC and SPEC.loader
auditor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(auditor)


class DeclaredOpenSLR43ResampleAuditTest(unittest.TestCase):
    repo_id = "Firoj112/nepali_openslr43_tts_22050"
    revision = "8" * 40
    canonical_rows = 2064
    canonical_hours = 2.796025
    frozen_rows = 8207
    frozen_hours = 22.064526

    @staticmethod
    def write_json(path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def fixture(self, root: Path) -> tuple[dict, dict[str, Path]]:
        card = root / "README.md"
        card.write_text(
            """---
language:
- ne
license: cc-by-sa-4.0
task_categories:
- text-to-speech
---
# OpenSLR Resource 43
Original dataset: https://www.openslr.org/43/
Original dataset collected by **Google**.
This dataset was resampled to 22050 Hz; the original audio was recorded at 48000 Hz.
It has a mono channel and PCM 16-bit WAV format.
The speaker_id is extracted from original filename.
Prepared for research and academic purposes.
License: CC BY-SA 4.0
""",
            encoding="utf-8",
        )
        card_sha = hashlib.sha256(card.read_bytes()).hexdigest()
        card_blob = auditor.git_blob_sha1(card)

        payload_paths = sorted(auditor.expected_payload_paths())
        payloads = []
        for index, path in enumerate(payload_paths):
            size = 100 + index
            payloads.append(
                {
                    "rfilename": path,
                    "blobId": f"{index + 1:040x}",
                    "size": size,
                    "lfs": {
                        "sha256": f"{index + 1:064x}",
                        "size": size,
                        "pointerSize": 128,
                    },
                }
            )
        siblings = [
            {"rfilename": ".gitattributes", "blobId": "a" * 40, "size": 20},
            {"rfilename": "README.md", "blobId": card_blob, "size": card.stat().st_size},
            *payloads,
        ]
        repository_bytes = sum(row["size"] for row in siblings)
        payload_bytes = sum(row["size"] for row in payloads)

        discovery = root / "discovery.jsonl"
        discovery.write_text(
            json.dumps(
                {
                    "repo_id": self.repo_id,
                    "revision": self.revision,
                    "repository_files": len(siblings),
                    "repository_bytes": repository_bytes,
                    "declared_license": "cc-by-sa-4.0",
                    "private": False,
                    "gated": "False",
                    "counted_hours": 0.0,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        repository = self.write_json(
            root / "repository.json",
            {
                "id": self.repo_id,
                "sha": self.revision,
                "private": False,
                "gated": False,
                "tags": [
                    "task_categories:text-to-speech",
                    "language:ne",
                    "license:cc-by-sa-4.0",
                    "format:parquet",
                    "modality:audio",
                    "modality:text",
                ],
                "cardData": {
                    "language": ["ne"],
                    "license": "cc-by-sa-4.0",
                    "task_categories": ["text-to-speech"],
                    "pretty_name": "Nepali Female Speech Dataset (OpenSLR43 - Resampled for XTTS)",
                },
                "siblings": siblings,
            },
        )
        retrieval = self.write_json(
            root / "retrieval.json",
            {
                "status": "verified_revision_bound_retrieval",
                "repo_id": self.repo_id,
                "revision": self.revision,
                "credential_mode": "public_unauthenticated",
                "credential_value_recorded": False,
                "source_path": "README.md",
                "bytes": card.stat().st_size,
                "sha256": card_sha,
                "counted_hours": 0.0,
                "response_headers": {
                    "x_repo_commit": self.revision,
                    "content_length": str(card.stat().st_size),
                    "etag": f'"{card_blob}"',
                },
            },
        )
        triage = self.write_json(
            root / "triage.json",
            {
                "counted_hours": 0.0,
                "decisions": [
                    {
                        "repo_id": self.repo_id,
                        "revision": self.revision,
                        "declared_license": "cc-by-sa-4.0",
                        "decision": "derivative_no_additive_hours",
                        "canonical_source": auditor.CANONICAL_SOURCE_URL,
                    }
                ],
            },
        )
        policy = self.write_json(
            root / "policy.json",
            {
                "sources": {
                    "openslr43": {
                        "license": "CC-BY-SA-4.0",
                        "rights_status": "redistributable",
                        "source_url": auditor.CANONICAL_SOURCE_URL,
                        "rights_evidence_url": auditor.CANONICAL_SOURCE_URL,
                    }
                }
            },
        )
        canonical = self.write_json(
            root / "canonical.json",
            {
                "source_url": auditor.CANONICAL_SOURCE_URL,
                "candidate_tts_base_hours": self.canonical_hours,
                "counted_clean_hours": 0.0,
                "rows": [
                    {
                        "source_url": auditor.CANONICAL_SOURCE_URL,
                        "manifest_rows": self.canonical_rows,
                        "wav_files": self.canonical_rows,
                        "duration_hours": self.canonical_hours,
                        "sample_rate_counts": {"48000": self.canonical_rows},
                        "channel_counts": {"1": self.canonical_rows},
                        "sample_width_counts": {"2": self.canonical_rows},
                        "license": "Attribution-ShareAlike 4.0 (CC BY-SA 4.0)",
                        "counted_clean_hours": 0.0,
                    }
                ],
            },
        )
        canonical_k2 = self.write_json(
            root / "canonical_k2.json",
            {
                "wav_members": self.canonical_rows,
                "extracted_wav_files": self.canonical_rows,
                "readable_wav_files": self.canonical_rows,
                "manifest_rows": self.canonical_rows,
                "duration_hours": self.canonical_hours,
                "sample_rate_counts": {"48000": self.canonical_rows},
                "channel_counts": {"1": self.canonical_rows},
                "sample_width_counts": {"2": self.canonical_rows},
            },
        )
        overlap = self.write_json(
            root / "overlap.json",
            {
                "status": "complete",
                "source_rows": self.canonical_rows,
                "source_overlap_rows": self.canonical_rows,
                "source_nonoverlap_rows": 0,
                "reference_rows": self.frozen_rows,
                "source_hours": 0.0,
                "source_nonoverlap_hours": 0.0,
                "counted_hours": 0.0,
            },
        )
        frozen = self.write_json(
            root / "frozen.json",
            {
                "status": "verified_exact_revision_aggregate_already_represented_mixed_source_rights_blocked",
                "canonical_openslr43_mapping_status": "all_2064_rows_exact_text_matched_pcm_identity_not_claimed",
                "openslr43_text_audit_sha256": auditor.sha256_file(overlap),
                "frozen_package_source_rows": self.frozen_rows,
                "frozen_package_source_hours": self.frozen_hours,
                "source_policy_sha256": auditor.sha256_file(policy),
                "candidate_audio_hours": 0.0,
                "prior_disjoint_additive_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            },
        )
        paths = {
            "discovery": discovery,
            "repository": repository,
            "retrieval": retrieval,
            "card": card,
            "triage": triage,
            "policy": policy,
            "canonical": canonical,
            "canonical_k2": canonical_k2,
            "overlap": overlap,
            "frozen": frozen,
        }
        kwargs = {
            "discovery_path": discovery,
            "repository_info_path": repository,
            "retrieval_summary_path": retrieval,
            "source_card_path": card,
            "triage_path": triage,
            "source_policy_path": policy,
            "canonical_summary_path": canonical,
            "canonical_k2_summary_path": canonical_k2,
            "canonical_text_overlap_path": overlap,
            "frozen_package_audit_path": frozen,
            "repo_id": self.repo_id,
            "revision": self.revision,
            "expected_license": "cc-by-sa-4.0",
            "expected_repository_files": len(siblings),
            "expected_repository_bytes": repository_bytes,
            "expected_payload_files": len(payloads),
            "expected_payload_bytes": payload_bytes,
            "expected_canonical_rows": self.canonical_rows,
            "expected_canonical_hours": self.canonical_hours,
            "expected_frozen_rows": self.frozen_rows,
            "expected_frozen_hours": self.frozen_hours,
        }
        return kwargs, paths

    @staticmethod
    def mutate(path: Path, callback) -> None:
        value = json.loads(path.read_text(encoding="utf-8"))
        callback(value)
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")

    def test_declared_resample_is_nonadditive_without_payload_claims(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            kwargs, _ = self.fixture(Path(temp_dir))
            result = auditor.audit(**kwargs)
        self.assertEqual(
            result["status"],
            "verified_exact_revision_declared_openslr43_resample_nonadditive_payload_unverified",
        )
        self.assertEqual(result["canonical_measured_hours"], self.canonical_hours)
        self.assertEqual(result["prior_disjoint_additive_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)
        self.assertEqual(
            result["derivative_payload_status"],
            "not_retrieved_row_pcm_identity_unverified",
        )

    def test_discovery_revision_drift_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            kwargs, _ = self.fixture(Path(temp_dir))
            kwargs["revision"] = "9" * 40
            with self.assertRaisesRegex(ValueError, "discovery revision"):
                auditor.audit(**kwargs)

    def test_duplicate_payload_lfs_hash_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            kwargs, paths = self.fixture(Path(temp_dir))
            self.mutate(
                paths["repository"],
                lambda value: value["siblings"][-1]["lfs"].update(
                    sha256=value["siblings"][-2]["lfs"]["sha256"]
                ),
            )
            with self.assertRaisesRegex(ValueError, "LFS hashes are not unique"):
                auditor.audit(**kwargs)

    def test_source_card_lineage_drift_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            kwargs, paths = self.fixture(Path(temp_dir))
            paths["card"].write_text("unrelated source\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "byte count|SHA-256|Git blob"):
                auditor.audit(**kwargs)

    def test_triage_drift_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            kwargs, paths = self.fixture(Path(temp_dir))
            self.mutate(
                paths["triage"],
                lambda value: value["decisions"][0].update(decision="hold"),
            )
            with self.assertRaisesRegex(ValueError, "triage decision"):
                auditor.audit(**kwargs)

    def test_canonical_row_drift_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            kwargs, paths = self.fixture(Path(temp_dir))
            self.mutate(
                paths["canonical"],
                lambda value: value["rows"][0].update(manifest_rows=2063),
            )
            with self.assertRaisesRegex(ValueError, "canonical OpenSLR43 row count"):
                auditor.audit(**kwargs)

    def test_partial_canonical_overlap_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            kwargs, paths = self.fixture(Path(temp_dir))
            self.mutate(
                paths["overlap"],
                lambda value: value.update(source_overlap_rows=2063, source_nonoverlap_rows=1),
            )
            with self.assertRaisesRegex(ValueError, "text overlap is incomplete"):
                auditor.audit(**kwargs)

    def test_frozen_package_drift_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            kwargs, paths = self.fixture(Path(temp_dir))
            self.mutate(
                paths["frozen"],
                lambda value: value.update(frozen_package_source_rows=8206),
            )
            with self.assertRaisesRegex(ValueError, "frozen package source row count"):
                auditor.audit(**kwargs)

    def test_source_policy_drift_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            kwargs, paths = self.fixture(Path(temp_dir))
            self.mutate(
                paths["policy"],
                lambda value: value["sources"]["openslr43"].update(rights_status="research_only"),
            )
            with self.assertRaisesRegex(ValueError, "rights status"):
                auditor.audit(**kwargs)


if __name__ == "__main__":
    unittest.main()
