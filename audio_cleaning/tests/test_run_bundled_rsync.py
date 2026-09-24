import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "audio_cleaning" / "scripts" / "run_bundled_rsync.sh"


class RunBundledRsyncTests(unittest.TestCase):
    def make_bundle(self, root: Path) -> None:
        (root / "bin").mkdir()
        (root / "lib").mkdir()
        fake_rsync = root / "bin" / "rsync"
        fake_rsync.write_text(
            "#!/bin/sh\n"
            "printf 'args=%s\\n' \"$*\"\n",
            encoding="ascii",
        )
        fake_rsync.chmod(fake_rsync.stat().st_mode | stat.S_IXUSR)

    def run_launcher(
        self, bundle: Path, *args: str, extra_env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["BUNDLED_RSYNC_ROOT"] = str(bundle)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [str(SCRIPT), *args],
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_forwards_arguments(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            bundle = Path(temp_dir)
            self.make_bundle(bundle)

            result = self.run_launcher(bundle, "--version", "input path")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("args=--version input path", result.stdout)

    def test_defines_both_private_library_path_branches(self) -> None:
        source = SCRIPT.read_text(encoding="ascii")

        self.assertIn('DYLD_LIBRARY_PATH="$LIB_DIR:$DYLD_LIBRARY_PATH"', source)
        self.assertIn('DYLD_LIBRARY_PATH="$LIB_DIR"', source)
        self.assertIn("export DYLD_LIBRARY_PATH", source)

    def test_missing_runtime_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            result = self.run_launcher(Path(temp_dir), "--version")

            self.assertEqual(result.returncode, 2)
            self.assertIn("bundled rsync executable is unavailable", result.stderr)


if __name__ == "__main__":
    unittest.main()
