from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_infobay_source_cards.py"
SPEC = importlib.util.spec_from_file_location("audit_infobay_source_cards", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


def git_blob(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()


class InfoBaySourceCardTests(unittest.TestCase):
    def fixture(self, root: Path, channel: str) -> tuple[Path, Path, Path]:
        card = root / channel / "README.md"
        card.parent.mkdir()
        data = (
            "---\nlicense: cc-by-4.0\n---\n"
            f"235,410 hours of processed Nepalese {channel}-channel calls, "
            "containing 2,000,000 hours across 32 languages.\n"
            "Duration: 235,410 hours\nSampling Rate: 8000 Hz\n"
            "Procured through formal agreements. It contains only sample data. "
            "This dataset is provided for research and educational purposes only. "
            "Enterprise licensing options are available.\n"
        ).encode()
        card.write_bytes(data)
        inventory_path = root / f"{channel}_inventory.json"
        inventory_path.write_text(
            json.dumps(
                {
                    "status": "verified",
                    "repo_id": f"owner/{channel}",
                    "resolved_revision": f"{channel}-revision",
                    "audio_file_count": 3,
                    "audio_bytes": 100,
                    "support_files": [
                        {
                            "path": "README.md",
                            "size": len(data),
                            "blob_id": git_blob(data),
                        }
                    ],
                }
            )
        )
        retrieval_path = root / f"{channel}_retrieval.jsonl"
        retrieval_path.write_text(
            json.dumps(
                {
                    "source_path": "README.md",
                    "local_path": str(card.resolve()),
                    "status": "verified",
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )
            + "\n"
        )
        return inventory_path, retrieval_path, card

    def test_identical_listing_claims_are_not_summed_as_unique_hours(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            single = self.fixture(root, "single")
            dual = self.fixture(root, "dual")
            output = root / "audit.json"
            result = audit_script.audit(*single, *dual, output)
        self.assertEqual(result["listing_claim_sum_hours"], 470820.0)
        self.assertIsNone(result["combined_unique_claimed_hours"])
        self.assertEqual(result["candidate_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)
        self.assertEqual(result["full_dataset_rights_status"], "permission_required")
        self.assertIn("8_khz_telephony", result["tts_risks"])

    def test_tampered_card_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            single = self.fixture(root, "single")
            dual = self.fixture(root, "dual")
            single[2].write_text(single[2].read_text().replace("8000", "16000"))
            with self.assertRaisesRegex(ValueError, "size mismatch|Git blob mismatch"):
                audit_script.audit(*single, *dual, root / "audit.json")


if __name__ == "__main__":
    unittest.main()
