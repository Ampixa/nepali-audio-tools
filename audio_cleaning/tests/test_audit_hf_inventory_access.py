from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_inventory_access.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_inventory_access", SCRIPT)
audit_script = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit_script)


class HfInventoryAccessTests(unittest.TestCase):
    def inventory(self, root: Path) -> Path:
        path = root / "inventory.json"
        path.write_text(
            json.dumps(
                {
                    "status": "verified",
                    "repo_id": "owner/repo",
                    "resolved_revision": "revision",
                    "gated": "auto",
                    "files": [
                        {
                            "path": "data/info.json",
                            "size": 100,
                            "blob_id": "blob",
                            "lfs_sha256": None,
                        }
                    ],
                }
            )
        )
        return path

    def test_permanent_denial_is_recorded_without_payload(self):
        class Denied(Exception):
            response = SimpleNamespace(status_code=403)

        with tempfile.TemporaryDirectory() as temporary:
            inventory = self.inventory(Path(temporary))

            def probe(*_: str) -> None:
                raise Denied("denied")

            result = audit_script.audit_access(
                inventory, "data/info.json", "cached_token", probe
            )
        self.assertEqual(result["access_status"], "credential_not_authorized")
        self.assertEqual(result["http_status"], 403)
        self.assertFalse(result["payload_retrieved"])
        self.assertFalse(result["credential_value_recorded"])
        self.assertEqual(result["counted_hours"], 0.0)

    def test_authorized_dry_run_still_counts_zero(self):
        with tempfile.TemporaryDirectory() as temporary:
            inventory = self.inventory(Path(temporary))
            result = audit_script.audit_access(
                inventory, "data/info.json", "cached_token", lambda *_: object()
            )
        self.assertEqual(result["access_status"], "authorized_dry_run")
        self.assertEqual(result["http_status"], 200)
        self.assertFalse(result["payload_retrieved"])
        self.assertEqual(result["counted_hours"], 0.0)


if __name__ == "__main__":
    unittest.main()
