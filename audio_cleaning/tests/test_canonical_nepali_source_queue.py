from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
QUEUE = ROOT / "sources" / "canonical_nepali_source_queue_v1.json"
POLICY = ROOT / "sources" / "queryable_source_policy_v6.json"


class CanonicalNepaliSourceQueueTests(unittest.TestCase):
    def test_queue_is_policy_covered_and_fail_closed(self):
        queue = json.loads(QUEUE.read_text(encoding="utf-8"))
        policy = json.loads(POLICY.read_text(encoding="utf-8"))["sources"]
        rows = queue["sources"]

        self.assertEqual(queue["counted_additive_hours"], 0.0)
        self.assertEqual(len(rows), len({row["source_id"] for row in rows}))
        for row in rows:
            source_policy = policy[row["source_id"]]
            self.assertEqual(row["license"], source_policy["license"])
            self.assertEqual(row["rights_status"], source_policy["rights_status"])
            self.assertEqual(row["prior_disjoint_additive_hours"], 0.0)


if __name__ == "__main__":
    unittest.main()
