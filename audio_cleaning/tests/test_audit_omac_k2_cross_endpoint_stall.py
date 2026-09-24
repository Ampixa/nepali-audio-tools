from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
SCRIPT = SCRIPTS / "audit_omac_k2_cross_endpoint_stall.py"
SPEC = importlib.util.spec_from_file_location("cross_endpoint_audit", SCRIPT)
assert SPEC and SPEC.loader
cross_audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cross_audit)


class OmacK2CrossEndpointStallAuditTests(unittest.TestCase):
    source = "/Volumes/T9/asr_work/queryable/file.parquet"
    final = "/Users/omac/nepali_tts_10000h/k2_mirror/asr_work/queryable/file.parquet"
    partial = (
        "/Users/omac/nepali_tts_10000h/k2_mirror/asr_work/queryable/"
        ".rsync-partial/file.parquet"
    )

    def sender_audit(self) -> dict:
        return {
            "audit_version": "k2_sender_stall_audit_v1",
            "status": "verified_k2_sender_idle_with_source_fd_at_eof_and_empty_tcp_queues",
            "generated_at": "2026-07-16T23:46:00+00:00",
            "root_cause_status": "not_identified",
            "transfer_completion_verified": False,
            "final_accepted_hours": 0.0,
            "current_transfer_job_id": "current",
            "current_transfer_pid": 20,
            "active_attempt_number": 5,
            "attempts_completed": 4,
            "max_attempts": 64,
            "attempts_remaining": 60,
            "omac_receiver_rsync_pid": 30,
            "omac_receiver_ssh_pid": 31,
            "k2_sender_pid": 40,
            "k2_sender_parent_sshd_pid": 39,
            "source_file_path": self.source,
            "source_file_inode": 77,
            "source_file_size_bytes": 1000,
            "source_fd_offset_bytes": 1000,
        }

    def probe(self, captured_at: str, elapsed: str) -> str:
        return f"""captured_at={captured_at}
omac_host=omacs-MacBook-Pro.local
job_path=/Users/omac/jobs/current.json
worker_pid=20
receiver_pid=30
receiver_ssh_pid=31
[omac_job]
{{"job_id":"current","status":"running","pid":20,"attempts_completed":4,"max_attempts":64,"last_exit_code":12}}
[omac_processes]
20 10 {elapsed} 0:00.03 0.0 0.0 SN - 2352 /bin/sh transfer.sh
30 20 {elapsed} 0:11.30 0.0 0.1 SN - 88816 /usr/bin/rsync -a k2:/source/ /destination/
31 30 {elapsed} 0:00.49 0.0 0.0 SN - 13568 ssh k2 /usr/bin/rsync --server --sender
[omac_receiver_lsof]
COMMAND PID USER FD TYPE DEVICE OFFSET NODE NAME
rsync 30 omac 1w REG 1,18 340 88 /Users/omac/logs/current.log
[omac_ssh_tcp]
ssh 31 omac 3u IPv4 0x1 0t0 TCP 192.168.10.41:50000->192.168.10.30:22 (ESTABLISHED)
[omac_tcp_queue]
tcp4 0 0 192.168.10.41.50000 192.168.10.30.22 ESTABLISHED 1 2 3 4 ssh:31
[destination_final_stat]
missing path={self.final}
[destination_partial_stat]
size=900 mtime_epoch=100 inode=66 path={self.partial}
[k2_metadata]
captured_at={captured_at}
host=Khatra-Dev-Nepals-Mac-Studio.local
sender_pid=40
sender_ppid=39
[k2_processes]
39 38 {elapsed} 0:00.11 0.0 0.0 S - 29184 sshd: k2@notty 
40 39 {elapsed} 0:06.22 0.0 0.1 SNs - 38448 /usr/bin/rsync --server --sender {self.source}
[k2_sender_lsof]
COMMAND PID USER FD TYPE DEVICE OFFSET NODE NAME
rsync.sam 40 k2 3r REG 1,28 1000 77 {self.source}
[k2_parent_tcp]
sshd 39 k2 4u IPv4 0x2 0t0 TCP 192.168.10.30:22->192.168.10.41:50000 (ESTABLISHED)
[k2_tcp_queue]
tcp4 0 0 192.168.10.30.22 192.168.10.41.50000 ESTABLISHED 1 2 39
[source_stat]
size=1000 mtime_epoch=100 inode=77 path={self.source}
"""

    def run_fixture(self, mutate_sender=None, mutate_before=None, mutate_after=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        sender_value = self.sender_audit()
        before_text = self.probe("2026-07-16T23:47:02Z", "23:21")
        after_text = self.probe("2026-07-16T23:48:47Z", "25:06")
        if mutate_sender:
            mutate_sender(sender_value)
        if mutate_before:
            before_text = mutate_before(before_text)
        if mutate_after:
            after_text = mutate_after(after_text)
        sender = root / "sender.json"
        before = root / "before.txt"
        after = root / "after.txt"
        sender.write_text(json.dumps(sender_value), encoding="utf-8")
        before.write_text(before_text, encoding="utf-8")
        after.write_text(after_text, encoding="utf-8")
        return cross_audit.audit(sender, before, after, root / "audit.json")

    def test_stable_cross_endpoint_stall_passes_fail_closed(self):
        result = self.run_fixture()
        self.assertEqual(result["status"], cross_audit.STATUS)
        self.assertEqual(result["observation_interval_sec"], 105.0)
        self.assertEqual(result["destination_partial_size_bytes"], 900)
        self.assertEqual(result["destination_partial_missing_bytes"], 100)
        self.assertEqual(result["receiver_open_payload_regular_file_count"], 0)
        self.assertEqual(result["root_cause_status"], "not_identified")
        self.assertFalse(result["transfer_completion_verified"])
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_receiver_pid_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "receiver_identity_changed"):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    "receiver_pid=30", "receiver_pid=32"
                )
                .replace("30 20 25:06", "32 20 25:06")
                .replace("31 30 25:06", "31 32 25:06")
                .replace("rsync 30 omac", "rsync 32 omac")
            )

    def test_receiver_cpu_advance_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "receiver_cpu_time_advanced"):
            self.run_fixture(
                mutate_after=lambda value: value.replace("0:11.30", "0:11.31")
            )

    def test_sender_cpu_advance_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "sender_cpu_time_advanced"):
            self.run_fixture(
                mutate_after=lambda value: value.replace("0:06.22", "0:06.23")
            )

    def test_partial_growth_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "partial_stat_changed"):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    "size=900 mtime_epoch=100 inode=66", "size=901 mtime_epoch=101 inode=66"
                )
            )

    def test_destination_final_appearance_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "destination_final_is_not_missing"):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    f"missing path={self.final}",
                    f"size=1000 mtime_epoch=100 inode=55 path={self.final}",
                )
            )

    def test_receiver_payload_fd_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "receiver_payload_regular_fd_open"):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    "[omac_ssh_tcp]",
                    f"rsync 30 omac 6w REG 1,18 900 66 {self.partial}\n[omac_ssh_tcp]",
                )
            )

    def test_omac_nonempty_queue_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_omac_socket_queue_nonzero"):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    "tcp4 0 0 192.168.10.41.50000", "tcp4 0 1 192.168.10.41.50000"
                )
            )

    def test_cross_endpoint_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_cross_endpoint_mismatch"):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    "192.168.10.30.22 192.168.10.41.50000 ESTABLISHED 1 2 39",
                    "192.168.10.30.22 192.168.10.41.50001 ESTABLISHED 1 2 39",
                ).replace(
                    "192.168.10.30:22->192.168.10.41:50000 (ESTABLISHED)",
                    "192.168.10.30:22->192.168.10.41:50001 (ESTABLISHED)",
                )
            )

    def test_source_fd_before_eof_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_source_fd_not_at_eof"):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    f"3r REG 1,28 1000 77 {self.source}",
                    f"3r REG 1,28 999 77 {self.source}",
                )
            )

    def test_prior_sender_binding_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "sender_audit_binding_mismatch"):
            self.run_fixture(
                mutate_sender=lambda value: value.update({"k2_sender_pid": 41})
            )


if __name__ == "__main__":
    unittest.main()
