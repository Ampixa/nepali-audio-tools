from __future__ import annotations

import importlib.util
import json
import math
import tempfile
import unittest
import wave
from array import array
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "build_openslr143_manifest.py"
SPEC = importlib.util.spec_from_file_location("build_openslr143_manifest", SCRIPT)
builder = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(builder)


class OpenSLR143ManifestTests(unittest.TestCase):
    def write_tone(self, path: Path, frequency: float) -> None:
        sample_rate = 22050
        samples = array(
            "h",
            (
                int(0.1 * 32767 * math.sin(2 * math.pi * frequency * i / sample_rate))
                for i in range(sample_rate)
            ),
        )
        with wave.open(str(path), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(sample_rate)
            output.writeframes(samples.tobytes())

    def test_builds_queryable_fail_closed_rows(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.write_tone(root / "Voice1.wav", 220.0)
            self.write_tone(root / "Voice2.wav", 330.0)
            female = root / "FemaleVoice.tsv"
            male = root / "MaleVoice.tsv"
            female.write_text("audio_id\tsentence\nVoice1\tमहिला वाक्य\n", encoding="utf-8")
            male.write_text("audio_id\tsentence\nVoice2\tपुरुष वाक्य\n", encoding="utf-8")
            manifest = root / "manifest.jsonl"
            summary = builder.build(
                root,
                female,
                male,
                "a" * 64,
                "2026-07-15T00:00:00Z",
                manifest,
                root / "summary.json",
            )
            rows = [json.loads(line) for line in manifest.read_text().splitlines()]
        self.assertEqual(summary["rows"], 2)
        self.assertEqual(summary["unique_pcm_sha256"], 2)
        self.assertEqual(summary["verified_individual_speakers"], 0)
        self.assertEqual(summary["final_accepted_hours"], 0.0)
        self.assertEqual({row["gender"] for row in rows}, {"F", "M"})
        self.assertTrue(all(row["speaker_global_id"] is None for row in rows))
        self.assertTrue(all(not row["final_accepted"] for row in rows))


if __name__ == "__main__":
    unittest.main()
