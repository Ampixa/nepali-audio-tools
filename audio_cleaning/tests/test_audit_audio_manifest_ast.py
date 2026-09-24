from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

import numpy as np


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_audio_manifest_ast.py"
SPEC = importlib.util.spec_from_file_location("audit_audio_manifest_ast", SCRIPT)
ast = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(ast)


class FakeScorer:
    calls = 0

    def __init__(self, *args):
        pass

    @staticmethod
    def metrics():
        return {
            "source_sample_rate": 48000,
            "source_channels": 2,
            "header_duration_sec": 12.0,
            "ast_windows": 2,
            "music_score": 0.1,
            "music_score_mean": 0.05,
            "speech_score": 0.9,
            "speech_score_mean": 0.8,
            "noise_score": 0.1,
            "noise_score_mean": 0.05,
        }

    def score(self, path: Path):
        type(self).calls += 1
        return self.metrics()


class InterruptingScorer(FakeScorer):
    calls = 0

    def score(self, path: Path):
        type(self).calls += 1
        if type(self).calls == 2:
            raise KeyboardInterrupt
        return self.metrics()


class ErrorScorer(FakeScorer):
    def score(self, path: Path):
        raise ValueError("synthetic inference failure")


class AudioManifestASTTests(unittest.TestCase):
    def write_run_fixture(self, root: Path, row_ids=("one", "two")) -> Namespace:
        manifest = root / "manifest.jsonl"
        rows = []
        for row_id in row_ids:
            audio_path = root / f"{row_id}.wav"
            audio_path.write_bytes(b"test-only")
            rows.append({"id": row_id, "audio_path": audio_path.name})
        manifest.write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
        )
        return Namespace(
            manifest=manifest,
            audio_root=root,
            ledger=root / "ledger.jsonl",
            summary=root / "summary.json",
            model_id=ast.DEFAULT_MODEL_ID,
            model_revision=ast.DEFAULT_MODEL_REVISION,
            device="cpu",
            batch_size=1,
            window_sec=10.0,
            hop_sec=5.0,
            music_threshold=0.5,
            noise_threshold=0.5,
            limit=0,
            manifest_limit=0,
            checkpoint_every=1,
            fail_on_row_error=False,
        )

    def test_sigmoid_scores_aggregate_across_windows(self):
        probabilities = np.array(
            [
                [0.1, 0.8, 0.2, 0.4],
                [0.7, 0.3, 0.9, 0.1],
            ],
            dtype=np.float32,
        )
        scores = ast.aggregate_scores(probabilities, [0], [1], [2, 3])
        self.assertAlmostEqual(scores["music_score"], 0.7)
        self.assertAlmostEqual(scores["music_score_mean"], 0.4)
        self.assertAlmostEqual(scores["speech_score"], 0.8)
        self.assertAlmostEqual(scores["noise_score"], 0.9)

    def test_sliding_windows_include_the_audio_tail(self):
        windows = ast.sliding_windows(np.arange(25, dtype=np.float32), 1, 10.0, 5.0)
        self.assertEqual([len(window) for window in windows], [10, 10, 10, 10])
        self.assertEqual(windows[-1][-1], 24)

    def test_partial_summary_is_not_complete(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest = root / "manifest.jsonl"
            ledger = root / "ledger.jsonl"
            manifest.write_text(
                json.dumps({"id": "one"}) + "\n" + json.dumps({"id": "two"}) + "\n",
                encoding="utf-8",
            )
            ledger.write_text(
                json.dumps(
                    {
                        "id": "one",
                        "status": "ok",
                        "header_duration_sec": 1.0,
                        "music_heavy": False,
                        "noise_heavy": False,
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            summary = ast.summarize(
                ledger, manifest, ast.DEFAULT_MODEL_ID, ast.DEFAULT_MODEL_REVISION, 0.5, 0.5
            )
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(summary["missing_manifest_ids"], 1)
        self.assertEqual(summary["counted_hours"], 0.0)

    def test_manifest_limit_defines_a_retry_stable_subset(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            manifest = root / "manifest.jsonl"
            ledger = root / "ledger.jsonl"
            manifest.write_text(
                "".join(
                    json.dumps({"id": value}) + "\n"
                    for value in ("one", "two", "three")
                ),
                encoding="utf-8",
            )
            ledger.write_text(
                "".join(
                    json.dumps(
                        {
                            "id": value,
                            "status": "ok",
                            "header_duration_sec": 1.0,
                            "music_heavy": False,
                            "noise_heavy": False,
                        }
                    )
                    + "\n"
                    for value in ("one", "two")
                ),
                encoding="utf-8",
            )
            summary = ast.summarize(
                ledger,
                manifest,
                ast.DEFAULT_MODEL_ID,
                ast.DEFAULT_MODEL_REVISION,
                0.5,
                0.5,
                manifest_limit=2,
            )
        self.assertEqual(summary["status"], "complete")
        self.assertEqual(summary["manifest_rows"], 2)
        self.assertEqual(summary["rows"], 2)
        self.assertEqual(summary["manifest_limit"], 2)

    def test_valid_partial_ledger_resumes_without_rescoring_completed_rows(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            args = self.write_run_fixture(root)
            FakeScorer.calls = 0
            args.limit = 1
            first = ast.run(args, FakeScorer)
            args.limit = 0
            second = ast.run(args, FakeScorer)
        self.assertEqual(first["status"], "partial")
        self.assertEqual(first["rows_added_this_run"], 1)
        self.assertEqual(second["status"], "complete")
        self.assertEqual(second["rows_added_this_run"], 1)
        self.assertEqual(FakeScorer.calls, 2)

    def test_corrupt_existing_row_fails_before_scorer_construction(self):
        for corruption, expected in (
            (("audio_path", "wrong.wav"), "incompatible audio_path"),
            (("status", "inference_error"), "non-ok status"),
            (("music_score", 2.0), "score outside"),
        ):
            with self.subTest(field=corruption[0]), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                args = self.write_run_fixture(root, ("one",))
                ast.run(args, FakeScorer)
                row = json.loads(args.ledger.read_text(encoding="utf-8"))
                row[corruption[0]] = corruption[1]
                args.ledger.write_text(json.dumps(row) + "\n", encoding="utf-8")
                FakeScorer.calls = 0
                with self.assertRaisesRegex(ValueError, expected):
                    ast.run(args, FakeScorer)
                self.assertEqual(FakeScorer.calls, 0)

    def test_duplicate_manifest_id_fails_before_scorer_construction(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            args = self.write_run_fixture(root, ("one", "two"))
            first = json.loads(args.manifest.read_text(encoding="utf-8").splitlines()[0])
            args.manifest.write_text(
                json.dumps(first) + "\n" + json.dumps(first) + "\n", encoding="utf-8"
            )
            FakeScorer.calls = 0
            with self.assertRaisesRegex(ValueError, "duplicate id"):
                ast.run(args, FakeScorer)
            self.assertEqual(FakeScorer.calls, 0)

    def test_periodic_checkpoint_survives_interruption(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            args = self.write_run_fixture(root, ("one", "two", "three"))
            InterruptingScorer.calls = 0
            with self.assertRaises(KeyboardInterrupt):
                ast.run(args, InterruptingScorer)
            summary = json.loads(args.summary.read_text(encoding="utf-8"))
            ledger_rows = args.ledger.read_text(encoding="utf-8").splitlines()
        self.assertEqual(summary["run_state"], "running_checkpoint")
        self.assertEqual(summary["rows"], 1)
        self.assertEqual(summary["rows_added_this_run"], 1)
        self.assertEqual(len(ledger_rows), 1)

    def test_fail_fast_persists_failed_row_and_summary(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            args = self.write_run_fixture(root, ("one", "two"))
            args.fail_on_row_error = True
            with self.assertRaisesRegex(RuntimeError, "inference_error"):
                ast.run(args, ErrorScorer)
            summary = json.loads(args.summary.read_text(encoding="utf-8"))
            row = json.loads(args.ledger.read_text(encoding="utf-8"))
        self.assertEqual(summary["run_state"], "failed_row")
        self.assertEqual(summary["status_counts"], {"inference_error": 1})
        self.assertEqual(summary["counted_hours"], 0.0)
        self.assertEqual(row["status"], "inference_error")


if __name__ == "__main__":
    unittest.main()
