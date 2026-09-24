from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_community_json_manifest.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_community_json_manifest", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


class HfCommunityJsonManifestTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def write_summary(
        self, path: Path, payload: Path, repo_id: str, revision: str, source_path: str
    ) -> None:
        self.write_json(
            path,
            {
                "status": "verified_revision_bound_retrieval",
                "repo_id": repo_id,
                "revision": revision,
                "source_path": source_path,
                "credential_mode": "public_unauthenticated",
                "credential_value_recorded": False,
                "bytes": payload.stat().st_size,
                "sha256": audit_script.sha256_file(payload),
                "response_headers": {"x_repo_commit": revision},
            },
        )

    def write_inputs(self, root: Path) -> dict[str, Path]:
        repo_id = "owner/community"
        revision = "a" * 40
        readme = root / "README.md"
        readme.write_text(
            "# Community data\n\nCollected through "
            "https://huggingface.co/spaces/darvilab/Nepali-ASR-Open-Data-Collection\n\n"
            "**License:** Apache\n",
            encoding="utf-8",
        )
        metadata_root = root / "retrieved" / "metadata_entries"
        metadata_root.mkdir(parents=True)
        records = {}
        for index in range(2):
            record_id = f"record-{index}"
            record = {
                "id": record_id,
                "hf_audio_path": f"audio/{record_id}.wav",
                "text": f"transcript {index}",
                "gender": "self-reported",
                "age_group": "adult",
                "ethnicity": "self-reported",
                "last_name": "redacted-in-test",
                "region": "self-reported",
                "emotion": "neutral",
                "recording_type": "prompted_text",
                "timestamp": "2026-01-01T00:00:00Z",
            }
            path = metadata_root / f"{record_id}.json"
            self.write_json(path, record)
            records[record_id] = path

        siblings = [
            {
                "rfilename": ".gitattributes",
                "size": 10,
                "blobId": "0" * 40,
            },
            {
                "rfilename": "README.md",
                "size": readme.stat().st_size,
                "blobId": audit_script.git_blob_sha1(readme),
            },
        ]
        for index, (record_id, path) in enumerate(records.items(), 1):
            siblings.append(
                {
                    "rfilename": f"audio/{record_id}.wav",
                    "size": 100,
                    "blobId": str(index) * 40,
                    "lfs": {"sha256": str(index) * 64},
                }
            )
            siblings.append(
                {
                    "rfilename": f"metadata_entries/{record_id}.json",
                    "size": path.stat().st_size,
                    "blobId": audit_script.git_blob_sha1(path),
                }
            )
        discovery = root / "discovery.jsonl"
        discovery.write_text(
            json.dumps(
                {
                    "repo_id": repo_id,
                    "revision": revision,
                    "repository_files": len(siblings),
                    "repository_bytes": sum(row["size"] for row in siblings),
                    "declared_license": None,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        repository_info = root / "repository_info.json"
        self.write_json(
            repository_info,
            {
                "id": repo_id,
                "sha": revision,
                "private": False,
                "gated": False,
                "tags": ["format:json"],
                "cardData": None,
                "siblings": siblings,
            },
        )
        readme_summary = root / "readme_summary.json"
        self.write_summary(readme_summary, readme, repo_id, revision, "README.md")
        for record_id, path in records.items():
            self.write_summary(
                root / f"metadata_{record_id}_summary.json",
                path,
                repo_id,
                revision,
                f"metadata_entries/{record_id}.json",
            )
        return {
            "discovery": discovery,
            "repository_info": repository_info,
            "source_card": readme,
            "source_card_summary": readme_summary,
            "metadata_root": metadata_root,
            "metadata_summary_root": root,
        }

    def run_audit(self, root: Path, inputs: dict[str, Path]):
        return audit_script.audit(
            inputs["discovery"],
            inputs["repository_info"],
            inputs["source_card_summary"],
            inputs["source_card"],
            inputs["metadata_root"],
            inputs["metadata_summary_root"],
            "owner/community",
            "a" * 40,
            2,
            root / "audit.json",
        )

    def refresh_metadata(self, inputs: dict[str, Path], record_id: str) -> None:
        path = inputs["metadata_root"] / f"{record_id}.json"
        info = json.loads(inputs["repository_info"].read_text(encoding="utf-8"))
        sibling = next(
            row
            for row in info["siblings"]
            if row["rfilename"] == f"metadata_entries/{record_id}.json"
        )
        sibling["size"] = path.stat().st_size
        sibling["blobId"] = audit_script.git_blob_sha1(path)
        self.write_json(inputs["repository_info"], info)
        discovery = json.loads(inputs["discovery"].read_text(encoding="utf-8"))
        discovery["repository_bytes"] = sum(row["size"] for row in info["siblings"])
        inputs["discovery"].write_text(json.dumps(discovery) + "\n", encoding="utf-8")
        self.write_summary(
            inputs["metadata_summary_root"] / f"metadata_{record_id}_summary.json",
            path,
            "owner/community",
            "a" * 40,
            f"metadata_entries/{record_id}.json",
        )

    def test_query_mapping_is_verified_but_rights_are_blocked(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(result["metadata_rows"], 2)
        self.assertEqual(result["metadata_audio_mapping_status"], "verified_exact_one_to_one")
        self.assertEqual(result["metadata_contributor_rights_field_rows"], 0)
        self.assertEqual(result["metadata_sensitive_profile_rows"], 2)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_metadata_audio_mapping_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            path = inputs["metadata_root"] / "record-1.json"
            record = json.loads(path.read_text(encoding="utf-8"))
            record["hf_audio_path"] = "audio/missing.wav"
            self.write_json(path, record)
            self.refresh_metadata(inputs, "record-1")
            with self.assertRaisesRegex(ValueError, "audio path does not match record ID"):
                self.run_audit(root, inputs)

    def test_unreviewed_consent_field_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            path = inputs["metadata_root"] / "record-0.json"
            record = json.loads(path.read_text(encoding="utf-8"))
            record["consent"] = True
            self.write_json(path, record)
            self.refresh_metadata(inputs, "record-0")
            with self.assertRaisesRegex(ValueError, "contributor-rights fields"):
                self.run_audit(root, inputs)

    def test_versioned_license_claim_requires_separate_audit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            readme = inputs["source_card"]
            readme.write_text(
                readme.read_text(encoding="utf-8").replace("Apache\n", "Apache-2.0\n"),
                encoding="utf-8",
            )
            info = json.loads(inputs["repository_info"].read_text(encoding="utf-8"))
            sibling = next(row for row in info["siblings"] if row["rfilename"] == "README.md")
            sibling["size"] = readme.stat().st_size
            sibling["blobId"] = audit_script.git_blob_sha1(readme)
            self.write_json(inputs["repository_info"], info)
            discovery = json.loads(inputs["discovery"].read_text(encoding="utf-8"))
            discovery["repository_bytes"] = sum(row["size"] for row in info["siblings"])
            inputs["discovery"].write_text(json.dumps(discovery) + "\n", encoding="utf-8")
            self.write_summary(
                inputs["source_card_summary"],
                readme,
                "owner/community",
                "a" * 40,
                "README.md",
            )
            with self.assertRaisesRegex(ValueError, "expected unversioned Apache claim"):
                self.run_audit(root, inputs)


if __name__ == "__main__":
    unittest.main()
