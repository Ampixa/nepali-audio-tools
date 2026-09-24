from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path


CATALOG = (
    Path(__file__).resolve().parents[3]
    / "audio_cleaning"
    / "catalog"
    / "common_voice_cv26_ne_np_20260715"
)
POLICY = (
    Path(__file__).resolve().parents[1]
    / "sources"
    / "queryable_source_policy_v6.json"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class CommonVoiceCv26CheckpointTests(unittest.TestCase):
    def test_official_inventory_and_access_gate_remain_fail_closed(self):
        html = CATALOG / "official_page_20260715.html"
        inventory = json.loads(
            (CATALOG / "common_voice_cv26_ne_np_inventory_20260715.json").read_text()
        )
        access = json.loads(
            (CATALOG / "common_voice_cv26_ne_np_access_20260715.json").read_text()
        )
        reference_subset = CATALOG / "pujan_common_voice_reference_subset_20260715.jsonl"
        reference_summary = json.loads(
            (CATALOG / "pujan_common_voice_reference_subset_20260715.summary.json").read_text()
        )
        policy = json.loads(POLICY.read_text())["sources"]["common_voice_ne_np"]

        self.assertEqual(sha256_file(html), inventory["html_sha256"])
        self.assertEqual(inventory["status"], "verified")
        self.assertEqual(inventory["dataset_id"], "cmqi732rk00himf07x3hy8twt")
        self.assertEqual(inventory["release"], "cv-corpus-26.0-2026-06-12")
        self.assertEqual(inventory["archive_bytes"], 42381680)
        self.assertEqual(inventory["archive_retrieval_status"], "not_retrieved")
        self.assertEqual(inventory["clips"], 1739)
        self.assertEqual(inventory["recorded_hours"], 2.0)
        self.assertEqual(inventory["validated_hours"], 1.38)
        self.assertEqual(inventory["speakers"], 63)
        self.assertEqual(inventory["counted_hours"], 0.0)
        self.assertIn("re-host or re-share", inventory["forbidden_usage"][1])

        self.assertEqual(access["status"], "credential_required")
        self.assertEqual(access["unauthenticated_metadata_probe"]["status_code"], 401)
        self.assertFalse(access["api_key_present"])
        self.assertFalse(access["api_key_value_recorded"])
        self.assertFalse(access["dataset_terms_accepted"])
        self.assertFalse(access["archive_retrieved"])
        self.assertEqual(access["counted_hours"], 0.0)

        self.assertEqual(
            sha256_file(reference_subset), reference_summary["output_manifest_sha256"]
        )
        self.assertEqual(reference_summary["selected_rows"], 772)
        self.assertEqual(reference_summary["selected_hours"], 0.8151)
        self.assertEqual(reference_summary["unique_selected_values"], 772)
        self.assertEqual(
            reference_summary["input_manifest_sha256"],
            "5fb0da47237991ffd2b026314a7679cb452a081774354eb2d4054b54095462a5",
        )
        self.assertEqual(reference_summary["counted_hours"], 0.0)

        self.assertEqual(policy["license"], "CC0-1.0")
        self.assertEqual(policy["rights_status"], "research_only")
        self.assertFalse(policy["archive_redistribution_permitted"])
        self.assertFalse(policy["speaker_reidentification_permitted"])


if __name__ == "__main__":
    unittest.main()
