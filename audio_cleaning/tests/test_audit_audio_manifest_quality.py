import importlib.util
import json
import math
import tempfile
import unittest
import wave
from argparse import Namespace
from array import array
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_audio_manifest_quality.py"
SPEC = importlib.util.spec_from_file_location("audit_audio_manifest_quality", SCRIPT)
quality = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(quality)


class AudioManifestQualityTests(unittest.TestCase):
    def write_tone(self, path: Path, sample_rate: int = 16000) -> None:
        samples = array(
            "h",
            (
                int(0.2 * 32767 * math.sin(2.0 * math.pi * 220.0 * index / sample_rate))
                for index in range(sample_rate)
            ),
        )
        with wave.open(str(path), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(sample_rate)
            output.writeframes(samples.tobytes())

    def test_audit_persists_complete_row_metrics(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            audio = root / "tone.wav"
            self.write_tone(audio)
            row = quality.audit_row(
                {"id": "one", "audio_path": audio.name, "duration": 1.0},
                1,
                root,
                16000,
                1,
                True,
            )
        self.assertEqual(row["status"], "ok")
        self.assertAlmostEqual(row["header_duration_sec"], 1.0)
        self.assertEqual(row["sample_rate"], 16000)
        self.assertEqual(row["channels"], 1)
        self.assertEqual(row["risk_flags"], [])
        self.assertEqual(len(row["audio_file_sha256"]), 64)

    def test_summary_keeps_missing_rows_and_separates_music_gate(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest = root / "manifest.jsonl"
            ledger = root / "ledger.jsonl"
            manifest.write_text(json.dumps({"id": "missing"}) + "\n", encoding="utf-8")
            row = quality.audit_row({"id": "missing"}, 1, root, 0, 0, False)
            ledger.write_text(json.dumps(row) + "\n", encoding="utf-8")
            summary = quality.summarize(ledger, manifest)
        self.assertEqual(summary["status"], "completed_with_errors")
        self.assertEqual(summary["status_counts"], {"missing_audio": 1})
        self.assertTrue(summary["coverage_complete"])
        self.assertEqual(summary["music_noise_status"], "not_computed_by_basic_signal_audit")

    def test_limited_ledger_is_partial_not_complete(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest = root / "manifest.jsonl"
            ledger = root / "ledger.jsonl"
            manifest.write_text(
                "\n".join(
                    [json.dumps({"id": "one"}), json.dumps({"id": "two"}), ""]
                ),
                encoding="utf-8",
            )
            ledger.write_text(
                json.dumps(
                    {
                        "id": "one",
                        "status": "ok",
                        "header_duration_sec": 1.0,
                        "risk_flags": [],
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            summary = quality.summarize(ledger, manifest)
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["manifest_rows"], 2)
        self.assertEqual(summary["rows"], 1)
        self.assertEqual(summary["missing_manifest_ids"], 1)
        self.assertFalse(summary["coverage_complete"])

    def write_manifest(self, root: Path, rows: list[dict]) -> Path:
        path = root / "manifest.jsonl"
        path.write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
            encoding="utf-8",
        )
        return path

    def args(self, root: Path, manifest: Path, manifest_limit: int = 0) -> Namespace:
        return Namespace(
            manifest=manifest,
            audio_root=root,
            ledger=root / "ledger.jsonl",
            summary=root / "summary.json",
            expected_sample_rate=16000,
            expected_channels=1,
            compute_file_sha256=False,
            manifest_limit=manifest_limit,
            checkpoint_every=1,
            fail_on_row_error=False,
        )

    def test_retry_validates_rows_and_preserves_ledger_hash(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.write_tone(root / "one.wav")
            manifest = self.write_manifest(
                root, [{"id": "one", "audio_path": "one.wav", "duration": 1.0}]
            )
            args = self.args(root, manifest)
            first = quality.run(args)

            def fail_if_called(*_args):
                raise AssertionError("validated rows must not be decoded again")

            second = quality.run(args, audit_factory=fail_if_called)

        self.assertEqual(first["status"], "complete")
        self.assertEqual(first["rows_audited_this_run"], 1)
        self.assertEqual(second["rows_audited_this_run"], 0)
        self.assertEqual(second["ledger_sha256"], first["ledger_sha256"])
        self.assertEqual(second["run_state"], "finished")
        self.assertEqual(second["candidate_hours"], 0.0)
        self.assertEqual(second["counted_hours"], 0.0)
        self.assertEqual(second["final_accepted_hours"], 0.0)

    def test_pilot_to_full_promotion_is_retry_stable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.write_tone(root / "one.wav")
            self.write_tone(root / "two.wav")
            manifest = self.write_manifest(
                root,
                [
                    {"id": "one", "audio_path": "one.wav", "duration": 1.0},
                    {"id": "two", "audio_path": "two.wav", "duration": 1.0},
                ],
            )
            args = self.args(root, manifest, manifest_limit=1)
            pilot = quality.run(args)
            args.manifest_limit = 0
            full = quality.run(args)
            full_hash = full["ledger_sha256"]
            args.manifest_limit = 1

            def fail_if_called(*_args):
                raise AssertionError("pilot rerun must reuse validated full-ledger rows")

            rerun = quality.run(args, audit_factory=fail_if_called)

        self.assertEqual(pilot["rows"], 1)
        self.assertEqual(full["rows"], 2)
        self.assertEqual(full["rows_audited_this_run"], 1)
        self.assertEqual(rerun["rows"], 1)
        self.assertEqual(rerun["rows_audited_this_run"], 0)
        self.assertEqual(rerun["ledger_sha256"], full_hash)

    def test_periodic_checkpoint_survives_interruption(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.write_tone(root / "one.wav")
            self.write_tone(root / "two.wav")
            manifest = self.write_manifest(
                root,
                [
                    {"id": "one", "audio_path": "one.wav", "duration": 1.0},
                    {"id": "two", "audio_path": "two.wav", "duration": 1.0},
                ],
            )
            args = self.args(root, manifest)

            def interrupt_on_second(row, line_number, audio_root, rate, channels, hashes):
                if row["id"] == "two":
                    raise KeyboardInterrupt
                return quality.audit_row(
                    row, line_number, audio_root, rate, channels, hashes
                )

            with self.assertRaises(KeyboardInterrupt):
                quality.run(args, audit_factory=interrupt_on_second)
            summary = json.loads(args.summary.read_text(encoding="utf-8"))
            ledger_bytes = args.ledger.read_bytes()
            ledger_sha256 = quality.sha256_file(args.ledger)

        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["run_state"], "running_checkpoint")
        self.assertEqual(summary["rows"], 1)
        self.assertEqual(summary["ledger_bytes"], len(ledger_bytes))
        self.assertEqual(summary["ledger_sha256"], ledger_sha256)
        self.assertEqual(summary["final_accepted_hours"], 0.0)

    def test_corrupt_existing_rows_fail_before_decode(self):
        corruptions = {
            "manifest_line": lambda row: row.update(manifest_line=99),
            "audio_path": lambda row: row.update(audio_path="other.wav"),
            "manifest_duration": lambda row: row.update(manifest_duration_sec=2.0),
            "sample_rate": lambda row: row.update(sample_rate=8000),
            "risk_flags": lambda row: row.update(risk_flags=["clipping_risk"]),
            "ratio": lambda row: row.update(clipping_ratio=float("inf")),
            "sample_count": lambda row: row.update(total_samples=row["total_samples"] + 1),
            "audio_bytes": lambda row: row.update(audio_file_bytes=0),
        }
        for name, corrupt in corruptions.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                self.write_tone(root / "one.wav")
                manifest = self.write_manifest(
                    root, [{"id": "one", "audio_path": "one.wav", "duration": 1.0}]
                )
                args = self.args(root, manifest)
                quality.run(args)
                row = json.loads(args.ledger.read_text(encoding="utf-8"))
                corrupt(row)
                args.ledger.write_text(json.dumps(row) + "\n", encoding="utf-8")

                def fail_if_called(*_args):
                    raise AssertionError("corrupt resume must fail before decoding")

                with self.assertRaisesRegex(ValueError, "existing quality row"):
                    quality.run(args, audit_factory=fail_if_called)

    def test_hash_enabled_resume_rejects_changed_source_before_decode(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            audio = root / "one.wav"
            self.write_tone(audio)
            manifest = self.write_manifest(
                root,
                [
                    {
                        "id": "one",
                        "audio_path": "one.wav",
                        "duration": 1.0,
                        "audio_bytes": audio.stat().st_size,
                        "sha256": quality.sha256_file(audio),
                    }
                ],
            )
            args = self.args(root, manifest)
            args.compute_file_sha256 = True
            quality.run(args)
            original_bytes = audio.stat().st_size
            samples = array("h", [500] * 16000)
            with wave.open(str(audio), "wb") as output:
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(16000)
                output.writeframes(samples.tobytes())
            self.assertEqual(audio.stat().st_size, original_bytes)

            def fail_if_called(*_args):
                raise AssertionError("changed source must fail before decoding")

            with self.assertRaisesRegex(ValueError, "source audio SHA-256 changed"):
                quality.run(args, audit_factory=fail_if_called)

    def test_fail_fast_persists_first_row_error(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest = self.write_manifest(
                root, [{"id": "missing", "audio_path": "missing.wav"}]
            )
            args = self.args(root, manifest)
            args.fail_on_row_error = True
            with self.assertRaisesRegex(RuntimeError, "missing_audio"):
                quality.run(args)
            summary = json.loads(args.summary.read_text(encoding="utf-8"))
            row = json.loads(args.ledger.read_text(encoding="utf-8"))

        self.assertEqual(summary["run_state"], "failed_row")
        self.assertEqual(summary["status"], "completed_with_errors")
        self.assertEqual(summary["status_counts"], {"missing_audio": 1})
        self.assertEqual(summary["candidate_hours"], 0.0)
        self.assertEqual(summary["counted_hours"], 0.0)
        self.assertEqual(summary["final_accepted_hours"], 0.0)
        self.assertEqual(row["status"], "missing_audio")

    def test_duplicate_manifest_ids_fail_before_decode(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest = self.write_manifest(
                root,
                [
                    {"id": "same", "audio_path": "one.wav"},
                    {"id": "same", "audio_path": "two.wav"},
                ],
            )
            args = self.args(root, manifest)

            def fail_if_called(*_args):
                raise AssertionError("duplicate manifest must fail before decoding")

            with self.assertRaisesRegex(ValueError, "duplicate id"):
                quality.run(args, audit_factory=fail_if_called)


if __name__ == "__main__":
    unittest.main()
