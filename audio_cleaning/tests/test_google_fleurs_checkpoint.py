from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path


CATALOG = (
    Path(__file__).resolve().parents[3]
    / "audio_cleaning"
    / "catalog"
    / "google_fleurs_ne_np_20260715"
)
REFERENCE_SHA256 = "5fb0da47237991ffd2b026314a7679cb452a081774354eb2d4054b54095462a5"
REVISION = "10b20dadef85684efea8561331323382da703432"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class GoogleFleursCheckpointTests(unittest.TestCase):
    def test_authoritative_metadata_and_overlap_remain_fail_closed(self):
        inventory_path = CATALOG / "google_fleurs_ne_np_inventory_20260715.json"
        retrieval_path = CATALOG / "google_fleurs_ne_np_metadata_files_20260715.jsonl"
        manifest = CATALOG / "google_fleurs_ne_np_canonical_metadata_20260715.jsonl"
        source_summary = json.loads(
            (CATALOG / "google_fleurs_ne_np_canonical_metadata_20260715.summary.json").read_text()
        )
        text_hits = CATALOG / "google_fleurs_vs_pujan_exact_text_hits_20260715.jsonl"
        text_summary = json.loads(
            (CATALOG / "google_fleurs_vs_pujan_exact_text_20260715.summary.json").read_text()
        )
        key_hits = CATALOG / "google_fleurs_vs_pujan_source_key_hits_20260715.jsonl"
        key_summary = json.loads(
            (CATALOG / "google_fleurs_vs_pujan_source_key_hits_20260715.summary.json").read_text()
        )

        rows = 0
        with manifest.open(encoding="utf-8") as source:
            for line in source:
                row = json.loads(line)
                rows += 1
                self.assertFalse(row["audio_available"])
                self.assertIsNone(row["speaker_global_id"])
                self.assertFalse(row["final_accepted"])
                self.assertEqual(row["counted_hours"], 0.0)

        self.assertEqual(
            sha256_file(inventory_path),
            "c97390eef82c4a9cb707fb24d9b97c052bd8aba124ca4511d3c5153b1486d651",
        )
        self.assertEqual(
            sha256_file(retrieval_path),
            "0b6ede3147ca90d5f173cebd9b5d62cafa4c25d2001054e2076dc425f096fee0",
        )
        self.assertEqual(sha256_file(manifest), source_summary["manifest_sha256"])
        self.assertEqual(rows, 4363)
        self.assertEqual(source_summary["rows"], 4363)
        self.assertEqual(source_summary["metadata_hours"], 14.509983)
        self.assertEqual(source_summary["revision"], REVISION)
        self.assertEqual(source_summary["sample_rate"], 16000)
        self.assertEqual(source_summary["unresolved_audio_rows"], 4363)
        self.assertEqual(source_summary["verified_individual_speakers"], 0)
        self.assertEqual(source_summary["final_accepted_hours"], 0.0)

        self.assertEqual(sha256_file(text_hits), text_summary["hits_sha256"])
        self.assertEqual(text_summary["source_overlap_rows"], 140)
        self.assertEqual(text_summary["source_overlap_hours"], 0.431283)
        self.assertEqual(text_summary["source_nonoverlap_rows"], 4223)
        self.assertEqual(text_summary["reference_manifests"][0]["sha256"], REFERENCE_SHA256)
        self.assertEqual(text_summary["counted_hours"], 0.0)

        self.assertEqual(sha256_file(key_hits), key_summary["hits_sha256"])
        self.assertEqual(key_summary["source_overlap_rows"], 4363)
        self.assertEqual(key_summary["source_overlap_hours"], 14.509983)
        self.assertEqual(key_summary["source_nonoverlap_rows"], 0)
        self.assertEqual(key_summary["source_rows_with_full_comparison_match"], 4363)
        self.assertEqual(
            key_summary["comparison_result_counts"],
            {
                "num_samples=frames:equal": 4363,
                "sample_rate=samplerate:equal": 4363,
            },
        )
        self.assertEqual(key_summary["reference_manifests"][0]["sha256"], REFERENCE_SHA256)
        self.assertEqual(key_summary["counted_hours"], 0.0)


if __name__ == "__main__":
    unittest.main()
