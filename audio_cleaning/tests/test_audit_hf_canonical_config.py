from __future__ import annotations

import importlib.util
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_canonical_config.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_canonical_config", SCRIPT)
audit = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit)


def file(path: str, size: int, blob_id: str, lfs: str | None = None):
    return SimpleNamespace(
        rfilename=path,
        size=size,
        blob_id=blob_id,
        lfs={"sha256": lfs} if lfs else None,
    )


class HfCanonicalConfigTests(unittest.TestCase):
    def info(self):
        sha = "a" * 40
        files = []
        for split in ("dev", "test", "train"):
            files.append(file(f"data/ne_np/{split}.tsv", 10, split * 8))
            files.append(
                file(
                    f"data/ne_np/audio/{split}.tar.gz",
                    20,
                    split * 8,
                    "b" * 64,
                )
            )
        for split in ("test", "train", "validation"):
            files.append(file(f"ne_np/{split}-000.parquet", 30, split * 8, "c" * 64))
        return SimpleNamespace(
            sha=sha,
            siblings=files,
            tags=["license:cc-by-4.0"],
            last_modified=datetime(2026, 1, 1, tzinfo=timezone.utc),
            private=False,
            gated=False,
        )

    def test_complete_pinned_config_is_verified(self):
        info = self.info()
        result = audit.audit_inventory(
            info, "google/fleurs", info.sha, "ne_np", "cc-by-4.0", 1
        )
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["split_sets"]["raw_metadata"], ["dev", "test", "train"])
        self.assertEqual(result["split_sets"]["parquet"], ["test", "train", "validation"])
        self.assertEqual(result["counted_hours"], 0.0)

    def test_revision_and_missing_split_fail_closed(self):
        info = self.info()
        info.siblings = [
            row for row in info.siblings if row.rfilename != "data/ne_np/dev.tsv"
        ]
        result = audit.audit_inventory(
            info, "google/fleurs", "d" * 40, "ne_np", "cc-by-4.0", 2
        )
        self.assertEqual(result["status"], "blocked")
        self.assertIn("resolved_revision_mismatch", result["problems"])
        self.assertIn("raw_metadata_split_set_mismatch", result["problems"])

    def test_retry_call_retries_transient_failure(self):
        attempts = []

        def operation():
            attempts.append(1)
            if len(attempts) < 3:
                raise RuntimeError("transient")
            return "ok"

        result, used = audit.retry_call(operation, 3, 0, 0, sleep_fn=lambda _: None)
        self.assertEqual(result, "ok")
        self.assertEqual(used, 3)


if __name__ == "__main__":
    unittest.main()
