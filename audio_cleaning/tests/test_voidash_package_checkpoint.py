from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path


CATALOG = (
    Path(__file__).resolve().parents[3]
    / "audio_cleaning"
    / "catalog"
    / "voidash_nepali_speech_corpus_v4_20260715"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class VoidashPackageCheckpointTests(unittest.TestCase):
    def test_private_package_remains_exact_v6_and_nonadditive(self):
        expected = {
            "inventory_20260715.json": "957de7fa44f21f226deeb49e02a16ca4f5f65eee0672e387dc5ba0c7191c18bd",
            "support_files_20260715.jsonl": "d9d1d6e867576587ef0dc5d97439b5a80bd7592bb160f9f69e47ab54beebe96c",
            "source/README.md": "779da9d0f5937ccc1323aacf0e09e932c8717a5408f789443e815b558951528c",
        }
        for relative, digest in expected.items():
            self.assertEqual(sha256_file(CATALOG / relative), digest)

        summary = json.loads(
            (CATALOG / "package_identity_20260715.json").read_text(encoding="utf-8")
        )
        self.assertEqual(summary["status"], "verified_nonadditive_v6_mirror")
        self.assertEqual(
            summary["segment_index_lfs_sha256"],
            "e6898ee511c77066a840d4d0e48842d89c53083b8a908e1480792fa6757e434c",
        )
        self.assertEqual(
            summary["speaker_index_lfs_sha256"],
            "9701e7e6cc2e2a465ace338cc58172ba59d1059b4b6ed1b3083078cf3d0a190f",
        )
        self.assertEqual(summary["source_card_baseline_label"], "v5")
        self.assertEqual(summary["source_card_claimed_rows"], 793973)
        self.assertEqual(summary["authoritative_frozen_v6_rows"], 791762)
        self.assertEqual(
            summary["source_card_status"],
            "stale_conflicts_with_exact_v6_index_hashes",
        )
        self.assertEqual(summary["prior_disjoint_additive_hours"], 0.0)
        self.assertEqual(summary["final_accepted_hours"], 0.0)


if __name__ == "__main__":
    unittest.main()
