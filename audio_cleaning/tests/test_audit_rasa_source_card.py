from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_rasa_source_card.py"
SPEC = importlib.util.spec_from_file_location("audit_rasa_source_card", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


def git_blob(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()


class RasaSourceCardAuditTests(unittest.TestCase):
    def fixture(self, root: Path):
        readme = root / "README.md"
        readme.write_text(
            """---
dataset_info:
- config_name: Nepali
  features:
  - {name: filename, dtype: string}
  - {name: text, dtype: string}
  - {name: language, dtype: string}
  - {name: gender, dtype: string}
  - {name: style, dtype: string}
  - {name: duration, dtype: string}
  - {name: wav_path, dtype: string}
  - {name: audio, dtype: audio}
  splits:
  - {name: train, num_examples: 28128}
  - {name: test, num_examples: 3127}
  download_size: 123
license: cc-by-4.0
task_categories: [text-to-speech]
---
- **High-Quality Data**: 48 KHz, Mono
| Language | Speaker | Hours | Utterances |
| Nepali | Female | 28.74 | 16,016 |
| Nepali | Male | 26.36 | 15,239 |
""",
            encoding="utf-8",
        )
        revision = "a" * 40
        inventory = root / "inventory.json"
        inventory.write_text(
            json.dumps(
                {
                    "status": "verified",
                    "repo_id": "ai4bharat/Rasa",
                    "resolved_revision": revision,
                    "expected_license": "cc-by-4.0",
                    "parquet_file_count": 64,
                    "parquet_bytes": 123,
                    "support_files": [
                        {
                            "path": "README.md",
                            "size": readme.stat().st_size,
                            "blob_id": git_blob(readme.read_bytes()),
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        retrieval = root / "retrieval.jsonl"
        retrieval.write_text(
            json.dumps(
                {
                    "source_path": "README.md",
                    "local_path": str(readme),
                    "status": "verified",
                    "sha256": hashlib.sha256(readme.read_bytes()).hexdigest(),
                }
            )
            + "\n",
            encoding="utf-8",
        )
        return inventory, retrieval, readme

    def test_verified_source_card_preserves_fail_closed_opportunity(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inventory, retrieval, readme = self.fixture(root)
            result = auditor.audit(
                inventory, retrieval, readme, root / "summary.json"
            )
        self.assertEqual(result["candidate_rows"], 31255)
        self.assertEqual(result["candidate_hours"], 55.1)
        self.assertEqual(result["speaker_lanes"]["Female"]["hours"], 28.74)
        self.assertEqual(result["parquet_retrieval_status"], "not_retrieved_to_remote_worker")
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_tampered_source_card_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inventory, retrieval, readme = self.fixture(root)
            readme.write_text(readme.read_text().replace("48 KHz", "44 KHz"))
            with self.assertRaisesRegex(ValueError, "size mismatch|Git blob mismatch"):
                auditor.audit(inventory, retrieval, readme, root / "summary.json")


if __name__ == "__main__":
    unittest.main()
