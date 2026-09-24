from __future__ import annotations

import json
import unittest
from pathlib import Path


QUEUE = (
    Path(__file__).resolve().parents[1]
    / "sources"
    / "nepali_tts_acquisition_queue_v2.json"
)


class NepaliTtsAcquisitionQueueV2Tests(unittest.TestCase):
    def test_all_procurement_claims_remain_noncounting(self):
        queue = json.loads(QUEUE.read_text(encoding="utf-8"))
        self.assertEqual(queue["version"], "nepali_tts_acquisition_queue_v2")
        self.assertEqual(queue["counted_hours"], 0.0)
        self.assertEqual(len(queue["leads"]), 4)
        self.assertEqual(
            {row["lead_id"] for row in queue["leads"]},
            {
                "infobay_nepali_call_center_full",
                "defined_ai_nepali_call_center",
                "ldcil_nepali_sentence_aligned",
                "pangeanic_nepali_multilingual_speech",
            },
        )
        for lead in queue["leads"]:
            self.assertEqual(lead["candidate_hours"], 0.0)
            self.assertEqual(lead["full_dataset_rights_status"], "permission_required")
            self.assertIsNone(lead["combined_unique_claimed_hours"])
            self.assertGreaterEqual(len(lead["vendor_diligence_requirements"]), 8)

        by_id = {row["lead_id"]: row for row in queue["leads"]}
        self.assertEqual(by_id["defined_ai_nepali_call_center"]["claimed_hours"], 117652.0)
        self.assertEqual(by_id["ldcil_nepali_sentence_aligned"]["claimed_female_speakers"], 187)
        self.assertTrue(by_id["pangeanic_nepali_multilingual_speech"]["custom_collection_available"])


if __name__ == "__main__":
    unittest.main()
