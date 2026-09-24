from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "audit_queryable_package_overlap.py"
)
SPEC = importlib.util.spec_from_file_location("audit_queryable_package_overlap", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class PackageOverlapTests(unittest.TestCase):
    def test_exact_subset_overlap(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            base_path = root / "base.parquet"
            manifest_path = root / "package.jsonl"
            pq.write_table(
                pa.Table.from_pylist(
                    [
                        {
                            "id": "iv_row1",
                            "source": "indicvoices_r",
                            "duration_sec": 2.5,
                            "text": "hello",
                            "speaker_global_id": "iv:s1",
                        },
                        {
                            "id": "iv_extra",
                            "source": "indicvoices_r",
                            "duration_sec": 1.0,
                            "text": "extra",
                            "speaker_global_id": "iv:s2",
                        },
                    ]
                ),
                base_path,
            )
            manifest_path.write_text(
                json.dumps(
                    {
                        "id": "row1",
                        "audio_path": "audio/row1.wav",
                        "duration": 2.5,
                        "text": "hello",
                        "speaker_id": "s1",
                        "gender": "Female",
                        "snr": 30.0,
                        "sha256": "abc",
                        "sample_rate": 48000,
                        "channels": 2,
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            result = auditor.audit(
                base_path,
                manifest_path,
                "indicvoices_r",
                "iv_",
                "iv:",
                0.001,
            )
            self.assertEqual(result["mapped_rows"], 1)
            self.assertEqual(result["base_rows_absent_from_package"], 1)
            self.assertTrue(result["ready_for_contract_mapping"])

    def test_mismatch_blocks_contract_mapping(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            base_path = root / "base.parquet"
            manifest_path = root / "package.jsonl"
            pq.write_table(
                pa.Table.from_pylist(
                    [
                        {
                            "id": "iv_row1",
                            "source": "indicvoices_r",
                            "duration_sec": 2.5,
                            "text": "base text",
                            "speaker_global_id": "iv:s1",
                        }
                    ]
                ),
                base_path,
            )
            manifest_path.write_text(
                json.dumps(
                    {
                        "id": "row1",
                        "duration": 3.0,
                        "text": "different",
                        "speaker_id": "other",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            result = auditor.audit(
                base_path,
                manifest_path,
                "indicvoices_r",
                "iv_",
                "iv:",
                0.001,
            )
            self.assertEqual(result["duration_mismatch_rows"], 1)
            self.assertEqual(result["text_mismatch_rows"], 1)
            self.assertEqual(result["speaker_mismatch_rows"], 1)
            self.assertFalse(result["ready_for_contract_mapping"])


if __name__ == "__main__":
    unittest.main()
