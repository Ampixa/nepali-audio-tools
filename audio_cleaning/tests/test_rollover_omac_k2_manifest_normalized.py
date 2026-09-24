import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from audio_cleaning.tests.test_rollover_omac_k2_receiver_rsync3 import (
    RolloverFixture,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (
    REPO_ROOT
    / "audio_cleaning"
    / "scripts"
    / "rollover_omac_k2_manifest_normalized.sh"
)


class RolloverOmacK2ManifestNormalizedTests(unittest.TestCase):
    @staticmethod
    def normalized_environment(fixture: RolloverFixture, stamp: str) -> dict[str, str]:
        transfer = json.loads(fixture.transfer_path.read_text(encoding="ascii"))
        transfer["transfer_manifest_sha256"] = "source-sha"
        fixture.write_json(fixture.transfer_path, transfer)

        env = fixture.environment(stamp)
        env.update(
            {
                "EXPECTED_OLD_LOCAL_RSYNC_BIN": "/usr/bin/rsync",
                "EXPECTED_SOURCE_MANIFEST_SHA256": "source-sha",
                "EXPECTED_EFFECTIVE_MANIFEST_SHA256": "effective-sha",
                "EXPECTED_MANIFEST_COMMENT_LINES_EXCLUDED": "1",
                "EXPECTED_MANIFEST_DATA_LINES": "1",
            }
        )
        return env

    def test_source_requires_exact_normalized_manifest_contract(self) -> None:
        source = SCRIPT.read_text(encoding="ascii")

        self.assertIn(
            ".effective_transfer_manifest_sha256 == $effective_manifest_sha256",
            source,
        )
        self.assertIn(
            ".transfer_manifest_comment_lines_excluded == $comment_lines_excluded",
            source,
        )
        self.assertIn(".transfer_manifest_data_lines == $data_lines", source)
        self.assertIn(
            'receipt_version: "omac_manifest_normalized_serialized_rollover_v1"',
            source,
        )
        self.assertNotIn("--ignore-missing-args", source)

    def test_validate_only_accepts_expected_bundled_predecessor(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture = RolloverFixture(Path(temp_dir))
            stamp = "normalized"
            transfer = json.loads(fixture.transfer_path.read_text(encoding="ascii"))
            transfer["rsync_binary"] = str(fixture.rsync_launcher)
            transfer["transfer_manifest_sha256"] = "source-sha"
            fixture.write_json(fixture.transfer_path, transfer)

            env = fixture.environment(stamp)
            env.update(
                {
                    "EXPECTED_OLD_LOCAL_RSYNC_BIN": str(fixture.rsync_launcher),
                    "EXPECTED_SOURCE_MANIFEST_SHA256": "source-sha",
                    "EXPECTED_EFFECTIVE_MANIFEST_SHA256": "effective-sha",
                    "EXPECTED_MANIFEST_COMMENT_LINES_EXCLUDED": "1",
                    "EXPECTED_MANIFEST_DATA_LINES": "1",
                    "ROLLOVER_VALIDATE_ONLY": "1",
                }
            )

            result = subprocess.run(
                [str(SCRIPT)],
                env=env,
                text=True,
                capture_output=True,
                check=False,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            state_path = (
                fixture.jobs / f"omac_manifest_normalized_rollover_{stamp}.json"
            )
            state = json.loads(state_path.read_text(encoding="ascii"))
            self.assertEqual(state["status"], "complete")
            self.assertEqual(state["phase"], "validated_only")
            self.assertEqual(
                state["expected_old_local_rsync_binary"],
                str(fixture.rsync_launcher),
            )
            self.assertEqual(state["expected_source_manifest_sha256"], "source-sha")
            self.assertEqual(
                state["expected_effective_manifest_sha256"], "effective-sha"
            )
            self.assertFalse(
                (fixture.jobs / ".omac_manifest_normalized_rollover.lock").exists()
            )

    def test_validate_only_rejects_predecessor_binary_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture = RolloverFixture(Path(temp_dir))
            env = self.normalized_environment(fixture, "mismatch")
            env["EXPECTED_OLD_LOCAL_RSYNC_BIN"] = "/different/rsync"
            env["ROLLOVER_VALIDATE_ONLY"] = "1"

            result = subprocess.run(
                [str(SCRIPT)],
                env=env,
                text=True,
                capture_output=True,
                check=False,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(
                (fixture.jobs / ".omac_manifest_normalized_rollover.lock").exists()
            )


if __name__ == "__main__":
    unittest.main()
