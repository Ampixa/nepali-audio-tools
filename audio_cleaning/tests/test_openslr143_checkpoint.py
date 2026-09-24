from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path


CATALOG = (
    Path(__file__).resolve().parents[3]
    / "audio_cleaning"
    / "catalog"
    / "openslr143_20260715"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class OpenSLR143CheckpointTests(unittest.TestCase):
    def test_measured_candidate_and_quality_artifacts_remain_fail_closed(self):
        manifest = CATALOG / "openslr143_canonical_candidates_20260715.jsonl"
        source_summary = json.loads(
            (CATALOG / "openslr143_canonical_candidates_20260715.summary.json").read_text()
        )
        quality_ledger = CATALOG / "openslr143_basic_signal_v1.jsonl"
        quality_summary = json.loads(
            (CATALOG / "openslr143_basic_signal_v1.summary.json").read_text()
        )
        overlap_hits = CATALOG / "openslr143_vs_pujan_exact_text_20260715.jsonl"
        overlap_summary = json.loads(
            (CATALOG / "openslr143_vs_pujan_exact_text_20260715.summary.json").read_text()
        )
        rows = [json.loads(line) for line in manifest.read_text().splitlines()]

        self.assertEqual(sha256_file(manifest), source_summary["manifest_sha256"])
        self.assertEqual(sha256_file(quality_ledger), quality_summary["ledger_sha256"])
        self.assertEqual(source_summary["rows"], 675)
        self.assertEqual(source_summary["hours"], 1.241604)
        self.assertEqual(source_summary["unique_pcm_sha256"], 675)
        self.assertEqual(source_summary["internal_exact_pcm_duplicate_groups"], 0)
        self.assertEqual(source_summary["verified_individual_speakers"], 0)
        self.assertEqual(source_summary["final_accepted_hours"], 0.0)
        self.assertTrue(all(row["final_accepted"] is False for row in rows))
        self.assertEqual(quality_summary["status"], "complete")
        self.assertEqual(quality_summary["rows"], 675)
        self.assertEqual(quality_summary["risk_counts"], {"clipping_risk": 85})
        self.assertEqual(quality_summary["music_noise_status"], "not_computed_by_basic_signal_audit")
        self.assertEqual(sha256_file(overlap_hits), overlap_summary["hits_sha256"])
        self.assertEqual(
            overlap_summary["source_manifest_sha256"],
            "86f11f2e17aef5d0093b3c807ec80b7eec935a0e7818751181dff2bab5430de8",
        )
        self.assertEqual(
            overlap_summary["reference_manifests"][0]["sha256"],
            "5fb0da47237991ffd2b026314a7679cb452a081774354eb2d4054b54095462a5",
        )
        self.assertEqual(overlap_summary["source_overlap_rows"], 675)
        self.assertEqual(overlap_summary["source_overlap_hours"], 1.241604)
        self.assertEqual(overlap_summary["source_nonoverlap_rows"], 0)
        self.assertEqual(overlap_summary["source_nonoverlap_hours"], 0.0)
        self.assertEqual(overlap_summary["counted_hours"], 0.0)


if __name__ == "__main__":
    unittest.main()
