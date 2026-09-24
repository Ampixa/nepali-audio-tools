import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import time
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (
    REPO_ROOT
    / "audio_cleaning"
    / "scripts"
    / "rollover_omac_k2_receiver_rsync3.sh"
)
CONTROLLER_ID = "test_controller"
TRANSFER_ID = "test_transfer"
DEPENDENT_IDS = ["test_post", "test_query", "test_pilot", "test_fingerprint", "test_full"]


class RolloverFixture:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.jobs = root / "jobs"
        self.control = root / "control"
        self.fake_bin = root / "fake-bin"
        self.jobs.mkdir()
        self.control.mkdir()
        self.fake_bin.mkdir()
        (root / "logs").mkdir()
        (root / "checkpoints").mkdir()
        (root / "runtime_probes").mkdir()

        self.pid = os.getpid()
        self.controller_script = self.control / "controller.sh"
        self.transfer_script = self.control / "transfer.sh"
        self.rsync_launcher = self.control / "rsync.sh"
        self.v1_job = self.jobs / "v1.json"
        self.v1_manifest = root / "v1.txt"
        self.v2_manifest = root / "v2.txt"
        self.ssh_key = root / "ssh-key"

        self.controller_script.write_text("#!/bin/sh\nexit 0\n", encoding="ascii")
        self.transfer_script.write_text("#!/bin/sh\nexit 0\n", encoding="ascii")
        self.rsync_launcher.write_text(
            "#!/bin/sh\n"
            "printf 'rsync  version 3.4.1  protocol version 32\\n'\n",
            encoding="ascii",
        )
        for executable in (
            self.controller_script,
            self.transfer_script,
            self.rsync_launcher,
        ):
            executable.chmod(executable.stat().st_mode | stat.S_IXUSR)

        self.v1_job.write_text("{}\n", encoding="ascii")
        self.v1_manifest.write_text("v1\n", encoding="ascii")
        self.v2_manifest.write_text("v2\n", encoding="ascii")
        self.ssh_key.write_text("test\n", encoding="ascii")

        hostname = self.fake_bin / "hostname"
        hostname.write_text("#!/bin/sh\nprintf 'omac-test\\n'\n", encoding="ascii")
        hostname.chmod(hostname.stat().st_mode | stat.S_IXUSR)

        self.write_json(
            self.jobs / f"{CONTROLLER_ID}.json",
            {
                "controller_id": CONTROLLER_ID,
                "status": "waiting",
                "phase": "v2",
                "pid": self.pid,
            },
        )
        self.transfer_path = self.jobs / f"{TRANSFER_ID}.json"
        self.write_transfer()
        for job_id in DEPENDENT_IDS:
            self.write_json(
                self.jobs / f"{job_id}.json",
                {
                    "job_id": job_id,
                    "status": "waiting",
                    "active_child_pid": None,
                    "pid": self.pid,
                    "sleep_guard": {"pid": self.pid},
                },
            )

    @staticmethod
    def write_json(path: Path, payload: dict) -> None:
        path.write_text(json.dumps(payload) + "\n", encoding="ascii")

    def write_transfer(self) -> None:
        self.write_json(
            self.transfer_path,
            {
                "job_id": TRANSFER_ID,
                "status": "running",
                "pid": self.pid,
                "rsync_binary": "/usr/bin/rsync",
                "remote_rsync_binary": "/opt/homebrew/bin/rsync",
                "attempts_completed": 26,
                "attempt_in_progress": 27,
                "active_rsync_pid": self.pid,
            },
        )

    def environment(self, stamp: str) -> dict[str, str]:
        env = os.environ.copy()
        env.update(
            {
                "PATH": f"{self.fake_bin}:{env['PATH']}",
                "NEPALI_TTS_ROOT": str(self.root),
                "OMAC_CONTROL_ROOT": str(self.control),
                "ROLLOVER_STAMP": stamp,
                "OLD_CONTROLLER_ID": CONTROLLER_ID,
                "OLD_TRANSFER_ID": TRANSFER_ID,
                "OLD_DEPENDENT_IDS": " ".join(DEPENDENT_IDS),
                "CONTROLLER_SCRIPT": str(self.controller_script),
                "TRANSFER_SCRIPT": str(self.transfer_script),
                "TRANSFER_RSYNC_BIN": str(self.rsync_launcher),
                "V1_JOB_PATH": str(self.v1_job),
                "V1_MANIFEST": str(self.v1_manifest),
                "V2_MANIFEST": str(self.v2_manifest),
                "K2_SSH_KEY": str(self.ssh_key),
                "ROLLOVER_BOUNDARY_POLL_SEC": "1",
            }
        )
        return env

    def state_path(self, stamp: str) -> Path:
        return self.jobs / f"omac_receiver_rsync3_rollover_{stamp}.json"


class RolloverOmacK2ReceiverRsync3Tests(unittest.TestCase):
    def test_critical_replacement_defers_external_signals(self) -> None:
        source = SCRIPT.read_text(encoding="ascii")

        signal_defer = source.index("trap '' HUP INT TERM")
        old_chain_stop = source.index('write_state "stopping_old_chain"')
        self.assertLess(signal_defer, old_chain_stop)

    def test_validate_only_records_success_and_releases_lock(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture = RolloverFixture(Path(temp_dir))
            stamp = "validate"
            env = fixture.environment(stamp)
            env["ROLLOVER_VALIDATE_ONLY"] = "1"

            result = subprocess.run(
                [str(SCRIPT)], env=env, text=True, capture_output=True, check=False
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            state = json.loads(fixture.state_path(stamp).read_text(encoding="ascii"))
            self.assertEqual(state["status"], "complete")
            self.assertEqual(state["phase"], "validated_only")
            self.assertFalse(
                (fixture.jobs / ".omac_receiver_rsync3_rollover.lock").exists()
            )

    def test_boundary_wait_timeout_records_explicit_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture = RolloverFixture(Path(temp_dir))
            stamp = "timeout"
            env = fixture.environment(stamp)
            env["ROLLOVER_MAX_WAIT_SEC"] = "0"

            result = subprocess.run(
                [str(SCRIPT)], env=env, text=True, capture_output=True, check=False
            )

            self.assertEqual(result.returncode, 4)
            state = json.loads(fixture.state_path(stamp).read_text(encoding="ascii"))
            self.assertEqual(state["status"], "failed")
            self.assertEqual(state["phase"], "wait_timeout")
            self.assertFalse(
                (fixture.jobs / ".omac_receiver_rsync3_rollover.lock").exists()
            )

    def test_unexpected_wait_failure_is_terminal_and_releases_lock(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture = RolloverFixture(Path(temp_dir))
            stamp = "unexpected"
            env = fixture.environment(stamp)
            env["ROLLOVER_MAX_WAIT_SEC"] = "30"

            process = subprocess.Popen(
                [str(SCRIPT)], env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            state_path = fixture.state_path(stamp)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if state_path.exists():
                    state = json.loads(state_path.read_text(encoding="ascii"))
                    if state["phase"] == "waiting_attempt_boundary":
                        break
                time.sleep(0.05)
            else:
                process.terminate()
                self.fail("rollover observer did not enter the waiting phase")

            fixture.transfer_path.unlink()
            _, stderr = process.communicate(timeout=5)

            self.assertNotEqual(process.returncode, 0, stderr)
            state = json.loads(state_path.read_text(encoding="ascii"))
            self.assertEqual(state["status"], "failed")
            self.assertEqual(state["phase"], "waiting_attempt_boundary")
            self.assertIn("exited before completion", state["message"])
            self.assertFalse(
                (fixture.jobs / ".omac_receiver_rsync3_rollover.lock").exists()
            )


if __name__ == "__main__":
    unittest.main()
