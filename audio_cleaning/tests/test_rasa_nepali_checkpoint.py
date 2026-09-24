from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path


CATALOG = (
    Path(__file__).resolve().parents[3]
    / "audio_cleaning"
    / "catalog"
    / "rasa_nepali_20260715"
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


class RasaNepaliCheckpointTests(unittest.TestCase):
    def test_inventory_card_and_policy_remain_pinned_and_fail_closed(self):
        inventory_path = CATALOG / "rasa_nepali_inventory_20260715.json"
        retrieval_path = CATALOG / "rasa_support_files_20260715.jsonl"
        source_card = CATALOG / "source" / "README.md"
        audit_path = CATALOG / "rasa_nepali_source_card_20260715.json"

        inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        policy = json.loads(POLICY.read_text(encoding="utf-8"))["sources"][
            "rasa_nepali"
        ]

        self.assertEqual(
            sha256_file(inventory_path),
            "4a6d2bd7b915b3da78a813b65fb3609d7f111b57c3c31e7589f7dfdf6a057a8b",
        )
        self.assertEqual(
            sha256_file(retrieval_path),
            "5d2b1c2789a30d8d5720b322251967aac06efa138829402362115b0e6f84e9da",
        )
        self.assertEqual(
            sha256_file(source_card),
            "42b4b954ee62a55f026673ad001cb01ce23a7b81ca957f0a2a2805f9419d44d8",
        )
        self.assertEqual(audit["status"], "verified")
        self.assertEqual(
            audit["revision"], "632f55c7ac590219d41cd7adffce5b440e4604f5"
        )
        self.assertEqual(audit["parquet_files"], 64)
        self.assertEqual(audit["parquet_bytes"], 17869932951)
        self.assertEqual(audit["candidate_rows"], 31255)
        self.assertEqual(audit["candidate_hours"], 55.1)
        self.assertEqual(audit["speaker_lanes"]["Female"]["hours"], 28.74)
        self.assertEqual(audit["speaker_lanes"]["Male"]["hours"], 26.36)
        self.assertEqual(audit["parquet_retrieval_status"], "not_retrieved_to_remote_worker")
        self.assertEqual(audit["cross_corpus_dedupe_status"], "not_started")
        self.assertEqual(audit["quality_status"], "not_audited")
        self.assertEqual(audit["final_accepted_hours"], 0.0)
        self.assertEqual(inventory["credential_mode"], "cached_token")
        self.assertFalse(inventory["credential_value_recorded"])
        self.assertEqual(policy["license"], "CC-BY-4.0")
        self.assertEqual(policy["rights_status"], "redistributable")
        self.assertEqual(
            policy["access_status"], "authorized_local_orchestration_host_only"
        )


if __name__ == "__main__":
    unittest.main()
