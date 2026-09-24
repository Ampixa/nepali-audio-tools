from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
SCRIPT = SCRIPTS / "audit_k2_sender_stall.py"
SPEC = importlib.util.spec_from_file_location("audit_k2_sender_stall", SCRIPT)
assert SPEC and SPEC.loader
sender_audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sender_audit)


class K2SenderStallAuditTests(unittest.TestCase):
    source = "/Volumes/T9/asr_work/queryable/file.parquet"

    def binding(self) -> str:
        return f"""omac_captured_at=2026-07-16T23:24:48Z
omac_host=omacs-MacBook-Pro.local
[omac_job]
{{"job_id":"current","status":"running","pid":20,"attempts_completed":4,"max_attempts":64}}
[omac_processes]
20 10 02:07:51 0:00.03 0.0 0.0 SN 2352 /bin/sh transfer.sh
30 20 01:07 0:11.30 0.0 0.1 SN 88816 /usr/bin/rsync -a k2:/source/ /destination/
31 30 01:07 0:00.48 0.0 0.0 SN 13568 ssh k2 /usr/bin/rsync --server --sender
[k2_probe]
captured_at=2026-07-16T23:24:48Z
host=Khatra-Dev-Nepals-Mac-Studio.local
sender_pid=40
sender_ppid=39
[sender_processes]
39 38 01:07 0:00.09 0.0 0.0 S 29184 sshd: k2@notty 
40 39 01:07 0:06.22 0.0 0.1 SNs 38448 /usr/bin/rsync --server --sender /Volumes/T9/asr_work/
[sender_lsof]
rsync.sam 40 k2 3r REG 1,28 1000 77 {self.source}
[sender_parent_lsof]
sshd 39 k2 4u IPv4 0x1 0t0 TCP 192.168.10.30:22->192.168.10.41:50000 (ESTABLISHED)
[omac_tcp]
tcp4 0 0 192.168.10.30.22 192.168.10.41.50000 ESTABLISHED 1 2 39
[source_stat]
size=1000 mtime_epoch=100 path={self.source}
"""

    def probe(self, captured_at: str, elapsed: str) -> str:
        return f"""captured_at={captured_at}
host=Khatra-Dev-Nepals-Mac-Studio.local
sender_pid=40
sender_ppid=39
[sender_processes]
39 38 {elapsed} 0:00.09 0.0 0.0 S - 29184 sshd: k2@notty 
40 39 {elapsed} 0:06.22 0.0 0.1 SNs - 38448 /usr/bin/rsync --server --sender /Volumes/T9/asr_work/
[sender_offsets]
COMMAND PID USER FD TYPE DEVICE OFFSET NODE NAME
rsync.sam 40 k2 3r REG 1,28 1000 77 {self.source}
[sender_parent_tcp]
sshd 39 k2 4u IPv4 0x1 0t0 TCP 192.168.10.30:22->192.168.10.41:50000 (ESTABLISHED)
[sender_tcp_queue]
tcp4 0 0 192.168.10.30.22 192.168.10.41.50000 ESTABLISHED 1 2 39
[source_file_stat]
size=1000 mtime_epoch=100 inode=77 path={self.source}
"""

    def run_fixture(self, mutate_binding=None, mutate_before=None, mutate_after=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        binding_text = self.binding()
        before_text = self.probe("2026-07-16T23:25:22Z", "01:41")
        after_text = self.probe("2026-07-16T23:26:51Z", "03:10")
        if mutate_binding:
            binding_text = mutate_binding(binding_text)
        if mutate_before:
            before_text = mutate_before(before_text)
        if mutate_after:
            after_text = mutate_after(after_text)
        binding = root / "binding.txt"
        before = root / "before.txt"
        after = root / "after.txt"
        binding.write_text(binding_text, encoding="utf-8")
        before.write_text(before_text, encoding="utf-8")
        after.write_text(after_text, encoding="utf-8")
        return sender_audit.audit(binding, before, after, root / "audit.json")

    def test_idle_sender_at_eof_passes_fail_closed(self):
        result = self.run_fixture()
        self.assertEqual(
            result["status"],
            "verified_k2_sender_idle_with_source_fd_at_eof_and_empty_tcp_queues",
        )
        self.assertEqual(result["active_attempt_number"], 5)
        self.assertEqual(result["source_fd_offset_bytes"], 1000)
        self.assertTrue(result["source_fd_at_eof"])
        self.assertEqual(result["root_cause_status"], "not_identified")
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_sender_pid_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_sender_identity_changed"):
            self.run_fixture(
                mutate_after=lambda value: value.replace("sender_pid=40", "sender_pid=41")
            )

    def test_sender_cpu_advance_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "sender_cpu_time_advanced"):
            self.run_fixture(
                mutate_after=lambda value: value.replace("0:06.22", "0:06.23")
            )

    def test_source_fd_not_at_eof_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_source_fd_not_at_eof"):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    f"1,28 1000 77 {self.source}", f"1,28 999 77 {self.source}"
                )
            )

    def test_nonempty_sender_queue_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_sender_socket_queue_nonzero"):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    "tcp4 0 0 192.168.10.30.22", "tcp4 0 1 192.168.10.30.22"
                )
            )

    def test_source_file_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "source_file_changed"):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    "mtime_epoch=100", "mtime_epoch=101"
                )
            )

    def test_receiver_process_chain_is_required(self):
        with self.assertRaisesRegex(ValueError, "binding_receiver_ssh_count_mismatch"):
            self.run_fixture(
                mutate_binding=lambda value: value.replace("31 30", "31 99")
            )

    def test_observation_window_is_bounded(self):
        with self.assertRaisesRegex(ValueError, "observation_interval_out_of_bounds"):
            self.run_fixture(
                mutate_after=lambda value: value.replace("23:26:51Z", "23:35:51Z")
            )


if __name__ == "__main__":
    unittest.main()
