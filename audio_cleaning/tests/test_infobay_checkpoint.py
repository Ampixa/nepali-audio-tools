from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path


CATALOG = (
    Path(__file__).resolve().parents[3]
    / "audio_cleaning"
    / "catalog"
    / "infobay_nepali_call_center_20260715"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class InfoBayCheckpointTests(unittest.TestCase):
    def test_paired_vendor_lead_remains_pinned_and_noncounting(self):
        expected = {
            "single_inventory_20260715.json": "b1910383b36420dab8d28220ef77a6e4e366471360d75d460d2de95f564838ab",
            "dual_inventory_20260715.json": "2bc667f1d38e5927e7c37dde1f981dd40f6bb7d2a81dcfd4d2317d4d279d6f4b",
            "single_support_files_20260715.jsonl": "0fce847be02e7d697b053baea11c130caee71e7f990b970fcb1cc94c2a715db1",
            "dual_support_files_20260715.jsonl": "f68c6ab0502be6b2755c645197ead25fe79c5612141daa809855b520a11103ba",
            "single_source/README.md": "66edee51bc1777d0e32040aff81c5db2ec09ac2f315db903cd31a1256dbe623b",
            "dual_source/README.md": "932120bd3c2d42bbc91848e5d98211cea59937d4577146505f79e03c706fc91f",
        }
        for relative, digest in expected.items():
            self.assertEqual(sha256_file(CATALOG / relative), digest)

        summary = json.loads(
            (CATALOG / "infobay_nepali_call_center_cards_20260715.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(summary["status"], "verified_licensing_lead")
        self.assertEqual(summary["listing_claim_sum_hours"], 470820.0)
        self.assertIsNone(summary["combined_unique_claimed_hours"])
        self.assertEqual(summary["cross_listing_audio_identity_status"], "unresolved")
        self.assertEqual(summary["candidate_hours"], 0.0)
        self.assertEqual(summary["counted_hours"], 0.0)
        self.assertEqual(summary["final_accepted_hours"], 0.0)
        self.assertEqual(summary["full_dataset_rights_status"], "permission_required")
        self.assertEqual(
            [row["repository_audio_files"] for row in summary["listings"]], [3, 6]
        )
        self.assertEqual(
            {row["claimed_nepali_hours"] for row in summary["listings"]},
            {235410.0},
        )
        self.assertEqual(
            {row["claimed_sample_rate"] for row in summary["listings"]}, {8000}
        )


if __name__ == "__main__":
    unittest.main()
