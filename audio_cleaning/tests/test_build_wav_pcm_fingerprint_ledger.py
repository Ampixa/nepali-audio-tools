from __future__ import annotations

import importlib.util
import json
import math
import tempfile
import unittest
import wave
from argparse import Namespace
from array import array
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "build_wav_pcm_fingerprint_ledger.py"
)
SPEC = importlib.util.spec_from_file_location("build_wav_pcm_fingerprint_ledger", SCRIPT)
fingerprints = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(fingerprints)


class WavPcmFingerprintLedgerTests(unittest.TestCase):
    def write_tone(self, path: Path, frequency: float = 220.0) -> None:
        sample_rate = 16000
        samples = array(
            "h",
            (
                int(0.2 * 32767 * math.sin(2 * math.pi * frequency * index / sample_rate))
                for index in range(sample_rate)
            ),
        )
        with wave.open(str(path), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(sample_rate)
            output.writeframes(samples.tobytes())

    def write_manifest(self, root: Path, rows) -> Path:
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
            ledger=root / f"ledger-{manifest_limit}.jsonl",
            summary=root / f"summary-{manifest_limit}.json",
            manifest_limit=manifest_limit,
            checkpoint_every=1,
        )

    def test_unique_wavs_produce_complete_non_counting_ledger(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.write_tone(root / "one.wav", 220.0)
            self.write_tone(root / "two.wav", 330.0)
            manifest = self.write_manifest(
                root,
                [
                    {"id": "one", "audio_path": "one.wav"},
                    {"id": "two", "audio_path": "two.wav"},
                ],
            )
            report = fingerprints.run(self.args(root, manifest))
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["fingerprinted_rows"], 2)
        self.assertEqual(report["unique_audio_fingerprints"], 2)
        self.assertEqual(report["final_accepted_hours"], 0.0)

    def test_duplicate_pcm_is_reported(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.write_tone(root / "one.wav")
            self.write_tone(root / "two.wav")
            manifest = self.write_manifest(
                root,
                [
                    {"id": "one", "audio_path": "one.wav"},
                    {"id": "two", "audio_path": "two.wav"},
                ],
            )
            report = fingerprints.run(self.args(root, manifest))
        self.assertEqual(report["status"], "duplicates_found")
        self.assertEqual(report["exact_pcm_duplicate_groups"], 1)
        self.assertEqual(report["exact_pcm_duplicate_surplus_rows"], 1)

    def test_manifest_limit_is_retry_stable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            for index, frequency in enumerate((220.0, 330.0, 440.0), 1):
                self.write_tone(root / f"{index}.wav", frequency)
            manifest = self.write_manifest(
                root,
                [
                    {"id": str(index), "audio_path": f"{index}.wav"}
                    for index in range(1, 4)
                ],
            )
            args = self.args(root, manifest, manifest_limit=2)
            first = fingerprints.run(args)

            def fail_if_called(*_args):
                raise AssertionError("completed rows must not be fingerprinted again")

            second = fingerprints.run(args, fingerprint_factory=fail_if_called)
        self.assertEqual(first["manifest_rows"], 2)
        self.assertEqual(first["rows_fingerprinted_this_run"], 2)
        self.assertEqual(second["rows_fingerprinted_this_run"], 0)
        self.assertEqual(second["ledger_sha256"], first["ledger_sha256"])
        self.assertEqual(second["run_state"], "finished")

    def test_unsafe_audio_path_is_persisted_as_error(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest = self.write_manifest(
                root, [{"id": "unsafe", "audio_path": "../outside.wav"}]
            )
            report = fingerprints.run(self.args(root, manifest))
        self.assertEqual(report["status"], "completed_with_errors")
        self.assertEqual(report["status_counts"], {"unsafe_audio_path": 1})

    def test_periodic_summary_survives_interruption(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.write_tone(root / "one.wav", 220.0)
            self.write_tone(root / "two.wav", 330.0)
            manifest = self.write_manifest(
                root,
                [
                    {"id": "one", "audio_path": "one.wav"},
                    {"id": "two", "audio_path": "two.wav"},
                ],
            )
            args = self.args(root, manifest)

            def interrupt_on_second(row, line_number, row_id, audio_root):
                if row_id == "two":
                    raise KeyboardInterrupt
                return fingerprints.fingerprint_row(
                    row, line_number, row_id, audio_root
                )

            with self.assertRaises(KeyboardInterrupt):
                fingerprints.run(args, fingerprint_factory=interrupt_on_second)
            summary = json.loads(args.summary.read_text(encoding="utf-8"))
            ledger_bytes = args.ledger.read_bytes()

        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["run_state"], "running_checkpoint")
        self.assertEqual(summary["rows"], 1)
        self.assertEqual(summary["fingerprinted_rows"], 1)
        self.assertEqual(summary["ledger_bytes"], len(ledger_bytes))
        self.assertEqual(summary["candidate_hours"], 0.0)
        self.assertEqual(summary["counted_hours"], 0.0)
        self.assertEqual(summary["final_accepted_hours"], 0.0)

    def test_corrupt_existing_rows_fail_before_fingerprinting(self):
        corruptions = {
            "manifest_line": lambda row: row.update(manifest_line=99),
            "audio_path": lambda row: row.update(audio_path="other.wav"),
            "fingerprint": lambda row: row.update(audio_fingerprint="pcm-sha256:bad"),
            "pcm_bytes": lambda row: row.update(pcm_bytes=row["pcm_bytes"] + 2),
            "duration": lambda row: row.update(header_duration_sec=float("inf")),
            "manifest_limit": lambda row: row.update(manifest_limit=7),
        }
        for name, corrupt in corruptions.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                self.write_tone(root / "one.wav")
                manifest = self.write_manifest(
                    root, [{"id": "one", "audio_path": "one.wav"}]
                )
                args = self.args(root, manifest)
                fingerprints.run(args)
                row = json.loads(args.ledger.read_text(encoding="utf-8"))
                corrupt(row)
                args.ledger.write_text(json.dumps(row) + "\n", encoding="utf-8")

                def fail_if_called(*_args):
                    raise AssertionError("corrupt resume must fail before fingerprinting")

                with self.assertRaisesRegex(ValueError, "existing fingerprint row"):
                    fingerprints.run(args, fingerprint_factory=fail_if_called)


if __name__ == "__main__":
    unittest.main()
