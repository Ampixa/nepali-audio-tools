from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path


CATALOG = (
    Path(__file__).resolve().parents[3]
    / "audio_cleaning"
    / "catalog"
    / "openslr43_tts_audit_20260613"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class OpenSLR43CheckpointTests(unittest.TestCase):
    def test_canonical_transcripts_are_fully_nonadditive_to_v6(self):
        candidate = json.loads((CATALOG / "summary.json").read_text())["rows"][0]
        hits = CATALOG / "openslr43_vs_pujan_exact_text_20260715.jsonl"
        overlap = json.loads(
            (CATALOG / "openslr43_vs_pujan_exact_text_20260715.summary.json").read_text()
        )

        self.assertEqual(candidate["wav_files"], 2064)
        self.assertEqual(candidate["duration_hours"], 2.796025)
        self.assertEqual(candidate["counted_clean_hours"], 0.0)
        self.assertEqual(sha256_file(hits), overlap["hits_sha256"])
        self.assertEqual(
            overlap["source_manifest_sha256"],
            "4075ea038ec94904e1c47c92d84ca18c9a926ab77907ecf6555b4c677e0fd5e3",
        )
        self.assertEqual(
            overlap["reference_manifests"][0]["sha256"],
            "5fb0da47237991ffd2b026314a7679cb452a081774354eb2d4054b54095462a5",
        )
        self.assertEqual(overlap["source_rows"], 2064)
        self.assertEqual(overlap["source_overlap_rows"], 2064)
        self.assertEqual(overlap["source_nonoverlap_rows"], 0)
        self.assertEqual(overlap["counted_hours"], 0.0)


if __name__ == "__main__":
    unittest.main()
