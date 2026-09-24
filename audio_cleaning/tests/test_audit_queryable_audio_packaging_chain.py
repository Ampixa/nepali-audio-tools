from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


source_builder = load_script("build_queryable_audio_source_map")
stager = load_script("stage_queryable_audio_objects")
ledger_builder = load_script("build_queryable_audio_object_ledger")
object_auditor = load_script("audit_queryable_audio_objects")
chain_auditor = load_script("audit_queryable_audio_packaging_chain")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class QueryableAudioPackagingChainAuditorTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> None:
        path.write_text(
            json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    def build_chain(self, root: Path, final: bool = True):
        content = b"audio"
        source_root = root / "source"
        source_audio = source_root / "speaker" / "segment-1.wav"
        source_audio.parent.mkdir(parents=True)
        source_audio.write_bytes(content)

        segments = root / "segments.parquet"
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {
                        "id": "segment-1",
                        "final_accepted": final,
                        "audio_resolved_ref": "accepted:segment-1",
                        "retrieval_id": "retrieval:segment-1",
                        "audio_fingerprint": "pcm-sha256:segment-1",
                        "sample_rate": 16000,
                        "channels": 1,
                        "quality_cleanliness": "clean",
                    }
                ]
            ),
            segments,
        )
        quality_ledger = root / "quality.jsonl"
        quality_ledger.write_text(
            json.dumps(
                {
                    "id": "segment-1",
                    "resolved_audio_path": str(source_audio.resolve()),
                    "audio_sha256": hashlib.sha256(content).hexdigest(),
                    "audio_bytes": len(content),
                    "quality_policy_version": "tts_final_quality_v1",
                    "quality_cleanliness": "clean",
                    "quality_pass": True,
                    "sample_rate": 16000,
                    "channels": 1,
                },
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )

        source_output = root / "source-output"
        source_map = source_output / "source-map.jsonl"
        source_map_summary = source_output / "summary.json"
        source_builder.build(
            segments,
            sha256_file(segments),
            quality_ledger,
            sha256_file(quality_ledger),
            source_root,
            source_map,
            source_map_summary,
            batch_size=1,
            commit_interval=1,
        )

        package = root / "package"
        stager.stage(
            segments,
            sha256_file(segments),
            source_map,
            sha256_file(source_map),
            source_root,
            package,
            batch_size=1,
            commit_interval=1,
        )
        stager_summary = package / "summary.json"
        object_map = package / "final_audio_object_map.jsonl"

        ledger_output = root / "ledger-output"
        object_ledger = ledger_output / "objects.jsonl"
        object_ledger_summary = ledger_output / "summary.json"
        ledger_builder.build(
            segments,
            sha256_file(segments),
            object_map,
            sha256_file(object_map),
            package / "audio",
            object_ledger,
            object_ledger_summary,
            batch_size=1,
            commit_interval=1,
        )
        object_audit = root / "object-audit.json"
        self.write_json(
            object_audit,
            object_auditor.audit(
                segments,
                object_ledger,
                package / "audio",
                expected_segments_sha256=sha256_file(segments),
                expected_ledger_sha256=sha256_file(object_ledger),
                batch_size=1,
            ),
        )

        paths = {
            "segments": segments,
            "quality_ledger": quality_ledger,
            "source_map_summary": source_map_summary,
            "source_map": source_map,
            "stager_summary": stager_summary,
            "object_map": object_map,
            "object_ledger_summary": object_ledger_summary,
            "object_ledger": object_ledger,
            "object_audit": object_audit,
            "source_map_builder_source": SCRIPTS
            / "build_queryable_audio_source_map.py",
            "stager_source": SCRIPTS / "stage_queryable_audio_objects.py",
            "object_ledger_builder_source": SCRIPTS
            / "build_queryable_audio_object_ledger.py",
            "object_auditor_source": SCRIPTS / "audit_queryable_audio_objects.py",
        }
        args = {}
        for name, path in paths.items():
            args[f"{name}_path"] = path
            args[f"{name}_sha256"] = sha256_file(path)
        return args, paths

    def test_valid_full_chain_passes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            args, paths = self.build_chain(Path(temp_dir))
            report = chain_auditor.audit(**args)

        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["final_rows"], 1)
        self.assertEqual(report["unique_objects"], 1)
        self.assertEqual(report["unique_object_bytes"], 5)
        self.assertEqual(report["final_accepted_hours"], 0.0)
        self.assertTrue(report["ready_for_counting_receipt"])
        self.assertEqual(
            report["evidence"]["object_audit"]["path"],
            str(paths["object_audit"].resolve()),
        )

    def test_changed_artifacts_fail_their_pinned_hashes(self):
        for name in ("quality_ledger", "source_map", "object_map", "object_ledger"):
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as temp_dir:
                    args, paths = self.build_chain(Path(temp_dir))
                    paths[name].chmod(0o644)
                    with paths[name].open("ab") as handle:
                        handle.write(b"changed")
                    with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
                        chain_auditor.audit(**args)

    def test_resigned_summary_cannot_substitute_an_upstream_hash(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            args, paths = self.build_chain(Path(temp_dir))
            summary = json.loads(paths["stager_summary"].read_text(encoding="utf-8"))
            summary["source_map_sha256"] = "0" * 64
            paths["stager_summary"].chmod(0o644)
            self.write_json(paths["stager_summary"], summary)
            args["stager_summary_sha256"] = sha256_file(paths["stager_summary"])
            with self.assertRaisesRegex(ValueError, "stager source map hash"):
                chain_auditor.audit(**args)

    def test_substituted_producer_source_path_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            args, paths = self.build_chain(Path(temp_dir))
            substitute = Path(temp_dir) / "substitute-stager.py"
            shutil.copyfile(paths["stager_source"], substitute)
            args["stager_source_path"] = substitute
            args["stager_source_sha256"] = sha256_file(substitute)
            with self.assertRaisesRegex(ValueError, "stager source mismatch"):
                chain_auditor.audit(**args)

    def test_cross_stage_object_count_and_byte_mismatches_fail(self):
        cases = (
            ("unique_ledger_objects", 2, "object audit unique objects"),
            ("content_hash_verified_bytes", 6, "object audit verified bytes"),
        )
        for field, value, error in cases:
            with self.subTest(field=field):
                with tempfile.TemporaryDirectory() as temp_dir:
                    args, paths = self.build_chain(Path(temp_dir))
                    report = json.loads(
                        paths["object_audit"].read_text(encoding="utf-8")
                    )
                    report[field] = value
                    if field == "unique_ledger_objects":
                        report["content_hash_verified_objects"] = value
                    self.write_json(paths["object_audit"], report)
                    args["object_audit_sha256"] = sha256_file(paths["object_audit"])
                    with self.assertRaisesRegex(ValueError, error):
                        chain_auditor.audit(**args)

    def test_incomplete_object_hash_audit_fails(self):
        cases = (
            ("content_hash_verification_requested", False, "hash verification"),
            ("content_hash_verification_requested", 1, "JSON boolean true"),
            ("issue_count", False, "nonnegative integer"),
            ("issue_counts", [], "empty JSON object"),
        )
        for field, value, error in cases:
            with self.subTest(field=field, value=value):
                with tempfile.TemporaryDirectory() as temp_dir:
                    args, paths = self.build_chain(Path(temp_dir))
                    report = json.loads(
                        paths["object_audit"].read_text(encoding="utf-8")
                    )
                    report[field] = value
                    self.write_json(paths["object_audit"], report)
                    args["object_audit_sha256"] = sha256_file(paths["object_audit"])
                    with self.assertRaisesRegex(ValueError, error):
                        chain_auditor.audit(**args)

    def test_unsafe_stager_relative_path_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            args, paths = self.build_chain(Path(temp_dir))
            summary = json.loads(paths["stager_summary"].read_text(encoding="utf-8"))
            summary["object_map_relative"] = "../object-map.jsonl"
            paths["stager_summary"].chmod(0o644)
            self.write_json(paths["stager_summary"], summary)
            args["stager_summary_sha256"] = sha256_file(paths["stager_summary"])
            with self.assertRaisesRegex(ValueError, "canonical safe relative path"):
                chain_auditor.audit(**args)

    def test_zero_final_row_chain_passes_and_counts_no_hours(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            args, _ = self.build_chain(Path(temp_dir), final=False)
            report = chain_auditor.audit(**args)

        self.assertEqual(report["final_rows"], 0)
        self.assertEqual(report["unique_objects"], 0)
        self.assertEqual(report["content_hash_verified_objects"], 0)
        self.assertEqual(report["counted_hours"], 0.0)


if __name__ == "__main__":
    unittest.main()
