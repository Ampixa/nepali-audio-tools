from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path


CATALOG = (
    Path(__file__).resolve().parents[3]
    / "audio_cleaning"
    / "catalog"
    / "aadarsh17_nepali_asr_public_20260715"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class AadarshCheckpointTests(unittest.TestCase):
    def test_gated_unknown_rights_source_remains_at_zero(self):
        expected = {
            "inventory_20260715.json": "2db29767255e3ea61997596347c5dda77c85c6910b8c21262322fc8b0dd911b3",
            "support_files_20260715.jsonl": "e79659310cfbbdc818ca3ad1e512beca5abe844f26c80a6fe62871bc2c833196",
            "source/README.md": "6a7a00b1f2f0534388860b2c73ef6ef0e78d29ac199f1e5137a6e19dc72c1f59",
            "access_20260715.json": "9e91d6ce90e77a29ebef1890f77837bf5681b1b09787a56014b11b12d39a297c",
        }
        for relative, digest in expected.items():
            self.assertEqual(sha256_file(CATALOG / relative), digest)

        summary = json.loads(
            (CATALOG / "source_card_audit_20260715.json").read_text(encoding="utf-8")
        )
        self.assertEqual(summary["status"], "blocked_missing_access_license_and_provenance")
        self.assertEqual(summary["source_card_rows"], 49216)
        self.assertEqual(summary["arrow_shards"], 34)
        self.assertEqual(summary["access_status"], "credential_not_authorized")
        self.assertEqual(summary["http_status"], 403)
        self.assertEqual(summary["rights_status"], "unknown_do_not_train")
        self.assertEqual(summary["recording_provenance_status"], "absent_from_source_card")
        self.assertEqual(summary["candidate_hours"], 0.0)
        self.assertEqual(summary["counted_hours"], 0.0)
        self.assertEqual(summary["final_accepted_hours"], 0.0)


if __name__ == "__main__":
    unittest.main()
