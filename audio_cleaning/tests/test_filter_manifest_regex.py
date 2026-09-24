from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "filter_manifest_regex.py"
SPEC = importlib.util.spec_from_file_location("filter_manifest_regex", SCRIPT)
filterer = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(filterer)


class ManifestRegexFilterTests(unittest.TestCase):
    def test_fullmatch_extracts_only_selected_rows(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.jsonl"
            source.write_text(
                "".join(
                    json.dumps(row) + "\n"
                    for row in [
                        {"id": "a", "path": "common_voice_ne-NP_1.wav", "duration_sec": 1},
                        {"id": "b", "path": "prefix_common_voice_ne-NP_2.wav", "duration_sec": 2},
                        {"id": "c", "path": "common_voice_ne-NP_3.wav", "duration_sec": 3},
                    ]
                ),
                encoding="utf-8",
            )
            output = root / "selected.jsonl"
            summary = filterer.filter_manifest(
                source,
                "path",
                r"common_voice_ne-NP_[0-9]+\.wav",
                output,
                root / "summary.json",
            )

        self.assertEqual(summary["selected_rows"], 2)
        self.assertEqual(summary["selected_hours"], 0.001111)
        self.assertEqual(summary["unique_selected_values"], 2)
        self.assertEqual(summary["counted_hours"], 0.0)

    def test_missing_ids_fail_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.jsonl"
            source.write_text('{"path":"a.wav"}\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing id"):
                filterer.filter_manifest(
                    source,
                    "path",
                    r".*",
                    root / "selected.jsonl",
                    root / "summary.json",
                )


if __name__ == "__main__":
    unittest.main()
