from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


SCRIPT = (
    Path(__file__).parents[1]
    / "scripts"
    / "audit_hf_cardless_sharded_reference_manifest.py"
)
SPEC = importlib.util.spec_from_file_location(
    "audit_hf_cardless_sharded_reference_manifest", SCRIPT
)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


class HfCardlessShardedReferenceManifestTests(unittest.TestCase):
    def write_inputs(self, root: Path) -> dict[str, object]:
        revision = "a" * 40
        repo_id = "owner/repo"
        shard_rows = [
            [
                ("/content/tmpabc/000000.wav", "नेपाली वाक्य एक", "description a"),
                ("/content/tmpabc/000001.wav", "नेपाली वाक्य दुई", "description b"),
            ],
            [("/content/tmpdef/000000.wav", "नेपाली वाक्य तीन", "description a")],
        ]
        parquet_paths = []
        summaries = []
        siblings = [{"rfilename": ".gitattributes", "size": 10, "blobId": "1" * 40}]
        for index, values in enumerate(shard_rows):
            source_path = f"data/train/data_{index:05d}.parquet"
            parquet = root / f"data_{index:05d}.parquet"
            audio_type = pa.struct(
                [pa.field("bytes", pa.binary()), pa.field("path", pa.string())]
            )
            table = pa.table(
                {
                    "audio": pa.array(
                        [{"bytes": None, "path": row[0]} for row in values],
                        type=audio_type,
                    ),
                    "text": [row[1] for row in values],
                    "text_description": [row[2] for row in values],
                }
            )
            table = table.replace_schema_metadata(
                {
                    b"huggingface": json.dumps(
                        {
                            "info": {
                                "features": {
                                    "audio": {"sampling_rate": 16000, "_type": "Audio"}
                                }
                            }
                        }
                    ).encode("utf-8")
                }
            )
            pq.write_table(table, parquet)
            parquet_sha256 = audit_script.sha256_file(parquet)
            siblings.append(
                {
                    "rfilename": source_path,
                    "size": parquet.stat().st_size,
                    "blobId": str(index + 2) * 40,
                    "lfs": {"sha256": parquet_sha256},
                }
            )
            summary = root / f"summary_{index}.json"
            summary.write_text(
                json.dumps(
                    {
                        "status": "verified_revision_bound_retrieval",
                        "repo_id": repo_id,
                        "revision": revision,
                        "source_path": source_path,
                        "credential_mode": "public_unauthenticated",
                        "credential_value_recorded": False,
                        "bytes": parquet.stat().st_size,
                        "sha256": parquet_sha256,
                        "response_headers": {"etag": f'"{parquet_sha256}"'},
                    }
                ),
                encoding="utf-8",
            )
            parquet_paths.append(parquet)
            summaries.append(summary)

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
                    "tags": ["format:parquet"],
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
                    "source_path": "README.md",
                    "error": "HTTPError: HTTP Error 404: Not Found",
                    "credential_mode": "public_unauthenticated",
                    "credential_value_recorded": False,
                }
            ),
            encoding="utf-8",
        )
        canonical = root / "line_index.tsv"
        canonical.write_text(
            "id1\tनेपाली वाक्य एक\nid2\tनेपाली वाक्य दुई\nid3\tनेपाली वाक्य तीन\n",
            encoding="utf-8",
        )
        return {
            "discovery": discovery,
            "repository_info": repository_info,
            "readme_job": readme_job,
            "summaries": summaries,
            "parquets": parquet_paths,
            "canonical": canonical,
        }

    def run_audit(self, root: Path, inputs: dict[str, object]):
        return audit_script.audit(
            inputs["discovery"],
            inputs["repository_info"],
            inputs["readme_job"],
            inputs["summaries"],
            inputs["parquets"],
            inputs["canonical"],
            "owner/repo",
            "a" * 40,
            2,
            3,
            2,
            root / "audit.json",
        )

    def update_parquet_hashes(
        self, inputs: dict[str, object], shard_index: int
    ) -> None:
        parquet = inputs["parquets"][shard_index]
        digest = audit_script.sha256_file(parquet)
        repository = json.loads(inputs["repository_info"].read_text(encoding="utf-8"))
        repository["siblings"][shard_index + 1]["size"] = parquet.stat().st_size
        repository["siblings"][shard_index + 1]["lfs"]["sha256"] = digest
        inputs["repository_info"].write_text(json.dumps(repository), encoding="utf-8")
        discovery = json.loads(inputs["discovery"].read_text(encoding="utf-8"))
        discovery["repository_bytes"] = sum(row["size"] for row in repository["siblings"])
        inputs["discovery"].write_text(json.dumps(discovery) + "\n", encoding="utf-8")
        summary = json.loads(inputs["summaries"][shard_index].read_text(encoding="utf-8"))
        summary["bytes"] = parquet.stat().st_size
        summary["sha256"] = digest
        inputs["summaries"][shard_index].write_text(json.dumps(summary), encoding="utf-8")

    def test_exact_reference_manifest_is_nonadditive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(
            result["status"],
            "verified_exact_openslr43_text_mirror_no_audio_nonadditive",
        )
        self.assertEqual(result["manifest_rows"], 3)
        self.assertEqual(result["manifest_embedded_audio_rows"], 0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_embedded_audio_bytes_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            parquet = inputs["parquets"][0]
            table = pq.read_table(parquet)
            audio_type = table.schema.field("audio").type
            table = table.set_column(
                0,
                "audio",
                pa.array(
                    [
                        {"bytes": b"RIFF", "path": "/content/tmpabc/000000.wav"},
                        {"bytes": None, "path": "/content/tmpabc/000001.wav"},
                    ],
                    type=audio_type,
                ),
            )
            pq.write_table(table, parquet)
            self.update_parquet_hashes(inputs, 0)
            with self.assertRaisesRegex(ValueError, "unexpectedly embeds audio bytes"):
                self.run_audit(root, inputs)

    def test_canonical_text_sequence_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            inputs["canonical"].write_text(
                "id1\tनेपाली वाक्य एक\nid2\tफरक वाक्य\nid3\tनेपाली वाक्य तीन\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "does not match canonical"):
                self.run_audit(root, inputs)

    def test_nontransient_audio_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            parquet = inputs["parquets"][1]
            table = pq.read_table(parquet)
            audio_type = table.schema.field("audio").type
            table = table.set_column(
                0,
                "audio",
                pa.array(
                    [{"bytes": None, "path": "audio/nep_0001.wav"}],
                    type=audio_type,
                ),
            )
            pq.write_table(table, parquet)
            self.update_parquet_hashes(inputs, 1)
            with self.assertRaisesRegex(ValueError, "is not transient"):
                self.run_audit(root, inputs)


if __name__ == "__main__":
    unittest.main()
