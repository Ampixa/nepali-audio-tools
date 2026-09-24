from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_host_execution_policy.py"
SPEC = importlib.util.spec_from_file_location("audit_host_execution_policy", SCRIPT)
assert SPEC and SPEC.loader
auditor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(auditor)

HOST_SAFETY = Path(__file__).parents[1] / "host_safety.py"
SAFETY_SPEC = importlib.util.spec_from_file_location("host_safety", HOST_SAFETY)
assert SAFETY_SPEC and SAFETY_SPEC.loader
host_safety = importlib.util.module_from_spec(SAFETY_SPEC)
SAFETY_SPEC.loader.exec_module(host_safety)


class HostExecutionPolicyAuditTests(unittest.TestCase):
    def write_inputs(self, root: Path):
        policy = {
            "version": "host_execution_policy_v1",
            "status": "active_fail_closed",
            "local_orchestration_host": {
                "observed_memory_gib": 18,
                "role": "orchestration_only",
                "minimum_heavy_worker_memory_gib": 32,
                "forbidden_job_classes": [
                    "model_training",
                    "bulk_inference",
                    "bulk_alignment",
                    "bulk_audio_decode_or_transform",
                    "speaker_diarization",
                    "embedding_or_clustering_at_scale",
                    "mps_workload",
                    "large_parquet_rewrite",
                ],
            },
            "entrypoint_contract": {
                "heavy_device_argument_must_be_explicit": True,
                "minimum_heavy_worker_memory_bytes": 34359738368,
                "memory_guard_has_no_local_override": True,
            },
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        policy_path = root / "policy.json"
        policy_path.write_text(json.dumps(policy), encoding="utf-8")

        documents = {
            "agents": "18 GB RAM; orchestration and light checks only. Do not run heavy compute.\n",
            "goal": "this 18 GB Mac is orchestration-only. Never run bulk audio work.\n",
            "pipeline": "this 18 GB Mac is orchestration-only. Device selection is mandatory.\n",
            "plan": "The local 18 GiB Mac is orchestration-only. Never run bulk audio work.\n",
        }
        document_paths = {}
        for name, text in documents.items():
            path = root / f"{name}.md"
            path.write_text(text, encoding="utf-8")
            document_paths[name] = path

        module = root / "host_safety.py"
        module.write_text(
            "MIN_HEAVY_WORKER_MEMORY_BYTES = 32 * 1024**3\n"
            "def require_heavy_worker(job_class):\n    return 34359738368\n",
            encoding="utf-8",
        )
        entrypoint = root / "heavy.py"
        entrypoint.write_text(
            "import argparse\n"
            "def main():\n"
            "    parser = argparse.ArgumentParser()\n"
            "    parser.add_argument('--device', required=True, choices=['cpu', 'mps'])\n"
            "    args = parser.parse_args()\n"
            "    require_heavy_worker('test')\n",
            encoding="utf-8",
        )
        runner = root / "runner.sh"
        runner.write_text(
            "set -euo pipefail\n"
            "MIN_MEMORY_BYTES=${MIN_HEAVY_WORKER_MEMORY_BYTES:-34359738368}\n"
            "MEMORY_BYTES=$(sysctl -n hw.memsize)\n"
            "[ \"$MEMORY_BYTES\" -lt \"$MIN_MEMORY_BYTES\" ]\n"
            "echo 'refusing heavy MPS work on a host below 32 GiB RAM'\n"
            "tool --device mps\n",
            encoding="utf-8",
        )
        return {
            "policy_path": policy_path,
            "agents_path": document_paths["agents"],
            "goal_path": document_paths["goal"],
            "pipeline_path": document_paths["pipeline"],
            "program_plan_path": document_paths["plan"],
            "host_safety_module_path": module,
            "heavy_entrypoint_paths": [entrypoint],
            "mps_runner_path": runner,
            "output": root / "audit.json",
        }

    def run_fixture(self, mutate=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        kwargs = self.write_inputs(Path(temporary.name))
        if mutate:
            mutate(kwargs)
        return auditor.audit(**kwargs)

    def test_valid_fail_closed_policy_passes_at_zero_hours(self):
        result = self.run_fixture()
        self.assertEqual(result["status"], "verified_fail_closed_host_execution_contract")
        self.assertEqual(result["heavy_device_argument_status"], "required_without_default")
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_obsolete_local_mps_instruction_is_rejected(self):
        def mutate(kwargs):
            kwargs["goal_path"].write_text(
                kwargs["goal_path"].read_text() + "prefer **MPS on this Mac**\n"
            )

        with self.assertRaisesRegex(ValueError, "obsolete_local_mps_instruction_present"):
            self.run_fixture(mutate)

    def test_unsafe_device_default_is_rejected(self):
        def mutate(kwargs):
            kwargs["heavy_entrypoint_paths"][0].write_text(
                "import argparse\n"
                "parser = argparse.ArgumentParser()\n"
                "parser.add_argument('--device', default='mps')\n"
                "require_heavy_worker('test')\n"
            )

        with self.assertRaisesRegex(ValueError, "device_not_required"):
            self.run_fixture(mutate)

    def test_missing_python_memory_guard_is_rejected(self):
        def mutate(kwargs):
            path = kwargs["heavy_entrypoint_paths"][0]
            path.write_text(path.read_text().replace("    require_heavy_worker('test')\n", ""))

        with self.assertRaisesRegex(ValueError, "memory_guard_count"):
            self.run_fixture(mutate)

    def test_shell_memory_floor_drift_is_rejected(self):
        def mutate(kwargs):
            path = kwargs["mps_runner_path"]
            path.write_text(path.read_text().replace("34359738368", "17179869184"))

        with self.assertRaisesRegex(ValueError, "mps_runner_missing_required_fragment"):
            self.run_fixture(mutate)

    def test_runtime_guard_rejects_eighteen_gib(self):
        with mock.patch.object(host_safety, "total_memory_bytes", return_value=18 * 1024**3):
            with self.assertRaisesRegex(RuntimeError, "require at least 32 GiB"):
                host_safety.require_heavy_worker("test workload")

    def test_runtime_guard_accepts_sixty_four_gib(self):
        with mock.patch.object(host_safety, "total_memory_bytes", return_value=64 * 1024**3):
            value = host_safety.require_heavy_worker("test workload")
        self.assertEqual(value, 64 * 1024**3)


if __name__ == "__main__":
    unittest.main()
