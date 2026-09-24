from __future__ import annotations

import importlib.util
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "extract_source_tar.py"
SPEC = importlib.util.spec_from_file_location("extract_source_tar", SCRIPT)
extractor = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(extractor)


class SourceTarExtractorTests(unittest.TestCase):
    def test_extracts_regular_files_and_writes_manifest(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive_path = root / "source.tgz"
            with tarfile.open(archive_path, "w:gz") as archive:
                value = b"audio"
                member = tarfile.TarInfo("source/audio/example.wav")
                member.size = len(value)
                archive.addfile(member, io.BytesIO(value))
            output_dir = root / "output"
            file_manifest = root / "files.jsonl"
            summary = extractor.extract(
                archive_path,
                extractor.sha256_file(archive_path),
                output_dir,
                file_manifest,
                root / "summary.json",
                root / "job.json",
                100,
                1000,
            )
            rows = [json.loads(line) for line in file_manifest.read_text().splitlines()]
            self.assertEqual((output_dir / "source/audio/example.wav").read_bytes(), b"audio")
        self.assertEqual(summary["status"], "complete")
        self.assertEqual(summary["files"], 1)
        self.assertEqual(rows[0]["path"], "source/audio/example.wav")
        self.assertEqual(summary["counted_hours"], 0.0)

    def test_rejects_parent_path(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            archive_path = Path(temp_dir) / "unsafe.tgz"
            with tarfile.open(archive_path, "w:gz") as archive:
                member = tarfile.TarInfo("../escape")
                member.size = 1
                archive.addfile(member, io.BytesIO(b"x"))
            with tarfile.open(archive_path, "r:*") as archive:
                with self.assertRaisesRegex(ValueError, "unsafe archive path"):
                    extractor.validate_members(archive, 100, 1000)


if __name__ == "__main__":
    unittest.main()
