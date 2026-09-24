from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TRIAGE = ROOT / "sources" / "hf_nepali_audio_source_triage_v1.json"
INVENTORY = (
    ROOT.parent.parent
    / "audio_cleaning"
    / "catalog"
    / "hf_nepali_audio_sources_20260715.jsonl"
)


class HuggingFaceSourceTriageTests(unittest.TestCase):
    def test_triage_covers_every_license_tag_lead_at_its_pinned_revision(self):
        triage = json.loads(TRIAGE.read_text(encoding="utf-8"))
        inventory_rows = [
            json.loads(line)
            for line in INVENTORY.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        licensed = {
            row["repo_id"]: row
            for row in inventory_rows
            if row["rights_status"] == "license_declared_policy_review"
        }
        decisions = {row["repo_id"]: row for row in triage["decisions"]}

        self.assertEqual(set(decisions), set(licensed))
        self.assertEqual(triage["licensed_tag_sources"], len(licensed))
        self.assertEqual(
            triage["licensed_tag_repository_bytes"],
            sum(row["repository_bytes"] for row in licensed.values()),
        )
        self.assertEqual(triage["counted_hours"], 0.0)
        self.assertEqual(triage["retrieval_ready_additive_sources"], 0)
        for repo_id, decision in decisions.items():
            self.assertEqual(decision["revision"], licensed[repo_id]["revision"])
            self.assertEqual(
                decision["declared_license"], licensed[repo_id]["declared_license"]
            )


if __name__ == "__main__":
    unittest.main()
