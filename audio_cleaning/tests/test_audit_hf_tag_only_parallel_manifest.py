from __future__ import annotations

import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_tag_only_parallel_manifest.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_tag_only_parallel_manifest", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


class HfTagOnlyParallelManifestTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> None:
        path.write_text(json.dumps(value), encoding="utf-8")

    def write_inputs(self, root: Path) -> dict[str, Path]:
        repo_id = "owner/repo"
        revision = "a" * 40
        readme = root / "README.md"
        readme.write_text("---\nlanguage:\n- ne\ntags:\n- roman\n---\n", encoding="utf-8")
        dataset = root / "dataset.csv"
        with dataset.open("w", encoding="utf-8", newline="") as destination:
            writer = csv.writer(destination, lineterminator="\n")
            writer.writerow(["audio", "transcription"])
            writer.writerow(["Repo/clips/a.wav", "mero nam sita ho"])
            writer.writerow(["Repo/clips/b.wav", "ma ghar janxu"])
        audio_paths = root / "audio_paths"
        audio_paths.write_text(
            "id-a Repo/clips/a.wav\nid-b Repo/clips/b.wav\n", encoding="utf-8"
        )
        text = root / "text"
        text.write_text("id-a mero nam sita ho\nid-b ma ghar janxu\n", encoding="utf-8")

        siblings = [
            {"rfilename": ".gitattributes", "size": 10},
            {"rfilename": "README.md", "size": readme.stat().st_size},
            {"rfilename": "dataset.csv", "size": dataset.stat().st_size},
            {"rfilename": "audio_paths", "size": audio_paths.stat().st_size},
            {"rfilename": "text", "size": text.stat().st_size},
            {
                "rfilename": "clips/a.wav",
                "size": 100,
                "lfs": {"sha256": "1" * 64},
            },
            {
                "rfilename": "clips/b.wav",
                "size": 100,
                "lfs": {"sha256": "2" * 64},
            },
            {
                "rfilename": "clips/orphan.wav",
                "size": 100,
                "lfs": {"sha256": "3" * 64},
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
        self.write_json(
            repository_info,
            {
                "id": repo_id,
                "sha": revision,
                "private": False,
                "gated": False,
                "tags": ["format:audiofolder"],
                "cardData": {"language": ["ne"]},
                "siblings": siblings,
            },
        )

        inputs = {
            "discovery": discovery,
            "repository_info": repository_info,
            "source_card": readme,
            "dataset": dataset,
            "audio_paths": audio_paths,
            "text": text,
        }
        for name, source_path in (
            ("source_card", "README.md"),
            ("dataset", "dataset.csv"),
            ("audio_paths", "audio_paths"),
            ("text", "text"),
        ):
            summary = root / f"{name}_summary.json"
            self.write_summary(summary, inputs[name], repo_id, revision, source_path)
            inputs[f"{name}_summary"] = summary
        return inputs

    def write_summary(
        self, summary: Path, payload: Path, repo_id: str, revision: str, source_path: str
    ) -> None:
        self.write_json(
            summary,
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

    def refresh_summary(self, inputs: dict[str, Path], name: str, source_path: str) -> None:
        self.write_summary(inputs[f"{name}_summary"], inputs[name], "owner/repo", "a" * 40, source_path)

    def run_audit(self, root: Path, inputs: dict[str, Path]):
        return audit_script.audit(
            inputs["discovery"],
            inputs["repository_info"],
            inputs["source_card_summary"],
            inputs["source_card"],
            inputs["dataset_summary"],
            inputs["dataset"],
            inputs["audio_paths_summary"],
            inputs["audio_paths"],
            inputs["text_summary"],
            inputs["text"],
            "owner/repo",
            "a" * 40,
            "Repo/",
            3,
            2,
            1,
            root / "audit.json",
        )

    def test_partial_manifest_is_queryable_but_zero_hour(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = self.run_audit(root, self.write_inputs(root))
        self.assertEqual(result["manifest_rows"], 2)
        self.assertEqual(result["manifest_unreferenced_audio_count"], 1)
        self.assertEqual(result["manifest_three_way_alignment_status"], "verified_exact_ordered_mapping")
        self.assertEqual(result["final_accepted_hours"], 0.0)
        self.assertFalse(result["payload_audio_retrieved"])

    def test_parallel_text_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            inputs["text"].write_text(
                "id-a mero nam sita ho\nid-b badaleko path\n", encoding="utf-8"
            )
            self.refresh_summary(inputs, "text", "text")
            with self.assertRaisesRegex(ValueError, "manifests do not align"):
                self.run_audit(root, inputs)

    def test_reference_absent_from_inventory_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            inputs["dataset"].write_text(
                "audio,transcription\nRepo/clips/a.wav,mero nam sita ho\n"
                "Repo/clips/missing.wav,ma ghar janxu\n",
                encoding="utf-8",
            )
            inputs["audio_paths"].write_text(
                "id-a Repo/clips/a.wav\nid-b Repo/clips/missing.wav\n", encoding="utf-8"
            )
            self.refresh_summary(inputs, "dataset", "dataset.csv")
            self.refresh_summary(inputs, "audio_paths", "audio_paths")
            with self.assertRaisesRegex(ValueError, "absent from repository inventory"):
                self.run_audit(root, inputs)

    def test_source_card_provenance_body_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = self.write_inputs(root)
            inputs["source_card"].write_text(
                "---\nlanguage:\n- ne\n---\nUnverified recording claim.\n", encoding="utf-8"
            )
            self.refresh_summary(inputs, "source_card", "README.md")
            with self.assertRaisesRegex(ValueError, "nonempty provenance body"):
                self.run_audit(root, inputs)


if __name__ == "__main__":
    unittest.main()
