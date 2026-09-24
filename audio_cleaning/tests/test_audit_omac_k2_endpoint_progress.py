from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).parents[1]
    / "scripts"
    / "audit_omac_k2_endpoint_progress.py"
)
SPEC = importlib.util.spec_from_file_location("endpoint_progress_auditor", SCRIPT)
assert SPEC and SPEC.loader
auditor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(auditor)


class EndpointProgressAuditorTests(unittest.TestCase):
    def endpoint_pair(
        self,
        *,
        captured_at: str,
        prefix: str,
        source_path: str,
        destination_path: str,
        port: int = 50000,
        sender_pid: int = 40,
        final_hours: float = 0.0,
    ) -> tuple[dict, dict]:
        zero_fields = {
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": final_hours,
            "transfer_completion_verified": False,
        }
        omac = {
            **zero_fields,
            "active_destination_files": [
                {
                    "audio_hex_prefix": prefix,
                    "fd": "4u",
                    "inode": 11,
                    "offset": 100,
                    "path": destination_path,
                }
            ],
            "captured_at": captured_at,
            "file_probe_exit_code": 0,
            "host": "omac.local",
            "observation_version": auditor.OMAC_OBSERVATION_VERSION,
            "processes": {
                "receiver_parent": {
                    "live": True,
                    "pid": 30,
                    "ppid": 20,
                    "state": "SN",
                },
                "receiver_child": {
                    "live": True,
                    "pid": 32,
                    "ppid": 30,
                    "state": "SN",
                },
                "ssh_client": {
                    "live": True,
                    "pid": 31,
                    "ppid": 30,
                    "state": "SN",
                },
            },
            "remote_action": "read_only_process_socket_and_open_file_observation",
            "socket": {
                "local": f"192.168.1.2:{port}",
                "remote": "192.168.1.3:22",
                "state": "ESTABLISHED",
            },
            "socket_probe_exit_code": 0,
            "status": "captured_live_omac_receiver_endpoint",
        }
        k2 = {
            **zero_fields,
            "active_source_files": [
                {
                    "audio_hex_prefix": prefix,
                    "fd": "3r",
                    "inode": 22,
                    "offset": 200,
                    "path": source_path,
                }
            ],
            "captured_at": captured_at,
            "file_probe_exit_code": 0,
            "host": "k2.local",
            "observation_version": auditor.K2_OBSERVATION_VERSION,
            "processes": {
                "sender_parent": {
                    "live": True,
                    "pid": 39,
                    "ppid": 38,
                    "state": "S",
                },
                "sender": {
                    "live": True,
                    "pid": sender_pid,
                    "ppid": 39,
                    "state": "SNs",
                },
            },
            "remote_action": "read_only_process_socket_and_open_file_observation",
            "socket": {
                "local": "192.168.1.3:22",
                "remote": f"192.168.1.2:{port}",
                "state": "ESTABLISHED",
            },
            "socket_probe_exit_code": 0,
            "status": "captured_live_k2_sender_endpoint",
        }
        return omac, k2

    def write_capture(
        self,
        root: Path,
        capture_id: str,
        *,
        captured_at: str,
        prefix: str,
        source_path: str,
        destination_path: str,
        port: int = 50000,
        sender_pid: int = 40,
        final_hours: float = 0.0,
    ) -> Path:
        capture_dir = root / capture_id
        capture_dir.mkdir()
        omac, k2 = self.endpoint_pair(
            captured_at=captured_at,
            prefix=prefix,
            source_path=source_path,
            destination_path=destination_path,
            port=port,
            sender_pid=sender_pid,
            final_hours=final_hours,
        )
        omac_path = capture_dir / "omac_receiver_endpoint.json"
        k2_path = capture_dir / "k2_sender_endpoint.json"
        omac_path.write_text(json.dumps(omac) + "\n", encoding="utf-8")
        k2_path.write_text(json.dumps(k2) + "\n", encoding="utf-8")
        receipt = {
            "artifacts": {
                "omac_receiver_endpoint": {
                    "path": str(omac_path.resolve()),
                    "sha256": hashlib.sha256(omac_path.read_bytes()).hexdigest(),
                },
                "k2_sender_endpoint": {
                    "path": str(k2_path.resolve()),
                    "sha256": hashlib.sha256(k2_path.read_bytes()).hexdigest(),
                },
            },
            "candidate_audio_hours": 0.0,
            "capture_attempt": 1,
            "capture_id": capture_id,
            "capture_version": auditor.CAPTURE_VERSION,
            "captured_at": captured_at,
            "counted_hours": 0.0,
            "endpoint_binding": {
                "capture_separation_seconds": 0.0,
                "destination_audio_hex_prefix": prefix,
                "destination_path": destination_path,
                "k2_endpoint": f"192.168.1.3:22->192.168.1.2:{port}",
                "omac_endpoint": f"192.168.1.2:{port}->192.168.1.3:22",
                "source_audio_hex_prefix": prefix,
                "source_path": source_path,
            },
            "final_accepted_hours": 0.0,
            "remote_action": "read_only_process_socket_and_open_file_observation",
            "status": "captured_live_cross_endpoint_binding",
            "transfer_completion_verified": False,
        }
        (capture_dir / "capture_receipt.json").write_text(
            json.dumps(receipt) + "\n", encoding="utf-8"
        )
        return capture_dir

    def write_heartbeat(self, root: Path, current: Path) -> Path:
        receipt_path = current / "capture_receipt.json"
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        heartbeat = {
            "candidate_audio_hours": 0.0,
            "capture_errors_observed": 0,
            "captures_completed": 2,
            "configuration": {
                "destination_root": "/destination",
                "k2_sender_parent_pid": 39,
                "k2_sender_pid": 40,
                "omac_receiver_child_pid": 32,
                "omac_receiver_parent_pid": 30,
                "omac_ssh_client_pid": 31,
                "omac_transfer_pid": 20,
                "source_root": "/source",
            },
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
            "last_capture_id": current.name,
            "last_capture_receipt": str(receipt_path.resolve()),
            "last_capture_receipt_sha256": hashlib.sha256(
                receipt_path.read_bytes()
            ).hexdigest(),
            "last_destination_audio_hex_prefix": receipt["endpoint_binding"][
                "destination_audio_hex_prefix"
            ],
            "last_source_audio_hex_prefix": receipt["endpoint_binding"][
                "source_audio_hex_prefix"
            ],
            "observer_version": auditor.OBSERVER_VERSION,
            "operator_intervention_required_now": False,
            "polls_completed": 50,
            "ssh_errors_observed": 0,
            "status": "waiting_for_capture_interval_or_rollover",
            "updated_at": receipt["captured_at"],
        }
        path = root / "heartbeat.json"
        path.write_text(json.dumps(heartbeat) + "\n", encoding="utf-8")
        return path

    def fixtures(self, root: Path) -> argparse.Namespace:
        prior = self.write_capture(
            root,
            "capture_20260724T060000Z",
            captured_at="2026-07-24T06:00:00+00:00",
            prefix="a80",
            source_path="/source/member/audio/a80/a.wav",
            destination_path="/destination/member/audio/a80/.a.wav.tmp",
        )
        current = self.write_capture(
            root,
            "capture_20260724T063000Z",
            captured_at="2026-07-24T06:30:00+00:00",
            prefix="b90",
            source_path="/source/member/audio/b90/b.wav",
            destination_path="/destination/member/audio/b90/.b.wav.tmp",
        )
        manifest = root / "manifest.txt"
        manifest.write_text("# comment\nother/\nmember/\n", encoding="utf-8")
        heartbeat = self.write_heartbeat(root, current)
        return argparse.Namespace(
            prior_capture_dir=prior,
            current_capture_dir=current,
            observer_heartbeat=heartbeat,
            manifest=manifest,
            source_root="/source",
            output=root / "audit.json",
        )

    def rewrite_heartbeat(self, path: Path, mutation) -> None:
        value = json.loads(path.read_text(encoding="utf-8"))
        mutation(value)
        path.write_text(json.dumps(value) + "\n", encoding="utf-8")

    def rewrite_receipt(self, capture_dir: Path, mutation) -> None:
        path = capture_dir / "capture_receipt.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        mutation(value)
        path.write_text(json.dumps(value) + "\n", encoding="utf-8")

    def test_valid_change_maps_manifest_and_keeps_zero_hours(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            result = auditor.build_audit(args)
            self.assertEqual(result["status"], "validated_same_process_endpoint_change")
            self.assertEqual(
                result["manifest_cursor"]["current"]["data_entry_ordinal"], 2
            )
            self.assertFalse(result["manifest_cursor"]["member_changed"])
            self.assertTrue(
                result["observed_continuity"]["same_transfer_process_ids_observed"]
            )
            self.assertEqual(result["final_accepted_hours"], 0.0)
            self.assertFalse(result["transfer_completion_verified"])

    def test_atomic_writer_refuses_existing_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / "audit.json"
            auditor.write_json_atomic_create(output, {"value": 1})
            with self.assertRaises(FileExistsError):
                auditor.write_json_atomic_create(output, {"value": 2})
            self.assertEqual(json.loads(output.read_text()), {"value": 1})

    def test_receipt_artifact_hash_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            endpoint = args.current_capture_dir / "k2_sender_endpoint.json"
            endpoint.write_text("{}\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "artifact_hash_mismatch"):
                auditor.build_audit(args)

    def test_receipt_remote_action_must_remain_read_only(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            self.rewrite_receipt(
                args.current_capture_dir,
                lambda value: value.update(remote_action="write"),
            )
            with self.assertRaisesRegex(ValueError, "receipt_contract_mismatch"):
                auditor.build_audit(args)

    def test_receipt_must_follow_endpoint_probes(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            self.rewrite_receipt(
                args.current_capture_dir,
                lambda value: value.update(
                    captured_at="2026-07-24T06:29:59+00:00"
                ),
            )
            with self.assertRaisesRegex(ValueError, "timestamp_order_mismatch"):
                auditor.build_audit(args)

    def test_process_identity_change_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = self.fixtures(root)
            changed = self.write_capture(
                root,
                "capture_20260724T064000Z",
                captured_at="2026-07-24T06:40:00+00:00",
                prefix="c00",
                source_path="/source/member/audio/c00/c.wav",
                destination_path="/destination/member/audio/c00/.c.wav.tmp",
                sender_pid=41,
            )
            args.current_capture_dir = changed
            args.observer_heartbeat = self.write_heartbeat(root, changed)
            with self.assertRaisesRegex(ValueError, "process_identity_changed"):
                auditor.build_audit(args)

    def test_socket_identity_change_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = self.fixtures(root)
            changed = self.write_capture(
                root,
                "capture_20260724T064000Z",
                captured_at="2026-07-24T06:40:00+00:00",
                prefix="c00",
                source_path="/source/member/audio/c00/c.wav",
                destination_path="/destination/member/audio/c00/.c.wav.tmp",
                port=50001,
            )
            args.current_capture_dir = changed
            args.observer_heartbeat = self.write_heartbeat(root, changed)
            with self.assertRaisesRegex(ValueError, "socket_identity_changed"):
                auditor.build_audit(args)

    def test_capture_order_must_increase(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = self.fixtures(root)
            args.prior_capture_dir, args.current_capture_dir = (
                args.current_capture_dir,
                args.prior_capture_dir,
            )
            args.observer_heartbeat = self.write_heartbeat(
                root, args.current_capture_dir
            )
            with self.assertRaisesRegex(ValueError, "order_not_strictly_increasing"):
                auditor.build_audit(args)

    def test_source_path_outside_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = self.fixtures(root)
            changed = self.write_capture(
                root,
                "capture_20260724T064000Z",
                captured_at="2026-07-24T06:40:00+00:00",
                prefix="c00",
                source_path="/wrong/member/audio/c00/c.wav",
                destination_path="/destination/member/audio/c00/.c.wav.tmp",
            )
            args.current_capture_dir = changed
            args.observer_heartbeat = self.write_heartbeat(root, changed)
            with self.assertRaisesRegex(ValueError, "source_path_outside_root"):
                auditor.build_audit(args)

    def test_duplicate_manifest_member_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            args.manifest.write_text("member/\nmember/\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "manifest_member_match_count_2"):
                auditor.build_audit(args)

    def test_observer_receipt_hash_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            self.rewrite_heartbeat(
                args.observer_heartbeat,
                lambda value: value.update(last_capture_receipt_sha256="0" * 64),
            )
            with self.assertRaisesRegex(ValueError, "current_capture_binding_mismatch"):
                auditor.build_audit(args)

    def test_observer_errors_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            self.rewrite_heartbeat(
                args.observer_heartbeat,
                lambda value: value.update(capture_errors_observed=1),
            )
            with self.assertRaisesRegex(ValueError, "error_or_count_contract"):
                auditor.build_audit(args)

    def test_observer_source_root_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            self.rewrite_heartbeat(
                args.observer_heartbeat,
                lambda value: value["configuration"].update(source_root="/wrong"),
            )
            with self.assertRaisesRegex(ValueError, "path_root_mismatch"):
                auditor.build_audit(args)

    def test_observer_heartbeat_must_follow_current_capture(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            self.rewrite_heartbeat(
                args.observer_heartbeat,
                lambda value: value.update(
                    updated_at="2026-07-24T06:29:59+00:00"
                ),
            )
            with self.assertRaisesRegex(ValueError, "predates_current_capture"):
                auditor.build_audit(args)

    def test_file_path_prefix_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = self.fixtures(root)
            changed = self.write_capture(
                root,
                "capture_20260724T064000Z",
                captured_at="2026-07-24T06:40:00+00:00",
                prefix="wrong",
                source_path="/source/member/audio/c00/c.wav",
                destination_path="/destination/member/audio/c00/.c.wav.tmp",
            )
            args.current_capture_dir = changed
            args.observer_heartbeat = self.write_heartbeat(root, changed)
            with self.assertRaisesRegex(ValueError, "path_prefix_mismatch"):
                auditor.build_audit(args)

    def test_nonzero_endpoint_hours_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = self.fixtures(root)
            changed = self.write_capture(
                root,
                "capture_20260724T064000Z",
                captured_at="2026-07-24T06:40:00+00:00",
                prefix="c00",
                source_path="/source/member/audio/c00/c.wav",
                destination_path="/destination/member/audio/c00/.c.wav.tmp",
                final_hours=1.0,
            )
            args.current_capture_dir = changed
            args.observer_heartbeat = self.write_heartbeat(root, changed)
            with self.assertRaisesRegex(ValueError, "final_accepted_hours_not_zero"):
                auditor.build_audit(args)

    def test_stationary_paths_are_valid_but_not_progress(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            args = self.fixtures(root)
            prior_receipt = json.loads(
                (args.prior_capture_dir / "capture_receipt.json").read_text()
            )
            binding = prior_receipt["endpoint_binding"]
            stationary = self.write_capture(
                root,
                "capture_20260724T064000Z",
                captured_at="2026-07-24T06:40:00+00:00",
                prefix=binding["source_audio_hex_prefix"],
                source_path=binding["source_path"],
                destination_path=binding["destination_path"],
            )
            args.current_capture_dir = stationary
            args.observer_heartbeat = self.write_heartbeat(root, stationary)
            result = auditor.build_audit(args)
            self.assertEqual(
                result["status"],
                "validated_same_process_endpoint_observation_without_path_change",
            )
            self.assertFalse(
                result["observed_continuity"]["source_path_changed"]
            )

    def test_unexpected_capture_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            (args.current_capture_dir / "extra.json").write_text("{}\n")
            with self.assertRaisesRegex(ValueError, "capture_file_set_mismatch"):
                auditor.build_audit(args)

    def test_build_does_not_mutate_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = self.fixtures(Path(temporary))
            before = {
                path: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in (
                    args.prior_capture_dir / "capture_receipt.json",
                    args.current_capture_dir / "capture_receipt.json",
                    args.observer_heartbeat,
                    args.manifest,
                )
            }
            auditor.build_audit(copy.copy(args))
            after = {
                path: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in before
            }
            self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
