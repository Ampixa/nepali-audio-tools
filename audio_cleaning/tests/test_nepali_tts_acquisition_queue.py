from __future__ import annotations

import json
import unittest
from pathlib import Path


QUEUE = (
    Path(__file__).resolve().parents[1]
    / "sources"
    / "nepali_tts_acquisition_queue_v1.json"
)


class NepaliTtsAcquisitionQueueTests(unittest.TestCase):
    def test_vendor_claims_remain_noncounting_and_fail_closed(self):
        queue = json.loads(QUEUE.read_text(encoding="utf-8"))
        self.assertEqual(queue["version"], "nepali_tts_acquisition_queue_v1")
        self.assertEqual(queue["counted_hours"], 0.0)
        self.assertEqual(len(queue["leads"]), 1)
        lead = queue["leads"][0]
        self.assertEqual(lead["candidate_hours"], 0.0)
        self.assertEqual(lead["claimed_nepali_hours_per_listing"], 235410.0)
        self.assertIsNone(lead["combined_unique_claimed_hours"])
        self.assertEqual(lead["cross_listing_audio_identity_status"], "unresolved")
        self.assertEqual(lead["full_dataset_rights_status"], "permission_required")
        self.assertEqual(lead["repository_scope"], "samples_only")
        self.assertEqual(lead["source_card_sample_rate"], 8000)
        self.assertGreaterEqual(len(lead["vendor_diligence_requirements"]), 8)


if __name__ == "__main__":
    unittest.main()
