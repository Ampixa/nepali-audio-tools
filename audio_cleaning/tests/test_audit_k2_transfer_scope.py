from __future__ import annotations

import importlib.util
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_k2_transfer_scope.py"
SPEC = importlib.util.spec_from_file_location("audit_k2_transfer_scope", SCRIPT)
scope = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(scope)


class K2TransferScopeTests(unittest.TestCase):
    def test_scope_is_verified_only_when_every_entry_is_accounted_for(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            v1 = root / "v1.txt"
            v2 = root / "v2.txt"
            v1.write_text("data_a/\n", encoding="utf-8")
            v2.write_text("data_b/\nevidence.json\n", encoding="utf-8")
            audit = scope.build_audit(
                [v1, v2],
                {"data_a", "data_b", "cache"},
                {"evidence.json"},
                {"data_a", "data_b", "cache", "evidence.json"},
                {"cache"},
                "k2",
                "/source",
            )

        self.assertEqual(audit["status"], "verified")
        self.assertEqual(audit["counts"]["included_directories"], 2)
        self.assertEqual(audit["counts"]["included_files"], 1)
        self.assertFalse(any(audit["differences"].values()))
        self.assertEqual(audit["candidate_hours"], 0.0)
        self.assertEqual(audit["counted_hours"], 0.0)
        self.assertEqual(audit["final_accepted_hours"], 0.0)

    def test_unexpected_and_duplicate_entries_fail_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            v1 = root / "v1.txt"
            v2 = root / "v2.txt"
            v1.write_text("data_a/\n", encoding="utf-8")
            v2.write_text("data_a/\n", encoding="utf-8")
            audit = scope.build_audit(
                [v1, v2],
                {"data_a", "untracked"},
                set(),
                {"data_a", "untracked"},
                set(),
                "k2",
                "/source",
            )

        self.assertEqual(audit["status"], "differences_found")
        self.assertEqual(audit["differences"]["duplicate_manifest_entries"], ["data_a"])
        self.assertEqual(audit["differences"]["unexpected_directories"], ["untracked"])

    def test_single_find_command_returns_typed_top_level_entries(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "directory").mkdir()
            (root / "file.txt").write_text("evidence\n", encoding="utf-8")
            (root / "link").symlink_to(root / "file.txt")
            result = subprocess.run(
                scope.build_remote_find_command(str(root)),
                check=True,
                capture_output=True,
            )
            listed_all, listed_directories, listed_files = scope.parse_remote_scope(
                result.stdout, str(root)
            )

        self.assertEqual(listed_all, {"directory", "file.txt", "link"})
        self.assertEqual(listed_directories, {"directory"})
        self.assertEqual(listed_files, {"file.txt"})

    def test_remote_scope_parser_rejects_malformed_or_untrusted_output(self):
        cases = {
            "incomplete": b"d\0/source/data\0f\0",
            "unknown_type": b"x\0/source/data\0",
            "outside_root": b"d\0/other/data\0",
            "nested": b"d\0/source/nested/data\0",
            "duplicate": b"d\0/source/data\0f\0/source/data\0",
            "invalid_utf8": b"d\0/source/\xff\0",
        }
        for name, payload in cases.items():
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    scope.parse_remote_scope(payload, "/source")

    def test_capture_uses_strict_bounded_ssh_and_quotes_source_root(self):
        source_root = "/source root; untouched"
        payload = f"d\0{source_root}/data\0".encode()
        completed = subprocess.CompletedProcess([], 0, stdout=payload, stderr=b"")
        with mock.patch.object(scope.subprocess, "run", return_value=completed) as run:
            result = scope.capture_remote_scope(
                "k2@example",
                source_root,
                Path("/tmp/identity with space"),
                timeout_sec=17,
            )

        self.assertEqual(result, ({"data"}, {"data"}, set()))
        command = run.call_args.args[0]
        self.assertIn("StrictHostKeyChecking=yes", command)
        self.assertIn("ServerAliveInterval=30", command)
        self.assertIn("IdentitiesOnly=yes", command)
        self.assertEqual(command[-2], "k2@example")
        self.assertEqual(shlex.split(command[-1])[:2], ["find", source_root])
        self.assertEqual(run.call_args.kwargs["timeout"], 17)

    def test_capture_rejects_unsafe_endpoints_before_ssh(self):
        cases = {
            "option_host": ("-proxy", "/source", 10),
            "control_host": ("k2\nother", "/source", 10),
            "relative_root": ("k2", "source", 10),
            "filesystem_root": ("k2", "/", 10),
            "nonpositive_timeout": ("k2", "/source", 0),
        }
        with mock.patch.object(scope.subprocess, "run") as run:
            for name, arguments in cases.items():
                with self.subTest(name=name):
                    with self.assertRaises(ValueError):
                        host, source_root, timeout_sec = arguments
                        scope.capture_remote_scope(
                            host, source_root, timeout_sec=timeout_sec
                        )
            run.assert_not_called()

    def test_manifest_rejects_non_top_level_paths(self):
        invalid_values = ["/absolute", "nested/path", ".", "..", "../escape"]
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "manifest.txt"
            for value in invalid_values:
                with self.subTest(value=value):
                    path.write_text(value + "\n", encoding="utf-8")
                    with self.assertRaises(ValueError):
                        scope.read_manifest(path)


if __name__ == "__main__":
    unittest.main()
