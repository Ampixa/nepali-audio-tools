from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from audio_cleaning.tests import test_audit_queryable_listening_review_progress_chain


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "audio_cleaning" / "scripts"
SOURCES = ROOT / "audio_cleaning" / "sources"
chain_test = test_audit_queryable_listening_review_progress_chain


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = load_script("build_queryable_listening_review_progress_chain_manifest")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class QueryableListeningReviewProgressChainManifestBuilderTest(unittest.TestCase):
    def write_json(self, path: Path, value: object) -> Path:
        path.write_text(
            json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return path

    def write_source_pins(self, path: Path) -> Path:
        return self.write_json(
            path,
            {
                "version": builder.SOURCE_PINS_VERSION,
                "sources": {
                    label: {"sha256": sha256_file(source_path)}
                    for label, source_path in builder.SOURCE_PATHS.items()
                },
            },
        )

    def write_case(
        self,
        root: Path,
        cycle_parts: tuple[tuple[int, ...], ...] = ((), (1,), (1, 2)),
    ) -> dict:
        fixture = chain_test.QueryableListeningReviewProgressChainAuditorTest()
        case = fixture.write_case(root, cycle_parts)
        case["manifest_builder_source_pins"] = self.write_source_pins(
            root / "manifest-builder-pins.json"
        )
        case["manifest_output_root"] = root / "built-chain-manifest"
        return case

    def call(self, case: dict, source_pins_hash: str | None = None):
        return builder.build(
            case["history_root"],
            case["manifest_builder_source_pins"],
            source_pins_hash
            or sha256_file(case["manifest_builder_source_pins"]),
            case["manifest_output_root"],
        )

    def run_case(self, case: dict):
        with mock.patch.object(
            builder, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = self.call(case)
        guard.assert_called_once_with(
            "production queryable listening review progress chain manifest construction"
        )
        return result

    def test_real_history_builds_manifest_that_passes_independent_chain_audit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            case = self.write_case(root)
            result = self.run_case(case)
            manifest_path = case["manifest_output_root"] / builder.MANIFEST_FILENAME
            summary_path = case["manifest_output_root"] / builder.SUMMARY_FILENAME
            persisted = json.loads(summary_path.read_text(encoding="utf-8"))

            case["chain_manifest"] = manifest_path
            case["chain_output"] = root / "built-manifest-chain-audit.json"
            chain_result = (
                chain_test.QueryableListeningReviewProgressChainAuditorTest().run_case(
                    case
                )
            )

        self.assertEqual(result, persisted)
        self.assertEqual(result["cycle_count"], 3)
        self.assertEqual(result["continuity_link_count"], 2)
        self.assertTrue(result["exact_history_directory_coverage"])
        self.assertTrue(result["source_reports_validated"])
        self.assertTrue(result["ready_for_progress_chain_audit"])
        self.assertEqual(result["candidate_audio_hours"], 0.0)
        self.assertEqual(result["counted_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)
        self.assertEqual(chain_result["cycle_count"], 3)
        self.assertEqual(
            chain_result["chain_status"], "verified_gap_free_monotonic_history"
        )

    def test_manifest_bytes_are_deterministic_across_output_roots(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            first = self.write_case(root)
            self.run_case(first)
            first_manifest = (
                first["manifest_output_root"] / builder.MANIFEST_FILENAME
            ).read_bytes()
            first["manifest_output_root"] = root / "second-built-chain-manifest"
            second_result = self.run_case(first)
            second_manifest = (
                first["manifest_output_root"] / builder.MANIFEST_FILENAME
            ).read_bytes()
            persisted_hash = sha256_file(
                Path(second_result["chain_manifest"]["path"])
            )

        self.assertEqual(first_manifest, second_manifest)
        self.assertEqual(
            persisted_hash,
            second_result["chain_manifest"]["sha256"],
        )

    def test_single_initial_cycle_is_supported(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir), ((),))
            result = self.run_case(case)
            manifest = json.loads(
                (case["manifest_output_root"] / builder.MANIFEST_FILENAME).read_text()
            )

        self.assertEqual(result["cycle_count"], 1)
        self.assertEqual(result["continuity_link_count"], 0)
        self.assertIsNone(manifest["cycles"][0]["continuity_from_previous"])
        self.assertIsNone(
            manifest["cycles"][0]["continuity_from_previous_sha256"]
        )

    def test_gaps_missing_links_extras_directories_and_symlinks_fail_closed(self):
        for mutation, expected in (
            ("gap", "sequence gap"),
            ("missing_link", "continuity coverage mismatch"),
            ("extra", "unexpected progress history entry"),
            ("directory", "not a regular file"),
            ("symlink", "not a regular file"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root)
                    if mutation == "gap":
                        case["progress_paths"][1].unlink()
                    elif mutation == "missing_link":
                        case["continuity_paths"][0].unlink()
                    elif mutation == "extra":
                        (case["history_root"] / "notes.json").write_text(
                            "{}\n", encoding="utf-8"
                        )
                    elif mutation == "directory":
                        path = case["continuity_paths"][0]
                        path.unlink()
                        path.mkdir()
                    else:
                        path = case["continuity_paths"][0]
                        target = root / "continuity-target.json"
                        target.write_bytes(path.read_bytes())
                        path.unlink()
                        path.symlink_to(target)
                    with mock.patch.object(
                        builder,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_progress_and_continuity_identity_claims_are_replayed(self):
        for mutation, expected in (
            ("progress_output", "progress report identity mismatch"),
            ("wrong_predecessor", "before_progress_report path mismatch"),
            ("wrong_predecessor_hash", "before_progress_report hash mismatch"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    if mutation == "progress_output":
                        path = case["progress_paths"][1]
                        report = json.loads(path.read_text())
                        report["output"] = str(case["progress_paths"][0])
                        self.write_json(path, report)
                    else:
                        path = case["continuity_paths"][1]
                        receipt = json.loads(path.read_text())
                        if mutation == "wrong_predecessor":
                            first = case["progress_paths"][0]
                            receipt["inputs"]["before_progress_report"] = {
                                "path": str(first.resolve()),
                                "sha256": sha256_file(first),
                            }
                        else:
                            receipt["inputs"]["before_progress_report"][
                                "sha256"
                            ] = "0" * 64
                        self.write_json(path, receipt)
                    with mock.patch.object(
                        builder,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case)

    def test_stale_source_pin_and_output_inside_history_fail_closed(self):
        for mutation, expected in (
            ("pins_hash", "sha256 mismatch"),
            ("source_hash", "sha256 mismatch"),
            ("inside_history", "outside the history root"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    pins_hash = None
                    if mutation == "pins_hash":
                        pins_hash = "0" * 64
                    elif mutation == "source_hash":
                        pins = json.loads(
                            case["manifest_builder_source_pins"].read_text()
                        )
                        pins["sources"]["manifest_builder"]["sha256"] = "0" * 64
                        self.write_json(case["manifest_builder_source_pins"], pins)
                    else:
                        case["manifest_output_root"] = (
                            case["history_root"] / "manifest-output"
                        )
                    with mock.patch.object(
                        builder,
                        "require_heavy_worker",
                        return_value=64 * 1024**3,
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.call(case, pins_hash)

    def test_output_lock_and_interruption_are_transactional(self):
        for mutation, expected in (
            ("output", "output root already exists"),
            ("lock", "lock already exists"),
            ("interrupt", "synthetic interruption"),
        ):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    case = self.write_case(root)
                    if mutation == "output":
                        case["manifest_output_root"].mkdir()
                    elif mutation == "lock":
                        (
                            root
                            / ".built-chain-manifest.progress-chain-manifest.lock"
                        ).mkdir()
                    patcher = (
                        mock.patch.object(
                            builder.os,
                            "rename",
                            side_effect=RuntimeError("synthetic interruption"),
                        )
                        if mutation == "interrupt"
                        else mock.patch.object(
                            builder.os, "rename", wraps=builder.os.rename
                        )
                    )
                    with (
                        mock.patch.object(
                            builder,
                            "require_heavy_worker",
                            return_value=64 * 1024**3,
                        ),
                        patcher,
                    ):
                        exception_type = (
                            RuntimeError if mutation == "interrupt" else ValueError
                        )
                        with self.assertRaisesRegex(exception_type, expected):
                            self.call(case)
                    if mutation != "output":
                        self.assertFalse(case["manifest_output_root"].exists())
                    self.assertEqual(
                        list(root.glob(".built-chain-manifest.staging-*")), []
                    )

    def test_checked_in_source_registry_is_exact(self):
        path = (
            SOURCES
            / "queryable_listening_review_progress_chain_manifest_builder_source_pins_v1.json"
        )
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(value["version"], builder.SOURCE_PINS_VERSION)
        self.assertEqual(set(value["sources"]), set(builder.SOURCE_PATHS))
        for label, source_path in builder.SOURCE_PATHS.items():
            self.assertEqual(
                value["sources"][label], {"sha256": sha256_file(source_path)}
            )


if __name__ == "__main__":
    unittest.main()
