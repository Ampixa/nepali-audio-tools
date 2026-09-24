from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_empty_repository.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_empty_repository", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


class HfEmptyRepositoryTests(unittest.TestCase):
    def write_inputs(self, root: Path) -> dict[str, Path]:
        repo_id = "owner/repo"
        revision = "a" * 40
        discovery = root / "discovery.jsonl"
        discovery.write_text(
            json.dumps(
                {
                    "repo_id": repo_id,
                    "revision": revision,
                    "repository_files": 1,
                    "repository_bytes": 2504,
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
                    "id": repo_id,
                    "sha": revision,
                    "private": False,
                    "gated": False,
                    "tags": ["region:us"],
                    "cardData": None,
                    "siblings": [
                        {
                            "rfilename": ".gitattributes",
                            "size": 2504,
                            "blobId": "1" * 40,
                            "lfs": None,
                        }
                    ],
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
                    "source_path": "README.md",
                    "error": "HTTPError: HTTP Error 404: Not Found",
                    "credential_mode": "public_unauthenticated",
                    "credential_value_recorded": False,
                }
            ),
            encoding="utf-8",
        )
        return {
            "discovery": discovery,
            "repository_info": repository_info,
            "readme_job": readme_job,
        }

    def run_audit(self, root: Path, inputs: dict[str, Path]):
        return audit_script.audit(
            inputs["discovery"],
            inputs["repository_info"],
            inputs["readme_job"],
            "owner/repo",
            "a" * 40,
            root / "audit.json",
        )

    def test_empty_repository_is_blocked_at_zero_hours(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(result["repository_only_file"], ".gitattributes")
        self.assertEqual(result["repository_audio_files"], 0)
        self.assertEqual(result["repository_manifest_files"], 0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_added_payload_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            info = json.loads(inputs["repository_info"].read_text(encoding="utf-8"))
            info["siblings"].append(
                {"rfilename": "data.parquet", "size": 100, "blobId": "2" * 40}
            )
            inputs["repository_info"].write_text(json.dumps(info), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "exactly one file"):
                self.run_audit(root, inputs)

    def test_license_tag_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            info = json.loads(inputs["repository_info"].read_text(encoding="utf-8"))
            info["tags"].append("license:apache-2.0")
            inputs["repository_info"].write_text(json.dumps(info), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unexpectedly declares a license"):
                self.run_audit(root, inputs)

    def test_successful_readme_retrieval_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            job = json.loads(inputs["readme_job"].read_text(encoding="utf-8"))
            job["status"] = "complete"
            job.pop("error")
            inputs["readme_job"].write_text(json.dumps(job), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "does not record a 404"):
                self.run_audit(root, inputs)


if __name__ == "__main__":
    unittest.main()
