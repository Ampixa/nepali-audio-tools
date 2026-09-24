from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).parents[1] / "scripts" / "build_audio_quality_contract_ledger.py"
)
SPEC = importlib.util.spec_from_file_location("build_audio_quality_contract_ledger", SCRIPT)
bridge = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(bridge)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class AudioQualityContractLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.manifest = self.root / "manifest.jsonl"
        self.basic = self.root / "basic.jsonl"
        self.ast = self.root / "ast.jsonl"
        self.output = self.root / "quality.jsonl"
        self.summary = self.root / "summary.json"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def valid_rows(self, row_id: str = "one") -> tuple[dict, dict, dict]:
        audio_path = f"audio/{row_id}.wav"
        audio_sha256 = hashlib.sha256(row_id.encode()).hexdigest()
        audio_bytes = 1_616_108
        resolved_audio_path = f"/mirror/{audio_path}"
        manifest = {
            "id": row_id,
            "audio_path": audio_path,
            "audio_filepath": audio_path,
            "duration": 12.0,
            "snr": 20.0,
            "sample_rate": 48000,
            "channels": 2,
            "sha256": audio_sha256,
            "audio_bytes": audio_bytes,
        }
        basic = {
            "id": row_id,
            "manifest_line": -1,
            "status": "ok",
            "quality_ledger_version": bridge.BASIC_LEDGER_VERSION,
            "audio_path": audio_path,
            "resolved_audio_path": resolved_audio_path,
            "manifest_duration_sec": 12.0,
            "manifest_audio_sha256": audio_sha256,
            "manifest_audio_bytes": audio_bytes,
            "expected_sample_rate": 48000,
            "expected_channels": 2,
            "compute_file_sha256": True,
            "header_duration_sec": 12.0,
            "sample_rate": 48000,
            "channels": 2,
            "subtype": "PCM_16",
            "rms_dbfs": -20.0,
            "peak_dbfs": -1.0,
            "clipping_ratio": 0.0,
            "near_silence_ratio": 0.1,
            "total_samples": 1_152_000,
            "audio_file_sha256": audio_sha256,
            "audio_file_bytes": audio_bytes,
            "risk_flags": [],
            "audited_at": "2026-07-16T00:00:00+00:00",
        }
        ast = {
            "id": row_id,
            "manifest_line": -1,
            "status": "ok",
            "scorer_version": bridge.AST_SCORER_VERSION,
            "model_id": bridge.AST_MODEL_ID,
            "model_revision": bridge.AST_MODEL_REVISION,
            "score_activation": bridge.AST_SCORE_ACTIVATION,
            "window_sec": bridge.AST_WINDOW_SEC,
            "hop_sec": bridge.AST_HOP_SEC,
            "music_threshold": bridge.AST_MUSIC_THRESHOLD,
            "noise_threshold": bridge.AST_NOISE_THRESHOLD,
            "audio_path": audio_path,
            "resolved_audio_path": resolved_audio_path,
            "header_duration_sec": 12.0,
            "source_sample_rate": 48000,
            "source_channels": 2,
            "ast_windows": 2,
            "music_score": 0.1,
            "music_score_mean": 0.05,
            "speech_score": 0.9,
            "speech_score_mean": 0.8,
            "noise_score": 0.1,
            "noise_score_mean": 0.05,
            "music_heavy": False,
            "noise_heavy": False,
        }
        return manifest, basic, ast

    def write_jsonl(self, path: Path, rows: list[dict]) -> None:
        path.write_text(
            "".join(json.dumps(row, allow_nan=True) + "\n" for row in rows),
            encoding="utf-8",
        )

    def run_build(
        self,
        manifests: list[dict] | None = None,
        basics: list[dict] | None = None,
        asts: list[dict] | None = None,
        **kwargs,
    ) -> tuple[dict, list[dict]]:
        if manifests is None or basics is None or asts is None:
            manifest, basic, ast = self.valid_rows()
            manifests = manifests if manifests is not None else [manifest]
            basics = basics if basics is not None else [basic]
            asts = asts if asts is not None else [ast]
        self.write_jsonl(self.manifest, manifests)
        self.write_jsonl(self.basic, basics)
        self.write_jsonl(self.ast, asts)
        line_by_id = {str(row["id"]): line for line, row in enumerate(manifests, 1)}
        for row in [*basics, *asts]:
            if row.get("manifest_line") == -1:
                row["manifest_line"] = line_by_id[str(row["id"])]
        self.write_jsonl(self.basic, basics)
        self.write_jsonl(self.ast, asts)
        kwargs.setdefault("expected_manifest_sha256", sha256_file(self.manifest))
        kwargs.setdefault("expected_basic_ledger_sha256", sha256_file(self.basic))
        kwargs.setdefault("expected_ast_ledger_sha256", sha256_file(self.ast))
        summary = bridge.build(
            self.manifest,
            self.basic,
            self.ast,
            self.output,
            self.summary,
            **kwargs,
        )
        rows = [json.loads(line) for line in self.output.read_text().splitlines()]
        return summary, rows

    def test_clean_row_emits_publisher_quality_fields_without_promotion(self):
        summary, rows = self.run_build()
        row = rows[0]
        self.assertTrue(row["quality_pass"])
        self.assertEqual(row["quality_cleanliness"], "clean")
        self.assertEqual(row["quality_snr_source_field"], "snr")
        self.assertEqual(row["quality_policy_version"], "tts_final_quality_v1")
        self.assertEqual(row["quality_blockers"], [])
        self.assertEqual(row["audio_sha256"], hashlib.sha256(b"one").hexdigest())
        self.assertEqual(row["audio_bytes"], 1_616_108)
        self.assertEqual(row["resolved_audio_path"], "/mirror/audio/one.wav")
        self.assertEqual(summary["status"], "complete")
        self.assertTrue(summary["full_quality_evidence_ready"])
        self.assertEqual(summary["quality_pass_rows"], 1)
        self.assertEqual(summary["output_ledger_bytes"], self.output.stat().st_size)
        self.assertEqual(summary["candidate_audio_hours"], 0.0)
        self.assertEqual(summary["counted_hours"], 0.0)
        self.assertEqual(summary["final_accepted_hours"], 0.0)
        for forbidden in ("acceptance_status", "review_status", "final_accepted"):
            self.assertNotIn(forbidden, row)

    def test_low_snr_is_a_quality_blocker(self):
        manifest, basic, ast = self.valid_rows()
        manifest["snr"] = 9.999
        _, rows = self.run_build([manifest], [basic], [ast])
        self.assertFalse(rows[0]["quality_pass"])
        self.assertEqual(rows[0]["quality_cleanliness"], "needs_review")
        self.assertIn("snr_below_minimum", rows[0]["quality_blockers"])

    def test_music_and_noise_ceilings_are_exclusive(self):
        for score_field, heavy_field, blocker in (
            ("music_score", "music_heavy", "music_at_or_above_maximum"),
            ("noise_score", "noise_heavy", "noise_at_or_above_maximum"),
        ):
            with self.subTest(score_field=score_field):
                manifest, basic, ast = self.valid_rows()
                ast[score_field] = 0.5
                ast[heavy_field] = True
                _, rows = self.run_build([manifest], [basic], [ast])
                self.assertFalse(rows[0]["quality_pass"])
                self.assertIn(blocker, rows[0]["quality_blockers"])

    def test_clipping_and_silence_ceilings_are_inclusive(self):
        manifest, basic, ast = self.valid_rows()
        basic["clipping_ratio"] = 0.001
        basic["near_silence_ratio"] = 0.60
        _, rows = self.run_build([manifest], [basic], [ast])
        self.assertTrue(rows[0]["quality_pass"])

        manifest, basic, ast = self.valid_rows()
        basic["clipping_ratio"] = 0.001001
        basic["near_silence_ratio"] = 0.600001
        basic["risk_flags"] = ["clipping_risk", "high_near_silence"]
        _, rows = self.run_build([manifest], [basic], [ast])
        self.assertEqual(
            rows[0]["quality_blockers"],
            [
                "basic_risk:clipping_risk",
                "basic_risk:high_near_silence",
                "clipping_above_maximum",
                "silence_above_maximum",
            ],
        )

    def test_any_basic_risk_flag_blocks_cleanliness(self):
        manifest, basic, ast = self.valid_rows()
        basic["rms_dbfs"] = -50.0
        basic["risk_flags"] = ["very_quiet"]
        _, rows = self.run_build([manifest], [basic], [ast])
        self.assertEqual(rows[0]["quality_blockers"], ["basic_risk:very_quiet"])

    def test_missing_selected_id_fails_closed(self):
        first = self.valid_rows("one")
        second = self.valid_rows("two")
        for missing_input in ("basic", "ast"):
            with self.subTest(missing_input=missing_input):
                manifests = [first[0], second[0]]
                basics = [first[1], second[1]] if missing_input != "basic" else [first[1]]
                asts = [first[2], second[2]] if missing_input != "ast" else [first[2]]
                with self.assertRaisesRegex(ValueError, "missing"):
                    self.run_build(manifests, basics, asts)

    def test_duplicate_ids_fail_closed(self):
        manifest, basic, ast = self.valid_rows()
        with self.assertRaisesRegex(ValueError, "duplicate id"):
            self.run_build([manifest, copy.deepcopy(manifest)], [basic], [ast])

    def test_failed_source_ledger_rows_fail_closed(self):
        for source, status in (("basic", "decode_error"), ("ast", "inference_error")):
            with self.subTest(source=source):
                manifest, basic, ast = self.valid_rows()
                if source == "basic":
                    basic["status"] = status
                else:
                    ast["status"] = status
                with self.assertRaisesRegex(ValueError, "status must be ok"):
                    self.run_build([manifest], [basic], [ast])

    def test_wrong_ast_revision_fails_closed(self):
        manifest, basic, ast = self.valid_rows()
        ast["model_revision"] = "unpinned"
        with self.assertRaisesRegex(ValueError, "model_revision is not pinned"):
            self.run_build([manifest], [basic], [ast])

    def test_inconsistent_ast_heavy_flag_fails_closed(self):
        manifest, basic, ast = self.valid_rows()
        ast["music_heavy"] = True
        with self.assertRaisesRegex(ValueError, "music_heavy is inconsistent"):
            self.run_build([manifest], [basic], [ast])

    def test_path_and_duration_mismatches_fail_closed(self):
        for mismatch in ("path", "duration"):
            with self.subTest(mismatch=mismatch):
                manifest, basic, ast = self.valid_rows()
                if mismatch == "path":
                    basic["audio_path"] = "audio/wrong.wav"
                    expected = "audio path"
                else:
                    ast["header_duration_sec"] = 12.13
                    expected = "durations differ"
                with self.assertRaisesRegex(ValueError, expected):
                    self.run_build([manifest], [basic], [ast])

    def test_nonfinite_score_fails_closed_and_preserves_existing_output(self):
        manifest, basic, ast = self.valid_rows()
        ast["noise_score"] = float("nan")
        self.output.write_text("previous\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "finite number"):
            self.run_build([manifest], [basic], [ast])
        self.assertEqual(self.output.read_text(encoding="utf-8"), "previous\n")

    def test_manifest_and_basic_audio_identity_fields_fail_closed(self):
        cases = {
            "unsafe_path": ("manifest", "audio_path", "../escape.wav", "safe relative"),
            "conflicting_path": (
                "manifest",
                "audio_filepath",
                "audio/other.wav",
                "conflicting aliases",
            ),
            "invalid_manifest_sha": ("manifest", "sha256", "bad", "lowercase SHA-256"),
            "conflicting_manifest_bytes": (
                "manifest",
                "size_bytes",
                1,
                "conflicting aliases",
            ),
            "wrong_manifest_sha": (
                "basic",
                "manifest_audio_sha256",
                "0" * 64,
                "manifest audio SHA-256",
            ),
            "wrong_file_sha": (
                "basic",
                "audio_file_sha256",
                "0" * 64,
                "audio file SHA-256",
            ),
            "wrong_file_bytes": (
                "basic",
                "audio_file_bytes",
                1,
                "audio file byte count",
            ),
            "hashing_disabled": (
                "basic",
                "compute_file_sha256",
                False,
                "compute_file_sha256",
            ),
            "wrong_total_samples": (
                "basic",
                "total_samples",
                1,
                "total_samples",
            ),
            "wrong_manifest_line": (
                "basic",
                "manifest_line",
                99,
                "manifest_line",
            ),
            "wrong_risk_flags": (
                "basic",
                "risk_flags",
                ["very_quiet"],
                "risk_flags are inconsistent",
            ),
        }
        for name, (source, field, value, expected) in cases.items():
            with self.subTest(name=name):
                manifest, basic, ast = self.valid_rows()
                {"manifest": manifest, "basic": basic}[source][field] = value
                if name == "unsafe_path":
                    manifest["audio_filepath"] = value
                with self.assertRaisesRegex(ValueError, expected):
                    self.run_build([manifest], [basic], [ast])

    def test_ast_cross_evidence_fields_fail_closed(self):
        cases = {
            "wrong_manifest_line": ("manifest_line", 99, "manifest_line"),
            "wrong_resolved_path": (
                "resolved_audio_path",
                "/mirror/audio/other.wav",
                "resolved paths differ",
            ),
            "wrong_window_count": ("ast_windows", 99, "ast_windows"),
            "mean_above_max": ("music_score_mean", 0.2, "exceeds music_score"),
        }
        for name, (field, value, expected) in cases.items():
            with self.subTest(name=name):
                manifest, basic, ast = self.valid_rows()
                ast[field] = value
                with self.assertRaisesRegex(ValueError, expected):
                    self.run_build([manifest], [basic], [ast])

    def test_all_input_hashes_are_required(self):
        manifest, basic, ast = self.valid_rows()
        self.write_jsonl(self.manifest, [manifest])
        self.write_jsonl(self.basic, [basic])
        self.write_jsonl(self.ast, [ast])
        with self.assertRaisesRegex(ValueError, "expected SHA-256 is required"):
            bridge.build(
                self.manifest,
                self.basic,
                self.ast,
                self.output,
                self.summary,
            )
        self.assertFalse(self.output.exists())

    def test_pilot_allows_full_basic_ledger_but_never_reports_full_readiness(self):
        first = self.valid_rows("one")
        second = self.valid_rows("two")
        summary, rows = self.run_build(
            [first[0], second[0]],
            [first[1], second[1]],
            [first[2]],
            manifest_limit=1,
        )
        self.assertEqual(summary["status"], "pilot_complete_not_full_coverage")
        self.assertFalse(summary["full_quality_evidence_ready"])
        self.assertEqual(summary["manifest_rows_total"], 2)
        self.assertEqual(summary["manifest_rows_selected"], 1)
        self.assertEqual([row["id"] for row in rows], ["one"])

    def test_input_hash_mismatch_fails_before_output(self):
        manifest, basic, ast = self.valid_rows()
        self.write_jsonl(self.manifest, [manifest])
        self.write_jsonl(self.basic, [basic])
        self.write_jsonl(self.ast, [ast])
        with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
            bridge.build(
                self.manifest,
                self.basic,
                self.ast,
                self.output,
                self.summary,
                expected_manifest_sha256="0" * 64,
                expected_basic_ledger_sha256=sha256_file(self.basic),
                expected_ast_ledger_sha256=sha256_file(self.ast),
            )
        self.assertFalse(self.output.exists())

    def test_expected_hashes_and_output_hash_are_recorded(self):
        manifest, basic, ast = self.valid_rows()
        basic["manifest_line"] = 1
        ast["manifest_line"] = 1
        self.write_jsonl(self.manifest, [manifest])
        self.write_jsonl(self.basic, [basic])
        self.write_jsonl(self.ast, [ast])
        summary = bridge.build(
            self.manifest,
            self.basic,
            self.ast,
            self.output,
            self.summary,
            expected_manifest_sha256=sha256_file(self.manifest),
            expected_basic_ledger_sha256=sha256_file(self.basic),
            expected_ast_ledger_sha256=sha256_file(self.ast),
        )
        self.assertEqual(summary["output_ledger_sha256"], sha256_file(self.output))

    def test_output_order_follows_manifest_not_source_ledgers(self):
        first = self.valid_rows("one")
        second = self.valid_rows("two")
        _, rows = self.run_build(
            [second[0], first[0]],
            [first[1], second[1]],
            [first[2], second[2]],
        )
        self.assertEqual([row["id"] for row in rows], ["two", "one"])

    def test_policy_matches_the_queryable_publisher(self):
        publisher_path = Path(__file__).parents[1] / "scripts" / "publish_queryable_corpus.py"
        publisher_spec = importlib.util.spec_from_file_location(
            "quality_contract_test_publisher", publisher_path
        )
        publisher = importlib.util.module_from_spec(publisher_spec)
        assert publisher_spec.loader is not None
        publisher_spec.loader.exec_module(publisher)
        self.assertEqual(
            bridge.FINAL_QUALITY_POLICY_VERSION,
            publisher.FINAL_QUALITY_POLICY_VERSION,
        )
        self.assertEqual(bridge.FINAL_QUALITY_POLICY, publisher.FINAL_QUALITY_POLICY)


if __name__ == "__main__":
    unittest.main()
