from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (
    REPO_ROOT
    / "audio_cleaning"
    / "scripts"
    / "capture_and_audit_omac_manifest_normalized.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location(
        "capture_and_audit_omac_manifest_normalized", SCRIPT
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = load_module()


class CaptureAndAuditOMACManifestNormalizedTests(unittest.TestCase):
    capture_id = "20260724T043000Z"

    @staticmethod
    def rollover_receipt() -> dict:
        return {
            "receipt_version": "omac_manifest_normalized_serialized_rollover_v1",
            "status": (
                "launched_normalized_manifest_same_version_receiver_with_"
                "guarded_downstream_chain"
            ),
            "controller_id": runner.CONTROLLER_ID,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }

    def test_pinned_capture_and_bundle_sources_resolve(self) -> None:
        capture = runner.scripts_dir() / runner.CAPTURE_WRAPPER_FILENAME
        bundle = runner.scripts_dir() / runner.BUNDLE_AUDITOR_FILENAME
        materializer = (
            runner.scripts_dir() / runner.SNAPSHOT_MATERIALIZER_FILENAME
        )
        self.assertEqual(runner.sha256_file(capture), runner.CAPTURE_WRAPPER_SHA256)
        self.assertEqual(runner.sha256_file(bundle), runner.BUNDLE_AUDITOR_SHA256)
        self.assertEqual(
            runner.sha256_file(materializer),
            runner.SNAPSHOT_MATERIALIZER_SHA256,
        )
        _, loaded_path = runner.load_bundle_auditor()
        self.assertEqual(loaded_path, bundle)
        _, loaded_materializer_path = runner.load_snapshot_materializer()
        self.assertEqual(loaded_materializer_path, materializer)

    def test_absent_rollover_receipt_starts_no_capture(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            catalog = Path(temp_dir)
            unavailable = subprocess.CompletedProcess(
                args=["ssh"], returncode=1, stdout="", stderr="not found"
            )
            with mock.patch.object(
                runner.subprocess, "run", return_value=unavailable
            ) as run:
                with self.assertRaisesRegex(RuntimeError, "no capture or audit"):
                    runner.capture_and_audit(
                        capture_id=self.capture_id,
                        catalog=catalog,
                        omac_host="omac",
                        omac_root="/Users/omac/nepali_tts_10000h",
                    )
            self.assertEqual(run.call_count, 1)
            self.assertEqual(list(catalog.iterdir()), [])

    def test_success_fetches_then_captures_and_runs_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            catalog = Path(temp_dir)
            calls = []

            def run(command, **kwargs):
                calls.append((command, kwargs))
                if command[0] == "ssh":
                    return subprocess.CompletedProcess(
                        args=command,
                        returncode=0,
                        stdout=json.dumps(self.rollover_receipt()),
                        stderr="",
                    )
                capture_id = kwargs["env"]["OMAC_CAPTURE_ID"]
                snapshot = (
                    catalog / f"omac_job_liveness_{capture_id}" / "snapshot.json"
                )
                snapshot.parent.mkdir()
                snapshot.write_text('{"final_accepted_hours": 0}\n')
                return subprocess.CompletedProcess(
                    args=command,
                    returncode=0,
                    stdout=f"snapshot={snapshot.resolve()}\n",
                    stderr="",
                )

            def bundle_audit(snapshot, receipt, output):
                output.mkdir()
                value = {
                    "status": "verified_manifest_normalized_live_snapshot_bundle",
                    "final_accepted_hours": 0.0,
                }
                (output / "bundle_receipt.json").write_text(json.dumps(value))
                return value

            def materialize(snapshot, output):
                value = {
                    "status": "materialized_current_remote_job_records",
                    "materialized_record_count": 7,
                    "final_accepted_hours": 0.0,
                }
                (output / "materialization_receipt.json").write_text(
                    json.dumps(value)
                )
                return value

            fake_bundle = SimpleNamespace(audit=bundle_audit)
            fake_materializer = SimpleNamespace(materialize=materialize)
            with mock.patch.object(runner.subprocess, "run", side_effect=run):
                with mock.patch.object(
                    runner,
                    "load_bundle_auditor",
                    return_value=(fake_bundle, SCRIPT),
                ):
                    with mock.patch.object(
                        runner,
                        "load_snapshot_materializer",
                        return_value=(fake_materializer, SCRIPT),
                    ):
                        result = runner.capture_and_audit(
                            capture_id=self.capture_id,
                            catalog=catalog,
                            omac_host="omac",
                            omac_root="/Users/omac/nepali_tts_10000h",
                        )

            self.assertEqual(
                result["status"],
                "verified_post_rollover_snapshot_captured_and_audited",
            )
            self.assertEqual(result["final_accepted_hours"], 0.0)
            self.assertEqual(
                result["snapshot_materializer"]["materialized_record_count"], 7
            )
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][0][0], "ssh")
            self.assertEqual(calls[1][0][0], "sh")
            bundle_dir = (
                catalog
                / f"omac_manifest_normalized_snapshot_bundle_{self.capture_id}"
            )
            self.assertTrue((bundle_dir / "capture_runner_receipt.json").is_file())

    def test_malformed_or_nonzero_receipt_is_rejected_before_capture(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            catalog = Path(temp_dir)
            value = self.rollover_receipt()
            value["final_accepted_hours"] = 1.0
            response = subprocess.CompletedProcess(
                args=["ssh"],
                returncode=0,
                stdout=json.dumps(value),
                stderr="",
            )
            with mock.patch.object(
                runner.subprocess, "run", return_value=response
            ) as run:
                with self.assertRaisesRegex(ValueError, "must remain zero"):
                    runner.capture_and_audit(
                        capture_id=self.capture_id,
                        catalog=catalog,
                        omac_host="omac",
                        omac_root="/Users/omac/nepali_tts_10000h",
                    )
            self.assertEqual(run.call_count, 1)
            self.assertEqual(list(catalog.iterdir()), [])

    def test_existing_output_is_rejected_before_ssh(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            catalog = Path(temp_dir)
            existing = catalog / f"omac_job_liveness_{self.capture_id}"
            existing.mkdir()
            with mock.patch.object(runner.subprocess, "run") as run:
                with self.assertRaisesRegex(ValueError, "already exists"):
                    runner.capture_and_audit(
                        capture_id=self.capture_id,
                        catalog=catalog,
                        omac_host="omac",
                        omac_root="/Users/omac/nepali_tts_10000h",
                    )
            run.assert_not_called()

    def test_unsafe_remote_root_or_host_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(ValueError, "unsafe OMAC root"):
                runner.capture_and_audit(
                    capture_id=self.capture_id,
                    catalog=Path(temp_dir),
                    omac_host="omac",
                    omac_root="/Users/omac/../other",
                )
            with self.assertRaisesRegex(ValueError, "unsafe OMAC SSH host"):
                runner.capture_and_audit(
                    capture_id=self.capture_id,
                    catalog=Path(temp_dir),
                    omac_host="-oProxyCommand=bad",
                    omac_root="/Users/omac/nepali_tts_10000h",
                )


if __name__ == "__main__":
    unittest.main()
