from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "build_google_fleurs_manifest.py"
SPEC = importlib.util.spec_from_file_location("build_google_fleurs_manifest", SCRIPT)
builder = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(builder)


def git_blob(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()


class GoogleFleursManifestTests(unittest.TestCase):
    def make_fixture(self, root: Path):
        revision = "a" * 40
        metadata = {}
        for index, split in enumerate(("dev", "test", "train"), 1):
            raw_text = f'Raw "text" {index}' if index == 1 else f"Raw text {index}"
            data = (
                f"{index}\t{index:04d}.wav\t{raw_text}\ttext {index}\t"
                f"t e x t\t{16000 * index}\t{'FEMALE' if index == 1 else 'MALE'}\n"
            ).encode("utf-8")
            path = root / f"{split}.tsv"
            path.write_bytes(data)
            metadata[split] = (path, data)

        inventory = {
            "status": "verified",
            "repo_id": "google/fleurs",
            "config": "ne_np",
            "requested_revision": revision,
            "resolved_revision": revision,
            "license_tags": ["cc-by-4.0"],
            "collections": {
                "raw_metadata": [
                    {
                        "path": f"data/ne_np/{split}.tsv",
                        "size": len(data),
                        "blob_id": git_blob(data),
                        "lfs_sha256": None,
                    }
                    for split, (_, data) in metadata.items()
                ],
                "raw_audio": [
                    {
                        "path": f"data/ne_np/audio/{split}.tar.gz",
                        "size": 100,
                        "blob_id": "b" * 40,
                        "lfs_sha256": str(index) * 64,
                    }
                    for index, split in enumerate(metadata, 1)
                ],
            },
        }
        inventory_path = root / "inventory.json"
        inventory_path.write_text(json.dumps(inventory), encoding="utf-8")

        retrieval_path = root / "retrieval.jsonl"
        with retrieval_path.open("w", encoding="utf-8") as output:
            for split, (path, data) in metadata.items():
                output.write(
                    json.dumps(
                        {
                            "source_path": f"data/ne_np/{split}.tsv",
                            "local_path": str(path),
                            "bytes": len(data),
                            "sha256": hashlib.sha256(data).hexdigest(),
                            "git_blob_sha1": git_blob(data),
                            "status": "verified",
                            "repo_id": "google/fleurs",
                            "revision": revision,
                            "config": "ne_np",
                            "retrieval_id": (
                                f"hf:google/fleurs@{revision}:data/ne_np/{split}.tsv"
                            ),
                        }
                    )
                    + "\n"
                )

        dataset_script = root / "fleurs.py"
        dataset_script.write_text(
            "def schema(datasets):\n"
            "    return datasets.Audio(sampling_rate=16_000)\n",
            encoding="utf-8",
        )
        return inventory_path, retrieval_path, dataset_script, metadata

    def test_builds_metadata_only_rows_without_inventing_speakers(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inventory, retrieval, script, _ = self.make_fixture(root)
            manifest = root / "manifest.jsonl"
            summary_path = root / "summary.json"
            summary = builder.build(
                inventory,
                retrieval,
                script,
                "fleurs.py",
                builder.git_blob_sha1(script),
                manifest,
                summary_path,
            )
            rows = [json.loads(line) for line in manifest.read_text().splitlines()]

        self.assertEqual(summary["rows"], 3)
        self.assertEqual(summary["metadata_hours"], 0.001667)
        self.assertEqual(summary["unresolved_audio_rows"], 3)
        self.assertEqual(summary["verified_individual_speakers"], 0)
        self.assertEqual(rows[0]["sample_rate"], 16000)
        self.assertIsNone(rows[0]["speaker_global_id"])
        self.assertFalse(rows[0]["audio_available"])
        self.assertFalse(rows[0]["final_accepted"])
        self.assertEqual(rows[0]["counted_hours"], 0.0)

    def test_tampered_retrieved_metadata_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inventory, retrieval, script, metadata = self.make_fixture(root)
            metadata["train"][0].write_text("tampered", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "metadata size mismatch"):
                builder.build(
                    inventory,
                    retrieval,
                    script,
                    "fleurs.py",
                    builder.git_blob_sha1(script),
                    root / "manifest.jsonl",
                    root / "summary.json",
                )

    def test_loader_blob_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inventory, retrieval, script, _ = self.make_fixture(root)
            with self.assertRaisesRegex(ValueError, "dataset loader Git blob mismatch"):
                builder.build(
                    inventory,
                    retrieval,
                    script,
                    "fleurs.py",
                    "0" * 40,
                    root / "manifest.jsonl",
                    root / "summary.json",
                )

    def test_loader_requires_one_constant_sample_rate(self):
        with tempfile.TemporaryDirectory() as temporary:
            script = Path(temporary) / "fleurs.py"
            script.write_text("value = 1\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "expected one positive"):
                builder.extract_audio_sample_rate(script)


if __name__ == "__main__":
    unittest.main()
