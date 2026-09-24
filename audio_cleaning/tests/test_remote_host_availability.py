from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_remote_host_availability.py"
SPEC = importlib.util.spec_from_file_location("audit_remote_host_availability", SCRIPT)
assert SPEC and SPEC.loader
availability = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(availability)


class RemoteHostAvailabilityTests(unittest.TestCase):
    def evidence(
        self,
        *,
        host: str = "omacs-test.local",
        ac_sleep: int = 1,
        prevent_system_sleep: int = 0,
        prevent_user_idle_sleep: int = 1,
        sleep_lines: list[str] | None = None,
    ) -> str:
        old_sleep = (
            "2026-07-16 18:00:00 +0545 Sleep Entering Sleep state "
            "Using AC (Charge:100%) 30 secs"
        )
        sleeps = "\n".join([old_sleep, *(sleep_lines or [])])
        guard_assertion = ""
        if prevent_system_sleep:
            guard_assertion = """   pid 900(caffeinate): [test] PreventSystemSleep named: "caffeinate command-line tool"
\tDetails: caffeinate asserting on behalf of Process ID 800
\tCreated for PID: 800.
"""
        return f"""captured_at=2026-07-16T17:20:00Z
host={host}
uptime=test uptime
--- pmset custom ---
Battery Power:
 sleep                1
AC Power:
 sleep                {ac_sleep}
--- pmset assertions ---
Assertion status system-wide:
   PreventSystemSleep             {prevent_system_sleep}
   PreventUserIdleSystemSleep     {prevent_user_idle_sleep}
Listed by owning process:
{guard_assertion}--- recent sleep entries ---
{sleeps}
"""

    def guard_evidence(
        self,
        captured_at: str = "2026-07-16T13:20:00Z",
        guard_pid: int = 900,
        controller_pid: int = 800,
    ) -> str:
        return f"""captured_at={captured_at}
host=omacs-test.local
--- controller ---
{{"controller_id":"controller","pid":{controller_pid}}}
--- guard ---
{guard_pid} 1 04:00:00 SN /usr/bin/caffeinate -s -w {controller_pid}
"""

    def run_case(
        self,
        text: str,
        lookback_hours: float = 4.0,
        guard_text: str | None = None,
    ):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        evidence = root / "power.txt"
        output = root / "audit.json"
        evidence.write_text(text, encoding="utf-8")
        guard_path = None
        if guard_text is not None:
            guard_path = root / "guard.txt"
            guard_path.write_text(guard_text, encoding="utf-8")
        result = availability.audit(
            evidence,
            "omac",
            lookback_hours,
            output,
            guard_path,
            "controller" if guard_path else None,
        )
        self.assertEqual(json.loads(output.read_text(encoding="utf-8")), result)
        return result

    def test_recent_ac_sleep_blocks_week_scale_readiness(self):
        result = self.run_case(
            self.evidence(
                sleep_lines=[
                    "2026-07-16 22:50:00 +0545 Sleep                "
                    "Entering Sleep state due to 'Maintenance Sleep':TCPKeepAlive=active "
                    "Using AC (Charge:100%) 120 secs"
                ]
            )
        )
        self.assertEqual(result["status"], "blocked_recent_system_sleep_observed")
        self.assertEqual(result["recent_ac_sleep_event_count"], 1)
        self.assertEqual(result["recent_ac_sleep_duration_sec"], 120)
        self.assertFalse(result["week_scale_job_ready"])
        self.assertTrue(result["operator_intervention_required_now"])
        self.assertFalse(result["remote_state_changed_by_audit"])
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_sleep_enabled_without_recent_events_is_still_blocked(self):
        result = self.run_case(self.evidence())
        self.assertEqual(
            result["status"],
            "blocked_sleep_enabled_without_system_sleep_prevention",
        )
        self.assertFalse(result["week_scale_job_ready"])

    def test_disabled_ac_sleep_without_recent_events_is_ready(self):
        result = self.run_case(self.evidence(ac_sleep=0))
        self.assertEqual(result["status"], "verified_long_running_host_availability")
        self.assertTrue(result["week_scale_job_ready"])
        self.assertFalse(result["operator_intervention_required_now"])

    def test_prevent_system_sleep_without_recent_events_is_ready(self):
        result = self.run_case(
            self.evidence(prevent_system_sleep=1),
            guard_text=self.guard_evidence(),
        )
        self.assertEqual(result["status"], "verified_long_running_host_availability")
        self.assertTrue(result["week_scale_job_ready"])
        self.assertTrue(result["guard_binding_verified"])
        self.assertTrue(result["guard_spans_lookback"])
        self.assertIsNone(result["blocker"])
        self.assertFalse(result["operator_intervention_required_now"])
        self.assertEqual(
            result["safe_next_action"],
            "continue_existing_jobs_without_power_changes",
        )

    def test_unbound_prevent_system_sleep_is_blocked(self):
        result = self.run_case(self.evidence(prevent_system_sleep=1))
        self.assertEqual(result["status"], "blocked_unbound_system_sleep_prevention")
        self.assertFalse(result["week_scale_job_ready"])

    def test_bound_guard_shorter_than_lookback_is_pending(self):
        result = self.run_case(
            self.evidence(prevent_system_sleep=1),
            guard_text=self.guard_evidence(captured_at="2026-07-16T16:20:00Z"),
        )
        self.assertEqual(
            result["status"], "guard_active_sleep_free_observation_pending"
        )
        self.assertFalse(result["guard_spans_lookback"])

    def test_active_guard_with_recent_sleep_is_pending_without_intervention(self):
        result = self.run_case(
            self.evidence(
                prevent_system_sleep=1,
                sleep_lines=[
                    "2026-07-16 22:50:00 +0545 Sleep Entering Sleep state "
                    "Using AC (Charge:100%) 120 secs"
                ],
            ),
            guard_text=self.guard_evidence(captured_at="2026-07-16T17:00:00Z"),
        )
        self.assertEqual(
            result["status"], "guard_active_sleep_free_observation_pending"
        )
        self.assertFalse(result["week_scale_job_ready"])
        self.assertFalse(result["operator_intervention_required_now"])
        self.assertEqual(
            result["safe_next_action"],
            "observe_guarded_host_until_lookback_window_is_sleep_free",
        )

    def test_host_identity_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "host does not match"):
            self.run_case(self.evidence(host="different.local"))

    def test_missing_system_assertion_is_rejected(self):
        text = self.evidence().replace("   PreventSystemSleep             0\n", "")
        with self.assertRaisesRegex(ValueError, "PreventSystemSleep"):
            self.run_case(text)

    def test_future_sleep_event_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "after evidence capture"):
            self.run_case(
                self.evidence(
                    sleep_lines=[
                        "2026-07-16 23:06:00 +0545 Sleep Entering Sleep state "
                        "Using AC (Charge:100%) 10 secs"
                    ]
                )
            )

    def test_guard_assertion_owner_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "not owned by the guard"):
            self.run_case(
                self.evidence(prevent_system_sleep=1),
                guard_text=self.guard_evidence(guard_pid=901),
            )

    def test_truncated_sleep_history_is_rejected(self):
        text = self.evidence().replace(
            "2026-07-16 18:00:00 +0545 Sleep Entering Sleep state "
            "Using AC (Charge:100%) 30 secs\n",
            "",
        )
        with self.assertRaisesRegex(ValueError, "does not cover the full lookback"):
            self.run_case(text)


if __name__ == "__main__":
    unittest.main()
