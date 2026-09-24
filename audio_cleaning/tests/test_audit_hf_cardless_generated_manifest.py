from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_cardless_generated_manifest.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_cardless_generated_manifest", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


class HfCardlessGeneratedManifestTests(unittest.TestCase):
    def write_inputs(self, root: Path) -> dict[str, Path]:
        revision = "a" * 40
        repo_id = "owner/repo"
        manifest = root / "tts.jsonl"
        rows = [
            {
                "text": "prompt one",
                "category": "test",
                "language": "nepali",
                "audio": "generated_audio/audio_0001.wav",
            },
            {
                "text": "prompt two",
                "category": "test",
                "language": "english",
                "audio": "generated_audio/audio_0002.wav",
            },
        ]
        manifest.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        siblings = [
            {"rfilename": ".gitattributes", "size": 10, "blobId": "1" * 40},
            {
                "rfilename": "tts.jsonl",
                "size": manifest.stat().st_size,
                "blobId": "2" * 40,
            },
            {
                "rfilename": "generated_audio/audio_0001.wav",
                "size": 100,
                "blobId": "3" * 40,
                "lfs": {"sha256": "4" * 64},
            },
            {
                "rfilename": "generated_audio/audio_0002.wav",
                "size": 200,
                "blobId": "5" * 40,
                "lfs": {"sha256": "6" * 64},
            },
        ]
        repository_bytes = sum(row["size"] for row in siblings)
        discovery = root / "discovery.jsonl"
        discovery.write_text(
            json.dumps(
                {
                    "repo_id": repo_id,
                    "revision": revision,
                    "repository_files": len(siblings),
                    "repository_bytes": repository_bytes,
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
        retrieval = root / "retrieval.json"
        retrieval.write_text(
            json.dumps(
                {
                    "status": "verified_revision_bound_retrieval",
                    "repo_id": repo_id,
                    "revision": revision,
                    "source_path": "tts.jsonl",
                    "credential_mode": "public_unauthenticated",
                    "credential_value_recorded": False,
                    "bytes": manifest.stat().st_size,
                    "sha256": audit_script.sha256_file(manifest),
                    "response_headers": {
                        "x_repo_commit": revision,
                        "etag": '"' + "2" * 40 + '"',
                    },
                }
            ),
            encoding="utf-8",
        )
        return {
            "discovery": discovery,
            "repository_info": repository_info,
            "retrieval": retrieval,
            "manifest": manifest,
        }

    def run_audit(self, root: Path, inputs: dict[str, Path]):
        return audit_script.audit(
            inputs["discovery"],
            inputs["repository_info"],
            inputs["retrieval"],
            inputs["manifest"],
            "owner/repo",
            "a" * 40,
            2,
            2,
            root / "audit.json",
        )

    def test_generated_manifest_is_excluded_at_zero_hours(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(result["status"], "verified_manifest_declared_generated_audio_excluded")
        self.assertEqual(result["manifest_rows"], 2)
        self.assertEqual(result["manifest_language_counts"], {"english": 1, "nepali": 1})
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
            rows = audit_script.load_jsonl(inputs["manifest"])
            rows[0]["audio"] = "generated_audio/missing.wav"
            inputs["manifest"].write_text(
                "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
            )
            retrieval = json.loads(inputs["retrieval"].read_text(encoding="utf-8"))
            retrieval["bytes"] = inputs["manifest"].stat().st_size
            retrieval["sha256"] = audit_script.sha256_file(inputs["manifest"])
            inputs["retrieval"].write_text(json.dumps(retrieval), encoding="utf-8")
            info = json.loads(inputs["repository_info"].read_text(encoding="utf-8"))
            info["siblings"][1]["size"] = inputs["manifest"].stat().st_size
            discovery = audit_script.load_jsonl(inputs["discovery"])[0]
            discovery["repository_bytes"] = sum(row["size"] for row in info["siblings"])
            inputs["repository_info"].write_text(json.dumps(info), encoding="utf-8")
            inputs["discovery"].write_text(json.dumps(discovery) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "references do not match"):
                self.run_audit(root, inputs)

    def test_audio_outside_generated_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            rows = audit_script.load_jsonl(inputs["manifest"])
            rows[0]["audio"] = "recorded_audio/audio_0001.wav"
            inputs["manifest"].write_text(
                "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
            )
            info = json.loads(inputs["repository_info"].read_text(encoding="utf-8"))
            info["siblings"][2]["rfilename"] = "recorded_audio/audio_0001.wav"
            info["siblings"][1]["size"] = inputs["manifest"].stat().st_size
            inputs["repository_info"].write_text(json.dumps(info), encoding="utf-8")
            discovery = audit_script.load_jsonl(inputs["discovery"])[0]
            discovery["repository_bytes"] = sum(row["size"] for row in info["siblings"])
            inputs["discovery"].write_text(json.dumps(discovery) + "\n", encoding="utf-8")
            retrieval = json.loads(inputs["retrieval"].read_text(encoding="utf-8"))
            retrieval["bytes"] = inputs["manifest"].stat().st_size
            retrieval["sha256"] = audit_script.sha256_file(inputs["manifest"])
            inputs["retrieval"].write_text(json.dumps(retrieval), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "outside generated_audio"):
                self.run_audit(root, inputs)


if __name__ == "__main__":
    unittest.main()
