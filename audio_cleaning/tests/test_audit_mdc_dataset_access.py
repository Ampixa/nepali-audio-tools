from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_mdc_dataset_access.py"
SPEC = importlib.util.spec_from_file_location("audit_mdc_dataset_access", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class MdcDatasetAccessAuditTests(unittest.TestCase):
    def test_missing_key_and_401_records_credential_gate(self):
        result = auditor.summarize(
            "dataset",
            False,
            {"status_code": 401, "payload": {"error": "Authentication Required"}},
        )
        self.assertEqual(result["status"], "credential_required")
        self.assertFalse(result["api_key_present"])
        self.assertFalse(result["api_key_value_recorded"])
        self.assertFalse(result["archive_retrieved"])
        self.assertEqual(result["counted_hours"], 0.0)

    def test_key_presence_never_records_value(self):
        result = auditor.summarize("dataset", True, {"status_code": 401})
        self.assertEqual(result["status"], "credential_available_not_used")
        self.assertTrue(result["api_key_present"])
        self.assertFalse(result["api_key_value_recorded"])

    def test_payload_decoder_preserves_only_error(self):
        result = auditor.decode_payload(b'{"error":"denied","token":"secret"}')
        self.assertEqual(result, {"error": "denied"})


if __name__ == "__main__":
    unittest.main()
