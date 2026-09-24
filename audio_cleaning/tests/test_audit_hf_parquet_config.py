from __future__ import annotations

import importlib.util
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_parquet_config.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_parquet_config", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


def file(path: str, size: int = 10, lfs: str | None = None):
    return SimpleNamespace(
        rfilename=path,
        size=size,
        blob_id="b" * 40,
        lfs={"sha256": lfs} if lfs else None,
    )


class HfParquetConfigInventoryTests(unittest.TestCase):
    def info(self):
        revision = "a" * 40
        files = [file("README.md", 100)]
        for split, count in (("train", 2), ("test", 1)):
            for index in range(count):
                files.append(
                    file(
                        f"Nepali/{split}-{index:05d}-of-{count:05d}.parquet",
                        20,
                        "c" * 64,
                    )
                )
        return SimpleNamespace(
            sha=revision,
            siblings=files,
            tags=["license:cc-by-4.0"],
            last_modified=datetime(2026, 1, 1, tzinfo=timezone.utc),
            private=False,
            gated="auto",
        )

    def test_complete_config_inventory_is_verified(self):
        info = self.info()
        result = auditor.audit_inventory(
            info,
            "owner/repo",
            info.sha,
            "Nepali",
            "cc-by-4.0",
            {"train": 2, "test": 1},
            ["README.md"],
            1,
            "cached_token",
        )
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["parquet_file_count"], 3)
        self.assertEqual(result["split_shard_counts"], {"test": 1, "train": 2})
        self.assertFalse(result["credential_value_recorded"])
        self.assertEqual(result["counted_hours"], 0.0)

    def test_missing_shard_and_revision_mismatch_fail_closed(self):
        info = self.info()
        info.siblings = [
            row
            for row in info.siblings
            if row.rfilename != "Nepali/train-00001-of-00002.parquet"
        ]
        result = auditor.audit_inventory(
            info,
            "owner/repo",
            "d" * 40,
            "Nepali",
            "cc-by-4.0",
            {"train": 2, "test": 1},
            ["README.md"],
            1,
            "cached_token",
        )
        self.assertEqual(result["status"], "blocked")
        self.assertIn("resolved_revision_mismatch", result["problems"])
        self.assertIn("split_shard_count_mismatch", result["problems"])
        self.assertIn("train_shard_index_coverage_mismatch", result["problems"])

    def test_split_count_parser_rejects_nonpositive_count(self):
        with self.assertRaises(Exception):
            auditor.parse_split_count("train=0")


if __name__ == "__main__":
    unittest.main()
