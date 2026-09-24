from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_cardless_parquet_manifest.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_cardless_parquet_manifest", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


class HfCardlessParquetManifestTests(unittest.TestCase):
    def write_inputs(self, root: Path) -> dict[str, Path]:
        revision = "a" * 40
        repo_id = "owner/repo"
        manifest = root / "metadata_with_paths.parquet"
        pq.write_table(
            pa.table(
                {
                    "audio_id": ["Voice1", "Voice2"],
                    "sentence": ["नेपाली वाक्य एक", "नेपाली वाक्य दुई"],
                    "audio_path": ["wavs/Voice1.wav", "wavs/Voice2.wav"],
                }
            ),
            manifest,
        )
        manifest_sha256 = audit_script.sha256_file(manifest)
        siblings = [
            {"rfilename": ".gitattributes", "size": 10, "blobId": "1" * 40},
            {
                "rfilename": "metadata_with_paths.parquet",
                "size": manifest.stat().st_size,
                "blobId": "2" * 40,
                "lfs": {"sha256": manifest_sha256},
            },
            {
                "rfilename": "wavs/Voice1.wav",
                "size": 100,
                "blobId": "3" * 40,
                "lfs": {"sha256": "4" * 64},
            },
            {
                "rfilename": "wavs/Voice2.wav",
                "size": 200,
                "blobId": "5" * 40,
                "lfs": {"sha256": "6" * 64},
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
                }
            )
            + "\n",
            encoding="utf-8",
        )
        repository_info = root / "repository_info.json"
        repository_info.write_text(
            json.dumps(
                {
                    "sha": revision,
                    "private": False,
                    "gated": False,
                    "tags": ["format:audiofolder"],
                    "siblings": siblings,
                }
            ),
            encoding="utf-8",
        )
        readme_job = root / "readme_job.json"
        readme_job.write_text(
            json.dumps(
                {
                    "status": "failed",
                    "repo_id": repo_id,
                    "revision": revision,
                    "error": "HTTPError: HTTP Error 404: Not Found",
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
                    "source_path": "metadata_with_paths.parquet",
                    "credential_mode": "public_unauthenticated",
                    "credential_value_recorded": False,
                    "bytes": manifest.stat().st_size,
                    "sha256": manifest_sha256,
                    "response_headers": {"etag": '"' + "7" * 64 + '"'},
                }
            ),
            encoding="utf-8",
        )
        return {
            "discovery": discovery,
            "repository_info": repository_info,
            "readme_job": readme_job,
            "retrieval": retrieval,
            "manifest": manifest,
        }

    def run_audit(self, root: Path, inputs: dict[str, Path]):
        return audit_script.audit(
            inputs["discovery"],
            inputs["repository_info"],
            inputs["readme_job"],
            inputs["retrieval"],
            inputs["manifest"],
            "owner/repo",
            "a" * 40,
            2,
            2,
            root / "audit.json",
        )

    def test_cardless_manifest_is_blocked_at_zero_hours(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(result["manifest_rows"], 2)
        self.assertEqual(result["manifest_devanagari_rows"], 2)
        self.assertEqual(result["final_accepted_hours"], 0.0)
        self.assertFalse(result["payload_audio_retrieved"])

    def test_repository_revision_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            info = json.loads(inputs["repository_info"].read_text(encoding="utf-8"))
            info["sha"] = "b" * 40
            inputs["repository_info"].write_text(json.dumps(info), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "metadata revision mismatch"):
                self.run_audit(root, inputs)

    def test_audio_reference_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            table = pq.read_table(inputs["manifest"])
            table = table.set_column(
                2,
                "audio_path",
                pa.array(["wavs/missing.wav", "wavs/Voice2.wav"]),
            )
            pq.write_table(table, inputs["manifest"])
            self.update_manifest_hashes(inputs)
            with self.assertRaisesRegex(ValueError, "references do not match"):
                self.run_audit(root, inputs)

    def test_schema_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            table = pq.read_table(inputs["manifest"]).rename_columns(
                ["audio_id", "text", "audio_path"]
            )
            pq.write_table(table, inputs["manifest"])
            self.update_manifest_hashes(inputs)
            with self.assertRaisesRegex(ValueError, "schema mismatch"):
                self.run_audit(root, inputs)

    def update_manifest_hashes(self, inputs: dict[str, Path]) -> None:
        manifest = inputs["manifest"]
        manifest_sha256 = audit_script.sha256_file(manifest)
        info = json.loads(inputs["repository_info"].read_text(encoding="utf-8"))
        info["siblings"][1]["size"] = manifest.stat().st_size
        info["siblings"][1]["lfs"]["sha256"] = manifest_sha256
        inputs["repository_info"].write_text(json.dumps(info), encoding="utf-8")
        discovery = json.loads(inputs["discovery"].read_text(encoding="utf-8"))
        discovery["repository_bytes"] = sum(row["size"] for row in info["siblings"])
        inputs["discovery"].write_text(json.dumps(discovery) + "\n", encoding="utf-8")
        retrieval = json.loads(inputs["retrieval"].read_text(encoding="utf-8"))
        retrieval["bytes"] = manifest.stat().st_size
        retrieval["sha256"] = manifest_sha256
        inputs["retrieval"].write_text(json.dumps(retrieval), encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
