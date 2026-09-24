from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "audit_hf_parquet_materialization_provenance.py"
)
SPEC = importlib.util.spec_from_file_location(
    "audit_hf_parquet_materialization_provenance", SCRIPT
)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class MaterializationProvenanceTests(unittest.TestCase):
    def test_exact_shard_match(self):
        result = auditor.compare_shards(
            {
                "train/0000.parquet": {"size": 10},
                "train/0001.parquet": {"size": 20},
            },
            {
                "train/0000.parquet": {"size": 10},
                "train/0001.parquet": {"size": 20},
            },
        )
        self.assertEqual(result["matching_shards"], 2)
        self.assertEqual(result["size_mismatch_shards"], 0)

    def test_size_and_membership_mismatches(self):
        result = auditor.compare_shards(
            {
                "train/0000.parquet": {"size": 10},
                "train/0001.parquet": {"size": 20},
            },
            {
                "train/0000.parquet": {"size": 11},
                "train/0002.parquet": {"size": 30},
            },
        )
        self.assertEqual(result["matching_shards"], 0)
        self.assertEqual(result["size_mismatch_shards"], 1)
        self.assertEqual(result["current_shards_not_materialized"], 1)
        self.assertEqual(result["materialized_shards_not_current"], 1)


if __name__ == "__main__":
    unittest.main()
