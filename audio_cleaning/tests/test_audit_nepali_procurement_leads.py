from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "audit_nepali_procurement_leads.py"
)
SPEC = importlib.util.spec_from_file_location("audit_nepali_procurement_leads", SCRIPT)
auditor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(auditor)


class ProcurementLeadAuditorTests(unittest.TestCase):
    def write(self, root: Path, name: str, markers) -> Path:
        path = root / name
        path.write_text("\n".join(markers), encoding="utf-8")
        return path

    def fixtures(self, root: Path):
        defined = self.write(
            root,
            "defined.html",
            [
                "117,652 hours of live, non-simulated conversations",
                "8kHz, 16 bit per channel",
                "Transcription, at either model or human quality, is available as a service",
                "Channel separation",
                "1-10m",
            ],
        )
        defined_terms = self.write(
            root,
            "defined_terms.html",
            [
                "non-exclusive, non-sublicensable, and non-transferable",
                "shall not disclose, release, distribute, or deliver the Data Assets",
                "commercial exploitation of models",
                "recognizable Text-to-Speech voices",
                "training and/or testing of speech",
                "delete, destroy, or return all copies of the Data",
                "applicable privacy and data protection laws",
            ],
        )
        ldcil = self.write(
            root,
            "ldcil.html",
            [
                "43:04:23 hours | 27.7 GB | 21,481 Audio Segments | 346 speakers",
                "187 female and 159 male native Nepali speakers",
                "phonetically normalized and orthographically normalized annotations",
                "Commercial User",
                "Undertaking_Commercial.pdf",
            ],
        )
        pangeanic = self.write(
            root,
            "pangeanic.html",
            [
                "23&nbsp;audio hours",
                "WAV / MP3",
                "Transcribed",
                "Speaker metadata",
                "Commercially licensable Nepali datasets",
                "custom Nepali data collection workflows",
            ],
        )
        terms = self.write(
            root,
            "ldcil_terms.txt",
            [
                "internally to develop any derived",
                "derivative work/product for commercial purposes",
                "shall refrain from direct commercial exploitation",
                "otherwise make publicly available",
                "does not automatically grant",
                "obligatory on the part of the end‐users to comply and remove",
                "derivative works shall be destroyed",
                'CONTENT (Linguistic Resources) IS PROVIDED BY LDC‐IL SOLELY, "AS IS"',
                "OR ANY WARRANTY OF NON‐",
                "INFRINGEMENT. THERE IS NO WARRANTY",
            ],
        )
        terms_pdf = root / "ldcil_terms.pdf"
        terms_pdf.write_bytes(b"test-pdf")
        return defined, defined_terms, ldcil, pangeanic, terms_pdf, terms

    def test_verified_claims_remain_noncounting(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = auditor.audit(*self.fixtures(Path(temp_dir)))
        self.assertEqual(report["status"], "verified_metadata_only")
        self.assertEqual(len(report["sources"]), 3)
        self.assertEqual(report["sources"][0]["claimed_hours"], 117652.0)
        self.assertTrue(
            report["sources"][0]["commercial_terms_findings"][
                "recognizable_contributor_tts_output_prohibited"
            ]
        )
        self.assertEqual(report["sources"][1]["claimed_female_speakers"], 187)
        self.assertFalse(
            report["sources"][1]["commercial_terms_findings"][
                "model_training_explicitly_named"
            ]
        )
        self.assertTrue(
            report["sources"][1]["commercial_terms_findings"][
                "written_clarification_required"
            ]
        )
        self.assertIsNone(report["combined_unique_claimed_hours"])
        self.assertEqual(report["final_accepted_hours"], 0.0)

    def test_missing_first_party_marker_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            defined, defined_terms, ldcil, pangeanic, terms_pdf, terms = (
                self.fixtures(Path(temp_dir))
            )
            pangeanic.write_text("23&nbsp;audio hours", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing expected"):
                auditor.audit(
                    defined, defined_terms, ldcil, pangeanic, terms_pdf, terms
                )


if __name__ == "__main__":
    unittest.main()
