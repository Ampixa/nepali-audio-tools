from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace


SCRIPT = (
    Path(__file__).parents[1] / "scripts" / "capture_omac_k2_active_endpoints.py"
)
SPEC = importlib.util.spec_from_file_location("active_endpoints", SCRIPT)
assert SPEC and SPEC.loader
active_endpoints = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(active_endpoints)


class ActiveEndpointCaptureTests(unittest.TestCase):
    def omac(self) -> dict:
        return {
            "active_destination_files": [
                {
                    "audio_hex_prefix": "a80",
                    "fd": "4u",
                    "inode": 11,
                    "offset": 100,
                    "path": "/destination/audio/a80/.file.wav.tmp",
                }
            ],
            "candidate_audio_hours": 0.0,
            "captured_at": "2026-07-24T05:50:00+00:00",
            "counted_hours": 0.0,
            "file_probe_exit_code": 0,
            "final_accepted_hours": 0.0,
            "host": "omac.local",
            "observation_version": active_endpoints.OMAC_OBSERVATION_VERSION,
            "processes": {
                "receiver_parent": {
                    "elapsed": "04:00:00",
                    "live": True,
                    "pid": 30,
                    "ppid": 20,
                    "rss_kib": 100,
                    "state": "SN",
                },
                "ssh_client": {
                    "elapsed": "04:00:00",
                    "live": True,
                    "pid": 31,
                    "ppid": 30,
                    "rss_kib": 100,
                    "state": "SN",
                },
                "receiver_child": {
                    "elapsed": "04:00:00",
                    "live": True,
                    "pid": 32,
                    "ppid": 30,
                    "rss_kib": 100,
                    "state": "SN",
                },
            },
            "remote_action": "read_only_process_socket_and_open_file_observation",
            "socket": {
                "local": "192.168.1.2:50000",
                "remote": "192.168.1.3:22",
                "state": "ESTABLISHED",
            },
            "socket_probe_exit_code": 0,
            "status": "captured_live_omac_receiver_endpoint",
            "transfer_completion_verified": False,
        }

    def k2(self) -> dict:
        return {
            "active_source_files": [
                {
                    "audio_hex_prefix": "a80",
                    "fd": "3r",
                    "inode": 22,
                    "offset": 200,
                    "path": "/source/audio/a80/file.wav",
                }
            ],
            "candidate_audio_hours": 0.0,
            "captured_at": "2026-07-24T05:50:01+00:00",
            "counted_hours": 0.0,
            "file_probe_exit_code": 0,
            "final_accepted_hours": 0.0,
            "host": "k2.local",
            "observation_version": active_endpoints.K2_OBSERVATION_VERSION,
            "processes": {
                "sender": {
                    "elapsed": "04:00:01",
                    "live": True,
                    "pid": 40,
                    "ppid": 39,
                    "rss_kib": 100,
                    "state": "SNs",
                },
                "sender_parent": {
                    "elapsed": "04:00:01",
                    "live": True,
                    "pid": 39,
                    "ppid": 38,
                    "rss_kib": 100,
                    "state": "S",
                },
            },
            "remote_action": "read_only_process_socket_and_open_file_observation",
            "socket": {
                "local": "192.168.1.3:22",
                "remote": "192.168.1.2:50000",
                "state": "ESTABLISHED",
            },
            "socket_probe_exit_code": 0,
            "status": "captured_live_k2_sender_endpoint",
            "transfer_completion_verified": False,
        }

    def validation_args(self) -> dict:
        return {
            "receiver_parent_pid": 30,
            "ssh_client_pid": 31,
            "receiver_child_pid": 32,
            "transfer_pid": 20,
            "sender_pid": 40,
            "sender_parent_pid": 39,
            "destination_root": "/destination",
            "source_root": "/source",
            "max_cross_host_skew_sec": 15.0,
        }

    def run_args(self, output_dir: Path) -> SimpleNamespace:
        return SimpleNamespace(
            output_dir=str(output_dir),
            capture_id="capture_20260724T055000Z",
            omac_host="omac",
            k2_host="k2",
            ssh_bin="ssh",
            ssh_timeout_sec=45.0,
            max_cross_host_skew_sec=15.0,
            max_capture_attempts=2,
            retry_delay_sec=0.0,
            omac_transfer_pid=20,
            omac_receiver_parent_pid=30,
            omac_ssh_client_pid=31,
            omac_receiver_child_pid=32,
            k2_sender_parent_pid=39,
            k2_sender_pid=40,
            destination_root="/destination",
            source_root="/source",
        )

    def test_valid_pair_returns_sanitized_binding(self):
        result = active_endpoints.validate_endpoint_pair(
            self.omac(), self.k2(), **self.validation_args()
        )
        self.assertEqual(result["capture_separation_seconds"], 1.0)
        self.assertEqual(result["destination_audio_hex_prefix"], "a80")
        self.assertEqual(
            result["omac_endpoint"], "192.168.1.2:50000->192.168.1.3:22"
        )

    def test_socket_mismatch_is_rejected(self):
        k2 = self.k2()
        k2["socket"]["remote"] = "192.168.1.2:50001"
        with self.assertRaisesRegex(ValueError, "cross_endpoint_socket_mismatch"):
            active_endpoints.validate_endpoint_pair(
                self.omac(), k2, **self.validation_args()
            )

    def test_process_identity_mismatch_is_rejected(self):
        omac = self.omac()
        omac["processes"]["receiver_parent"]["pid"] = 99
        with self.assertRaisesRegex(ValueError, "omac_receiver_parent_process_mismatch"):
            active_endpoints.validate_endpoint_pair(
                omac, self.k2(), **self.validation_args()
            )

    def test_source_fd_must_be_read_only(self):
        k2 = self.k2()
        k2["active_source_files"][0]["fd"] = "3u"
        with self.assertRaisesRegex(ValueError, "k2_source_fd_not_read_only"):
            active_endpoints.validate_endpoint_pair(
                self.omac(), k2, **self.validation_args()
            )

    def test_nonzero_hours_are_rejected(self):
        omac = self.omac()
        omac["final_accepted_hours"] = 1.0
        with self.assertRaisesRegex(ValueError, "omac_final_accepted_hours_nonzero"):
            active_endpoints.validate_endpoint_pair(
                omac, self.k2(), **self.validation_args()
            )

    def test_cross_host_skew_is_bounded(self):
        k2 = self.k2()
        k2["captured_at"] = "2026-07-24T05:51:00+00:00"
        with self.assertRaisesRegex(ValueError, "cross_host_capture_skew_excessive"):
            active_endpoints.validate_endpoint_pair(
                self.omac(), k2, **self.validation_args()
            )

    def test_run_capture_writes_atomic_hash_receipt(self):
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "capture"

            def capture(ssh_bin, host, config, timeout):
                return copy.deepcopy(
                    self.omac() if config["mode"] == "omac" else self.k2()
                )

            receipt = active_endpoints.run_capture(
                self.run_args(output_dir), capture_fn=capture
            )
            receipt_path = output_dir / "capture_receipt.json"
            self.assertTrue(receipt_path.is_file())
            self.assertEqual(receipt["capture_attempt"], 1)
            self.assertEqual(receipt["final_accepted_hours"], 0.0)
            self.assertFalse(receipt["transfer_completion_verified"])
            for artifact in receipt["artifacts"].values():
                path = Path(artifact["path"])
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                self.assertEqual(digest, artifact["sha256"])
            serialized = json.dumps(receipt)
            self.assertNotIn("command", serialized)
            self.assertNotIn(".ssh", serialized)

    def test_transient_probe_failure_is_retried(self):
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "capture"
            values = [RuntimeError("between files"), self.omac(), self.k2()]

            def capture(ssh_bin, host, config, timeout):
                value = values.pop(0)
                if isinstance(value, Exception):
                    raise value
                return copy.deepcopy(value)

            receipt = active_endpoints.run_capture(
                self.run_args(output_dir), capture_fn=capture
            )
            self.assertEqual(receipt["capture_attempt"], 2)
            self.assertEqual(values, [])

    def test_existing_output_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary) / "capture"
            output_dir.mkdir()
            with self.assertRaisesRegex(FileExistsError, "already exists"):
                active_endpoints.run_capture(
                    self.run_args(output_dir),
                    capture_fn=lambda *args: self.omac(),
                )


if __name__ == "__main__":
    unittest.main()
