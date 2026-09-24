from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path


SCRIPT = (
    Path(__file__).parents[1]
    / "scripts"
    / "audit_omac_k2_endpoint_progress_series.py"
)
SPEC = importlib.util.spec_from_file_location("endpoint_progress_series", SCRIPT)
assert SPEC and SPEC.loader
series_auditor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(series_auditor)


class EndpointProgressSeriesTests(unittest.TestCase):
    IDS = [
        "omac_k2_active_endpoint_capture_20260724T060000Z",
        "omac_k2_active_endpoint_capture_20260724T063000Z",
        "omac_k2_active_endpoint_capture_20260724T070000Z",
        "omac_k2_active_endpoint_capture_20260724T073000Z",
    ]
    TIMES = [
        "2026-07-24T06:00:00+00:00",
        "2026-07-24T06:30:00+00:00",
        "2026-07-24T07:00:00+00:00",
        "2026-07-24T07:30:00+00:00",
    ]
    PREFIXES = ["a00", "a80", "b00", "b80"]

    def artifact(self, path: Path) -> dict[str, str]:
        return {
            "path": str(path.resolve()),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }

    def write_capture(self, root: Path, index: int) -> dict:
        capture_id = self.IDS[index]
        prefix = self.PREFIXES[index]
        capture = root / capture_id
        capture.mkdir()
        omac = capture / "omac_receiver_endpoint.json"
        k2 = capture / "k2_sender_endpoint.json"
        receipt = capture / "capture_receipt.json"
        omac.write_text(json.dumps({"capture": capture_id, "side": "omac"}) + "\n")
        k2.write_text(json.dumps({"capture": capture_id, "side": "k2"}) + "\n")
        receipt.write_text(json.dumps({"capture_id": capture_id}) + "\n")
        return {
            "capture_attempt": 1,
            "capture_id": capture_id,
            "captured_at": self.TIMES[index],
            "destination_audio_hex_prefix": prefix,
            "destination_path": f"/destination/member/audio/{prefix}/.{index}.wav.tmp",
            "receipt_sha256": self.artifact(receipt)["sha256"],
            "source_audio_hex_prefix": prefix,
            "source_path": f"/source/member/audio/{prefix}/{index}.wav",
        }

    def cursor(self, capture: dict) -> dict:
        return {
            "data_entry_count": 3,
            "data_entry_ordinal": 2,
            "matching_member_count": 1,
            "matching_top_level_member": "member/",
            "raw_manifest_line_number": 3,
            "relative_source_path": capture["source_path"].removeprefix("/source/"),
            "source_path_is_within_matching_member": True,
        }

    def write_pair(
        self,
        root: Path,
        auditor: Path,
        manifest: Path,
        captures: list[dict],
        index: int,
        *,
        counter: int | None = None,
        status: str = "validated_same_process_endpoint_change",
    ) -> Path:
        prior = captures[index]
        current = captures[index + 1]
        current_suffix = current["capture_id"].removeprefix(
            series_auditor.CAPTURE_PREFIX
        )
        heartbeat = root / f"heartbeat_{current_suffix}.json"
        heartbeat.write_text(json.dumps({"capture": current["capture_id"]}) + "\n")
        prior_dir = root / prior["capture_id"]
        current_dir = root / current["capture_id"]
        artifacts = {
            "auditor_source": self.artifact(auditor),
            "current_k2_sender_endpoint": self.artifact(
                current_dir / "k2_sender_endpoint.json"
            ),
            "current_omac_receiver_endpoint": self.artifact(
                current_dir / "omac_receiver_endpoint.json"
            ),
            "current_receipt": self.artifact(
                current_dir / "capture_receipt.json"
            ),
            "manifest": self.artifact(manifest),
            "observer_heartbeat": self.artifact(heartbeat),
            "prior_k2_sender_endpoint": self.artifact(
                prior_dir / "k2_sender_endpoint.json"
            ),
            "prior_omac_receiver_endpoint": self.artifact(
                prior_dir / "omac_receiver_endpoint.json"
            ),
            "prior_receipt": self.artifact(prior_dir / "capture_receipt.json"),
        }
        interval = (
            datetime.fromisoformat(current["captured_at"])
            - datetime.fromisoformat(prior["captured_at"])
        ).total_seconds()
        value = {
            "artifacts": artifacts,
            "audit_version": series_auditor.PAIR_AUDIT_VERSION,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "current_capture": current,
            "final_accepted_hours": 0.0,
            "manifest_cursor": {
                "current": self.cursor(current),
                "member_changed": False,
                "prior": self.cursor(prior),
            },
            "observed_continuity": {
                "capture_interval_seconds": interval,
                "process_identity": {
                    "k2_sender_parent_pid": 39,
                    "k2_sender_pid": 40,
                    "omac_receiver_child_pid": 32,
                    "omac_receiver_parent_pid": 30,
                    "omac_ssh_client_pid": 31,
                    "omac_transfer_pid": 20,
                },
                "same_exact_reverse_socket_observed": True,
                "same_transfer_process_ids_observed": True,
                "socket_identity": {
                    "k2_endpoint": "192.168.1.3:22->192.168.1.2:50000",
                    "omac_endpoint": "192.168.1.2:50000->192.168.1.3:22",
                },
            },
            "observer_heartbeat": {
                "capture_errors_observed": 0,
                "captures_completed": counter if counter is not None else index + 1,
                "operator_intervention_required_now": False,
                "ssh_errors_observed": 0,
            },
            "prior_capture": prior,
            "status": status,
            "transfer_completion_verified": False,
        }
        path = root / f"{series_auditor.PAIR_AUDIT_PREFIX}{current_suffix}.json"
        path.write_text(json.dumps(value) + "\n")
        return path

    def fixtures(self, root: Path) -> tuple[list[Path], list[dict]]:
        auditor = root / "auditor.py"
        auditor.write_text("# pinned auditor\n")
        manifest = root / "manifest.txt"
        manifest.write_text("# comment\nother/\nmember/\n")
        captures = [self.write_capture(root, index) for index in range(4)]
        audits = [
            self.write_pair(root, auditor, manifest, captures, index)
            for index in range(3)
        ]
        return audits, captures

    def mutate(self, path: Path, mutation) -> None:
        value = json.loads(path.read_text())
        mutation(value)
        path.write_text(json.dumps(value) + "\n")

    def test_valid_three_pair_series_is_contiguous_and_zero_hour(self):
        with tempfile.TemporaryDirectory() as temporary:
            audits, _captures = self.fixtures(Path(temporary))
            result = series_auditor.build_series(audits)
            chain = result["capture_chain"]
            self.assertEqual(chain["capture_count"], 4)
            self.assertEqual(chain["pair_audit_count"], 3)
            self.assertEqual(chain["source_observer_capture_counters"], [1, 2, 3])
            self.assertEqual(chain["total_elapsed_seconds"], 5400.0)
            self.assertEqual(
                chain["source_audio_hex_prefixes"], ["a00", "a80", "b00", "b80"]
            )
            self.assertEqual(result["manifest_series"]["top_level_member_transition_count"], 0)
            self.assertEqual(result["final_accepted_hours"], 0.0)
            self.assertFalse(result["transfer_completion_verified"])

    def test_reordered_pair_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            audits, _captures = self.fixtures(Path(temporary))
            with self.assertRaisesRegex(ValueError, "capture_counter_not_contiguous"):
                series_auditor.build_series([audits[1], audits[0], audits[2]])

    def test_duplicate_pair_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            audits, _captures = self.fixtures(Path(temporary))
            with self.assertRaisesRegex(ValueError, "duplicate_pair"):
                series_auditor.build_series([audits[0], audits[0]])

    def test_artifact_hash_drift_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            audits, _captures = self.fixtures(root)
            (root / self.IDS[2] / "k2_sender_endpoint.json").write_text("changed\n")
            with self.assertRaisesRegex(ValueError, "artifact_hash_mismatch"):
                series_auditor.build_series(audits)

    def test_adjacent_capture_summary_gap_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            audits, _captures = self.fixtures(Path(temporary))
            self.mutate(
                audits[1],
                lambda value: value["prior_capture"].update(source_path="/source/changed.wav"),
            )
            with self.assertRaisesRegex(ValueError, "capture_chain_gap"):
                series_auditor.build_series(audits)

    def test_adjacent_cursor_gap_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            audits, _captures = self.fixtures(Path(temporary))
            self.mutate(
                audits[1],
                lambda value: value["manifest_cursor"]["prior"].update(
                    relative_source_path="member/changed.wav"
                ),
            )
            with self.assertRaisesRegex(ValueError, "manifest_cursor_chain_gap"):
                series_auditor.build_series(audits)

    def test_process_identity_change_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            audits, _captures = self.fixtures(Path(temporary))
            self.mutate(
                audits[2],
                lambda value: value["observed_continuity"]["process_identity"].update(
                    k2_sender_pid=41
                ),
            )
            with self.assertRaisesRegex(ValueError, "process_identity_changed"):
                series_auditor.build_series(audits)

    def test_socket_identity_change_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            audits, _captures = self.fixtures(Path(temporary))

            def change(value):
                value["observed_continuity"]["socket_identity"] = {
                    "k2_endpoint": "192.168.1.3:22->192.168.1.2:50001",
                    "omac_endpoint": "192.168.1.2:50001->192.168.1.3:22",
                }

            self.mutate(audits[2], change)
            with self.assertRaisesRegex(ValueError, "socket_identity_changed"):
                series_auditor.build_series(audits)

    def test_observer_capture_counter_gap_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            audits, _captures = self.fixtures(Path(temporary))
            self.mutate(
                audits[1],
                lambda value: value["observer_heartbeat"].update(captures_completed=3),
            )
            with self.assertRaisesRegex(ValueError, "capture_counter_not_contiguous"):
                series_auditor.build_series(audits)

    def test_pair_interval_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            audits, _captures = self.fixtures(Path(temporary))
            self.mutate(
                audits[0],
                lambda value: value["observed_continuity"].update(
                    capture_interval_seconds=1.0
                ),
            )
            with self.assertRaisesRegex(ValueError, "continuity_contract_mismatch"):
                series_auditor.build_series(audits)

    def test_nonzero_pair_hours_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            audits, _captures = self.fixtures(Path(temporary))
            self.mutate(
                audits[0],
                lambda value: value.update(final_accepted_hours=1.0),
            )
            with self.assertRaisesRegex(ValueError, "not_zero"):
                series_auditor.build_series(audits)

    def test_wrong_audit_filename_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            audits, _captures = self.fixtures(root)
            wrong = root / "wrong.json"
            audits[0].rename(wrong)
            with self.assertRaisesRegex(ValueError, "filename_mismatch"):
                series_auditor.build_series([wrong])

    def test_atomic_writer_refuses_existing_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "series.json"
            series_auditor.write_json_atomic_create(output, {"value": 1})
            with self.assertRaises(FileExistsError):
                series_auditor.write_json_atomic_create(output, {"value": 2})
            self.assertEqual(json.loads(output.read_text()), {"value": 1})


if __name__ == "__main__":
    unittest.main()
