from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
SCRIPT = SCRIPTS / "audit_omac_transport_stall.py"
SPEC = importlib.util.spec_from_file_location("audit_omac_transport_stall", SCRIPT)
assert SPEC and SPEC.loader
transport_audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(transport_audit)


class OmacTransportStallAuditTests(unittest.TestCase):
    def probe(self, captured_at: str, elapsed: str) -> str:
        return f"""captured_at={captured_at}
host=omacs-MacBook-Pro.local
[job]
{{"status":"running","attempts_completed":2,"max_attempts":64,"last_exit_code":12}}
[processes]
100 1 01:18:34 0:00.02 0.0 0.0 SN 2272 /bin/sh /control/transfer_k2_to_omac_next.sh
200 100 {elapsed} 0:10.82 0.0 0.1 SN 88784 /usr/bin/rsync -a k2@192.168.10.30:/source/ /Users/omac/nepali_tts_10000h/k2_mirror/asr_work/
201 200 {elapsed} 0:00.46 0.0 0.0 SN 15552 ssh k2@192.168.10.30 /usr/bin/rsync --server --sender /source/
[rsync_lsof]
COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME
rsync   200 omac txt REG 1,18 918848 1 /usr/bin/rsync
rsync   200 omac 1w REG 1,18 190 2 /Users/omac/nepali_tts_10000h/logs/transfer.log
rsync   200 omac 4r DIR 1,18 352 3 /Users/omac/nepali_tts_10000h/k2_mirror/asr_work
[ssh_lsof]
ssh 201 omac 3u IPv4 0x1 0t0 TCP 192.168.10.41:57815->192.168.10.30:22 (ESTABLISHED)
[k2_tcp]
tcp4 0 0 192.168.10.41.57815 192.168.10.30.22 ESTABLISHED 1 2 ssh:201
[log_stat]
size=190 mtime_epoch=1000
[partial_dir]
size=96 mtime_epoch=900 path=/Users/omac/nepali_tts_10000h/k2_mirror/asr_work/.rsync-partial
[log_tail]
[2026-07-16T22:19:05Z] attempt 3 of 64
"""

    def run_fixture(self, mutate_before=None, mutate_after=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        before_text = self.probe("2026-07-16T22:35:31Z", "16:26")
        after_text = self.probe("2026-07-16T22:36:54Z", "17:49").replace(
            "01:18:34", "01:19:57"
        )
        if mutate_before:
            before_text = mutate_before(before_text)
        if mutate_after:
            after_text = mutate_after(after_text)
        before = root / "before.txt"
        after = root / "after.txt"
        before.write_text(before_text, encoding="utf-8")
        after.write_text(after_text, encoding="utf-8")
        return transport_audit.audit(
            before,
            after,
            root / "audit.json",
            "/Users/omac/nepali_tts_10000h/k2_mirror/asr_work",
            "192.168.10.30.22",
        )

    def test_idle_established_wait_passes_without_root_cause_claim(self):
        result = self.run_fixture()
        self.assertEqual(
            result["status"],
            "verified_established_idle_wait_upstream_of_omac_payload_write",
        )
        self.assertEqual(result["observation_interval_sec"], 83.0)
        self.assertEqual(result["active_attempt_number"], 3)
        self.assertEqual(result["root_cause_status"], "not_identified")
        self.assertEqual(result["open_destination_payload_regular_file_count"], 0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_rsync_cpu_advance_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "rsync_cpu_time_advanced"):
            self.run_fixture(
                mutate_after=lambda value: value.replace("0:10.82 0.0", "0:10.83 0.0")
            )

    def test_nonempty_socket_queue_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after_k2_socket_queue_nonzero"):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    "tcp4 0 0 192.168.10.41", "tcp4 1 0 192.168.10.41"
                )
            )

    def test_open_destination_payload_file_is_rejected(self):
        with self.assertRaisesRegex(
            ValueError, "after_destination_payload_regular_file_open"
        ):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    "[ssh_lsof]",
                    "rsync   200 omac 5w REG 1,18 42 4 "
                    "/Users/omac/nepali_tts_10000h/k2_mirror/asr_work/chunk.wav\n"
                    "[ssh_lsof]",
                )
            )

    def test_process_identity_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "ssh_process_identity_changed"):
            self.run_fixture(
                mutate_after=lambda value: value.replace("201 200 17:49", "202 200 17:49")
            )

    def test_log_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "transfer_log_changed"):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    "size=190 mtime_epoch=1000", "size=191 mtime_epoch=1001"
                )
            )

    def test_partial_directory_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "partial_directory_changed"):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    "size=96 mtime_epoch=900", "size=97 mtime_epoch=901"
                )
            )

    def test_attempt_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "job_attempts_completed_changed"):
            self.run_fixture(
                mutate_after=lambda value: value.replace(
                    '"attempts_completed":2', '"attempts_completed":3'
                )
            )


if __name__ == "__main__":
    unittest.main()
