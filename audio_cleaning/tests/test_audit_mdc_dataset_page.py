from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_mdc_dataset_page.py"
SPEC = importlib.util.spec_from_file_location("audit_mdc_dataset_page", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


DATASET_ID = "dataset-id"
NAME = "Dataset Name"
LICENSE_URL = "https://spdx.org/licenses/CC0-1.0.html"
SLUG = "dataset-slug"
ARCHIVE = "archive.tar.gz"
RELEASE = "cv-corpus-26.0-2026-06-12"
FORBIDDEN = ["Do not identify speakers.", "Do not re-host this dataset."]


def document(forbidden: list[str] = FORBIDDEN) -> bytes:
    json_ld = {
        "@type": "sc:Dataset",
        "@id": f"https://mozilladatacollective.com/datasets/{DATASET_ID}",
        "name": NAME,
        "inLanguage": "ne-NP",
        "license": LICENSE_URL,
        "citeAs": SLUG,
        "contentSize": "123",
    }
    visible = " ".join(
        [
            NAME,
            DATASET_ID,
            ARCHIVE,
            RELEASE,
            "The dataset contains 10 clips representing 2 hours of recorded speech (1.5 hours validated) from 3 speakers.",
            "The dataset contains 8 validated, 1 invalidated, and 1 unresolved clips. The average clip duration is 4 seconds.",
            *forbidden,
        ]
    )
    return (
        '<html><script>ordinaryScript()</script><script type="application/ld+json">'
        + json.dumps(json_ld)
        + "</script><body>"
        + visible
        + "</body></html>"
    ).encode()


def audit(raw_html: bytes):
    return auditor.audit_document(
        raw_html,
        DATASET_ID,
        NAME,
        "ne-NP",
        LICENSE_URL,
        SLUG,
        123,
        ARCHIVE,
        RELEASE,
        10,
        2.0,
        1.5,
        3,
        8,
        1,
        1,
        4.0,
        FORBIDDEN,
    )


class MdcDatasetPageAuditTests(unittest.TestCase):
    def test_verified_document_is_metadata_only(self):
        result = audit(document())
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["archive_retrieval_status"], "not_retrieved")
        self.assertEqual(result["counted_hours"], 0.0)

    def test_missing_forbidden_usage_fails_closed(self):
        result = audit(document(forbidden=[FORBIDDEN[0]]))
        self.assertEqual(result["status"], "blocked")
        self.assertIn("required_visible_text_7_missing", result["problems"])

    def test_json_ld_mismatch_fails_closed(self):
        result = audit(document().replace(b'"contentSize": "123"', b'"contentSize": "124"'))
        self.assertEqual(result["status"], "blocked")
        self.assertIn("json_ld_contentSize_mismatch", result["problems"])


if __name__ == "__main__":
    unittest.main()
