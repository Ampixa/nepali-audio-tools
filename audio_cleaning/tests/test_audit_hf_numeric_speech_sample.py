from __future__ import annotations

import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_numeric_speech_sample.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_numeric_speech_sample", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


CARD = """---
license: apache-2.0
dataset_info:
  features:
  - name: audio
    dtype: audio
  - name: transcript
    dtype: string
  - name: file_name
    dtype: string
  splits:
  - name: train
    num_bytes: 100.0
    num_examples: 2
  download_size: 1000
  dataset_size: 100.0
configs:
- config_name: default
  data_files:
  - split: train
    path: data/train-*
---
"""


class HfNumericSpeechSampleTests(unittest.TestCase):
    def write_inputs(self, root: Path) -> dict[str, Path]:
        repo_id = "owner/numeric"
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
                "size": 1000,
                "blobId": "2" * 40,
                "lfs": {"sha256": "3" * 64, "size": 1000},
            },
        ]
        discovery = root / "discovery.jsonl"
        discovery.write_text(
            json.dumps(
                {
                    "repo_id": repo_id,
                    "revision": revision,
                    "repository_files": 3,
                    "repository_bytes": sum(row["size"] for row in siblings),
                    "declared_license": "apache-2.0",
                    "gated": "False",
                    "private": False,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        repository = root / "repository.json"
        repository.write_text(
            json.dumps(
                {
                    "id": repo_id,
                    "sha": revision,
                    "private": False,
                    "gated": False,
                    "tags": ["license:apache-2.0"],
                    "cardData": {"license": "apache-2.0"},
                    "siblings": siblings,
                }
            ),
            encoding="utf-8",
        )
        retrieval = root / "retrieval.json"
        retrieval.write_text(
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
                    "response_headers": {"x_repo_commit": revision, "etag": f'"{card_blob}"'},
                }
            ),
            encoding="utf-8",
        )
        candidate = root / "candidate.json"
        candidate.write_text(
            json.dumps(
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
                    "domain_status": "narrow_numeric_speech_not_general_tts_base",
                    "metadata_rows": 2,
                    "parquet_files": 1,
                    "parquet_bytes": 1000,
                    "sample_rows": 2,
                    "sample_duration_hours": 0.001,
                    "estimated_duration_hours": 0.01,
                    "sample_unique_audio_sha1": 2,
                    "transcript_stats": {
                        "rows": 2,
                        "numeric_transcript_rows": 2,
                        "numeric_transcript_row_pct": 100.0,
                    },
                    "counted_clean_hours": 0.0,
                }
            ),
            encoding="utf-8",
        )
        sample = root / "sample.json"
        summary = {
            "repo_id": repo_id,
            "metadata_rows": 2,
            "parquet_bytes": 1000,
            "sample_unique_audio_sha1": 2,
            "counted_clean_hours": 0.0,
        }
        sample.write_text(
            json.dumps(
                {
                    "repos": [repo_id],
                    "repo_count": 1,
                    "status": "candidate_sample_duration_estimated_not_counted",
                    "full_row_coverage": False,
                    "errors": [],
                    "sample_rows": 2,
                    "sample_duration_hours": 0.001,
                    "estimated_duration_hours": 0.01,
                    "counted_clean_hours": 0.0,
                    "repo_summaries": [summary],
                }
            ),
            encoding="utf-8",
        )
        sample_rows = root / "rows.tsv"
        with sample_rows.open("w", encoding="utf-8", newline="") as destination:
            fieldnames = [
                "repo_id",
                "parquet_file",
                "duration_sec",
                "samplerate",
                "channels",
                "format",
                "audio_sha1",
                "local_catalog_text_overlap",
            ]
            writer = csv.DictWriter(destination, fieldnames=fieldnames, delimiter="\t")
            writer.writeheader()
            writer.writerow(
                {
                    "repo_id": repo_id,
                    "parquet_file": payload_path,
                    "duration_sec": "1.2",
                    "samplerate": "48000",
                    "channels": "1",
                    "format": "MP3",
                    "audio_sha1": "4" * 40,
                    "local_catalog_text_overlap": "False",
                }
            )
            writer.writerow(
                {
                    "repo_id": repo_id,
                    "parquet_file": payload_path,
                    "duration_sec": "2.4",
                    "samplerate": "48000",
                    "channels": "2",
                    "format": "MP3",
                    "audio_sha1": "5" * 40,
                    "local_catalog_text_overlap": "False",
                }
            )
        return {
            "discovery": discovery,
            "repository": repository,
            "retrieval": retrieval,
            "card": card,
            "candidate": candidate,
            "sample": sample,
            "sample_rows": sample_rows,
        }

    def run_audit(self, root: Path, inputs: dict[str, Path]):
        return audit_script.audit(
            inputs["discovery"],
            inputs["repository"],
            inputs["retrieval"],
            inputs["card"],
            inputs["candidate"],
            inputs["sample"],
            inputs["sample_rows"],
            "owner/numeric",
            "a" * 40,
            2,
            "data/train-00000-of-00001.parquet",
            1000,
            2,
            0.001,
            0.01,
            root / "audit.json",
        )

    def test_numeric_sample_projection_remains_zero_hour(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(result["historical_sample_rows"], 2)
        self.assertEqual(result["duration_status"], "bounded_sample_projection_not_full_duration")
        self.assertEqual(result["repository_license_status"], "apache_2_0_declared_upstream_audio_rights_unproven")
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_nonempty_card_body_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            card = inputs["card"]
            card.write_text(CARD + "No provenance here.\n", encoding="utf-8")
            repository = json.loads(inputs["repository"].read_text(encoding="utf-8"))
            repository["siblings"][1]["size"] = card.stat().st_size
            repository["siblings"][1]["blobId"] = audit_script.git_blob_sha1(card)
            inputs["repository"].write_text(json.dumps(repository), encoding="utf-8")
            discovery = json.loads(inputs["discovery"].read_text(encoding="utf-8"))
            discovery["repository_bytes"] = sum(row["size"] for row in repository["siblings"])
            inputs["discovery"].write_text(json.dumps(discovery) + "\n", encoding="utf-8")
            retrieval = json.loads(inputs["retrieval"].read_text(encoding="utf-8"))
            retrieval["bytes"] = card.stat().st_size
            retrieval["sha256"] = audit_script.sha256_file(card)
            retrieval["response_headers"]["etag"] = f'"{audit_script.git_blob_sha1(card)}"'
            inputs["retrieval"].write_text(json.dumps(retrieval), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unexpected provenance prose"):
                self.run_audit(root, inputs)

    def test_claimed_upstream_source_requires_a_different_decision(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            candidate = json.loads(inputs["candidate"].read_text(encoding="utf-8"))
            candidate["source_signals"]["named_upstream_source"] = True
            inputs["candidate"].write_text(json.dumps(candidate), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "source-provenance signals changed"):
                self.run_audit(root, inputs)

    def test_duplicate_sample_audio_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            lines = inputs["sample_rows"].read_text(encoding="utf-8").splitlines()
            fields = lines[1].split("\t")
            second = lines[2].split("\t")
            second[6] = fields[6]
            inputs["sample_rows"].write_text("\n".join([lines[0], lines[1], "\t".join(second)]) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "audio hashes are not unique"):
                self.run_audit(root, inputs)

    def test_nonzero_historical_count_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            sample = json.loads(inputs["sample"].read_text(encoding="utf-8"))
            sample["counted_clean_hours"] = 0.001
            inputs["sample"].write_text(json.dumps(sample), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "records nonzero counted_clean_hours"):
                self.run_audit(root, inputs)


if __name__ == "__main__":
    unittest.main()
