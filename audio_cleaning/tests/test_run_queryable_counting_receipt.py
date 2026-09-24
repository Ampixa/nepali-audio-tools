from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SOURCES = ROOT / "sources"
SCRIPT = SCRIPTS / "run_queryable_counting_receipt.py"
REPOSITORY_SOURCE_PINS = (
    SOURCES / "queryable_counting_receipt_runner_source_pins_v1.json"
)


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"test_{name}", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


runner = load_script("run_queryable_counting_receipt")
packaging_runner = load_script("run_queryable_audio_packaging")
contract_auditor = load_script("audit_queryable_corpus_contract")
receipt_auditor = load_script("audit_queryable_counting_receipt")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class QueryableCountingReceiptRunnerTests(unittest.TestCase):
    def write_json(self, path: Path, value: dict) -> Path:
        path.write_text(
            json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return path

    def write_source_pins(self, path: Path, module) -> Path:
        return self.write_json(
            path,
            {
                "version": module.SOURCE_PINS_VERSION,
                "sources": {
                    label: {"sha256": sha256_file(source_path)}
                    for label, source_path in module.SOURCE_PATHS.items()
                },
            },
        )

    def write_case(self, root: Path) -> dict[str, Path]:
        policy = self.write_json(
            root / "policy.json",
            {
                "version": "test-policy",
                "sources": {
                    "test": {
                        "license": "CC-BY-4.0",
                        "rights_status": "redistributable",
                        "rights_evidence_url": "https://example.test/rights",
                        "source_url": "https://example.test/source",
                    }
                },
            },
        )
        policy_hash = sha256_file(policy)
        segments = root / "segments.parquet"
        speakers = root / "speakers.parquet"
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {
                        "id": "segment-1",
                        "source": "test",
                        "tier": "clean_tts",
                        "who_quality": "upstream-id",
                        "audio_available": True,
                        "audio_ref": "accepted:segment-1",
                        "text": "test",
                        "duration_sec": 5.0,
                        "speaker_global_id": "speaker-1",
                        "gender": "F",
                        "genre": "read_speech",
                        "music_score": 0.0,
                        "music_heavy": False,
                        "snr_proxy_db": 25.0,
                        "cleanliness": "clean",
                        "source_url": "https://example.test/source",
                        "channel_id": "public:test",
                        "video_id": "public:segment-1",
                        "retrieval_id": "retrieval:segment-1",
                        "retrieved_at": "2026-07-15T00:00:00Z",
                        "transcript_source": "upstream",
                        "transcript_language": "ne",
                        "transcript_status": "source_verified",
                        "speaker_identity_quality": "upstream_id",
                        "audio_resolved_available": True,
                        "audio_resolved_ref": "accepted:segment-1",
                        "sample_rate": 16000,
                        "channels": 1,
                        "audio_fingerprint": "pcm-sha256:segment-1",
                        "license": "CC-BY-4.0",
                        "rights_status": "redistributable",
                        "rights_evidence_url": "https://example.test/rights",
                        "quality_cleanliness": "clean",
                        "quality_snr_proxy_db": 25.0,
                        "quality_music_score": 0.0,
                        "noise_score": 0.0,
                        "clipping_fraction": 0.0,
                        "silence_fraction": 0.01,
                        "pipeline_version": "test-v1",
                        "source_manifest_revision": "sha256:manifest",
                        "review_status": "human_pass",
                        "acceptance_status": "final_accepted",
                        "final_accepted": True,
                        "contract_version": contract_auditor.publisher.CONTRACT_VERSION,
                        "contract_complete": True,
                        "contract_missing_fields": "",
                        "source_policy_revision": policy_hash,
                        "publisher_version": contract_auditor.publisher.PUBLISHER_VERSION,
                        "published_at": "2026-07-15T00:00:00Z",
                    }
                ]
            ),
            segments,
        )
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {
                        "speaker_global_id": "speaker-1",
                        "gender": "F",
                        "final_accepted_hours": 5.0 / 3600.0,
                        "final_accepted_segments": 1,
                    }
                ]
            ),
            speakers,
        )
        contract = contract_auditor.audit(segments, speakers, policy, batch_size=1)
        contract_path = self.write_json(root / "contract.json", contract)

        depth = contract["scorecard"]
        publisher = {
            "status": "complete",
            "publisher_version": receipt_auditor.PUBLISHER_VERSION,
            "final_quality_policy_version": receipt_auditor.QUALITY_POLICY_VERSION,
            "source_policy_sha256": policy_hash,
            "published_rows": contract["rows"],
            "published_hours": contract["hours"],
            "contract_complete_rows": contract["contract_complete_rows"],
            "final_accepted_hours": contract["final_accepted_hours"],
            "by_acceptance_status": [
                {
                    "acceptance_status": "final_accepted",
                    "rows": contract["final_accepted_rows"],
                    "hours": contract["final_accepted_hours"],
                }
            ],
            "out_segments": str(segments.resolve()),
            "out_segments_sha256": sha256_file(segments),
            "out_speakers": str(speakers.resolve()),
            "out_speakers_sha256": sha256_file(speakers),
            "validations": {
                key: True for key in receipt_auditor.PUBLISHER_VALIDATIONS
            },
            **depth,
        }
        publisher_path = self.write_json(root / "publisher.json", publisher)

        source_root = root / "source-audio"
        source_audio = source_root / "speaker" / "segment-1.wav"
        source_audio.parent.mkdir(parents=True)
        source_audio.write_bytes(b"audio")
        quality_ledger = root / "quality.jsonl"
        quality_ledger.write_text(
            json.dumps(
                {
                    "id": "segment-1",
                    "resolved_audio_path": str(source_audio.resolve()),
                    "audio_sha256": sha256_file(source_audio),
                    "audio_bytes": source_audio.stat().st_size,
                    "quality_policy_version": receipt_auditor.QUALITY_POLICY_VERSION,
                    "quality_cleanliness": "clean",
                    "quality_pass": True,
                    "sample_rate": 16000,
                    "channels": 1,
                },
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        packaging_pins = self.write_source_pins(
            root / "packaging-pins.json", packaging_runner
        )
        packaging_output = root / "packaging-output"
        with mock.patch.object(
            packaging_runner, "require_heavy_worker", return_value=64 * 1024**3
        ):
            packaging_runner.run(
                segments,
                sha256_file(segments),
                quality_ledger,
                sha256_file(quality_ledger),
                source_root,
                packaging_pins,
                sha256_file(packaging_pins),
                packaging_output,
                batch_size=1,
                commit_interval=1,
            )

        protocol = SOURCES / "queryable_listening_review_protocol_v1.json"
        reviews = root / "reviews.jsonl"
        reviews.write_text(
            json.dumps(
                {
                    "review_id": "review-1",
                    "segment_id": "segment-1",
                    "reviewer_id": "reviewer-a",
                    "reviewed_at": "2026-07-15T00:00:00Z",
                    "review_protocol_version": "nepali_clean_tts_listening_v1",
                    "review_protocol_sha256": sha256_file(protocol),
                    "full_playback_confirmed": True,
                    "review_status": "human_pass",
                    "label_audio_clean": True,
                    "label_text_match": True,
                    "label_single_speaker": True,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        source_pins = self.write_source_pins(root / "receipt-pins.json", runner)
        return {
            "publisher": publisher_path,
            "contract": contract_path,
            "speakers": speakers,
            "packaging_summary": packaging_output / "summary.json",
            "reviews": reviews,
            "protocol": protocol,
            "source_pins": source_pins,
            "output_root": root / "receipt-output",
        }

    def run_case(self, case: dict[str, Path]):
        with mock.patch.object(
            runner, "require_heavy_worker", return_value=64 * 1024**3
        ) as guard:
            result = runner.run(
                case["publisher"],
                sha256_file(case["publisher"]),
                case["contract"],
                sha256_file(case["contract"]),
                case["speakers"],
                sha256_file(case["speakers"]),
                case["packaging_summary"],
                sha256_file(case["packaging_summary"]),
                case["reviews"],
                sha256_file(case["reviews"]),
                [case["protocol"]],
                [sha256_file(case["protocol"])],
                case["source_pins"],
                sha256_file(case["source_pins"]),
                case["output_root"],
                minimum_passes=1,
                batch_size=1,
            )
        guard.assert_called_once_with(
            "production queryable listening audit and counting receipt"
        )
        return result

    def test_real_chain_emits_v3_receipt_without_updating_checkpoint(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            result = self.run_case(case)
            receipt = json.loads(
                (case["output_root"] / "counting_receipt.json").read_text()
            )

        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["final_accepted_rows"], 1)
        self.assertEqual(result["final_accepted_hours"], 0.001389)
        self.assertTrue(result["ready_for_checkpoint_validation"])
        self.assertFalse(result["authoritative_checkpoint_updated"])
        self.assertEqual(receipt["auditor_version"], "queryable_counting_receipt_auditor_v4")
        self.assertTrue(receipt["ready_for_counting"])

    def test_host_guard_fails_before_inputs_are_read(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with mock.patch.object(
                runner,
                "require_heavy_worker",
                side_effect=RuntimeError("refusing local host"),
            ):
                with self.assertRaisesRegex(RuntimeError, "refusing local host"):
                    runner.run(
                        root / "missing-publisher",
                        "0" * 64,
                        root / "missing-contract",
                        "0" * 64,
                        root / "missing-speakers",
                        "0" * 64,
                        root / "missing-packaging",
                        "0" * 64,
                        root / "missing-reviews",
                        "0" * 64,
                        [],
                        [],
                        root / "missing-pins",
                        "0" * 64,
                        root / "output",
                    )
            self.assertFalse((root / "output").exists())

    def test_changed_explicit_inputs_fail_without_output(self):
        mutations = (
            "publisher",
            "contract",
            "speakers",
            "packaging_summary",
            "reviews",
            "protocol",
            "source_pin",
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    hashes = {key: sha256_file(case[key]) for key in mutations[:-1]}
                    if mutation == "source_pin":
                        pins = json.loads(case["source_pins"].read_text())
                        pins["sources"]["receipt_auditor"]["sha256"] = "0" * 64
                        self.write_json(case["source_pins"], pins)
                    else:
                        hashes[mutation] = "0" * 64
                    with mock.patch.object(
                        runner, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
                            runner.run(
                                case["publisher"],
                                hashes["publisher"],
                                case["contract"],
                                hashes["contract"],
                                case["speakers"],
                                hashes["speakers"],
                                case["packaging_summary"],
                                hashes["packaging_summary"],
                                case["reviews"],
                                hashes["reviews"],
                                [case["protocol"]],
                                [hashes["protocol"]],
                                case["source_pins"],
                                sha256_file(case["source_pins"]),
                                case["output_root"],
                                batch_size=1,
                            )
                    self.assertFalse(case["output_root"].exists())

    def test_resigned_changed_packaging_artifact_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            packaging = json.loads(case["packaging_summary"].read_text())
            object_ledger = Path(packaging["artifacts"]["object_ledger"]["path"])
            object_ledger.chmod(0o600)
            object_ledger.write_text(
                object_ledger.read_text(encoding="utf-8") + "{}\n", encoding="utf-8"
            )
            packaging["artifacts"]["object_ledger"]["sha256"] = sha256_file(
                object_ledger
            )
            self.write_json(case["packaging_summary"], packaging)

            with mock.patch.object(
                runner, "require_heavy_worker", return_value=64 * 1024**3
            ):
                with self.assertRaisesRegex(
                    ValueError, "packaging chain object_ledger evidence"
                ):
                    self.run_case(case)
            self.assertFalse(case["output_root"].exists())

    def test_failed_listening_audit_removes_partial_output_and_lock(self):
        for mutation in ("reject", "playback"):
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    review = json.loads(case["reviews"].read_text())
                    if mutation == "reject":
                        review["review_status"] = "human_reject"
                        review["label_audio_clean"] = False
                    else:
                        review["full_playback_confirmed"] = False
                    case["reviews"].write_text(
                        json.dumps(review) + "\n", encoding="utf-8"
                    )
                    lock = case["output_root"].parent / (
                        f".{case['output_root'].name}.counting-receipt-runner.lock"
                    )

                    with mock.patch.object(
                        runner, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(
                            ValueError, "listening audit did not pass"
                        ):
                            self.run_case(case)
                    self.assertFalse(case["output_root"].exists())
                    self.assertFalse(lock.exists())

    def test_output_and_lock_collisions_fail_closed(self):
        for collision in ("output", "lock"):
            with self.subTest(collision=collision):
                with tempfile.TemporaryDirectory() as temp_dir:
                    case = self.write_case(Path(temp_dir))
                    if collision == "output":
                        case["output_root"].mkdir()
                        expected = "output root already exists"
                    else:
                        lock = case["output_root"].parent / (
                            f".{case['output_root'].name}.counting-receipt-runner.lock"
                        )
                        lock.mkdir()
                        expected = "counting receipt runner lock already exists"
                    with mock.patch.object(
                        runner, "require_heavy_worker", return_value=64 * 1024**3
                    ):
                        with self.assertRaisesRegex(ValueError, expected):
                            self.run_case(case)

    def test_receipt_failure_removes_partial_output_and_lock(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            case = self.write_case(Path(temp_dir))
            lock = case["output_root"].parent / (
                f".{case['output_root'].name}.counting-receipt-runner.lock"
            )
            with (
                mock.patch.object(
                    runner, "require_heavy_worker", return_value=64 * 1024**3
                ),
                mock.patch.object(
                    runner.receipt_auditor,
                    "audit",
                    side_effect=RuntimeError("receipt failed"),
                ),
            ):
                with self.assertRaisesRegex(RuntimeError, "receipt failed"):
                    self.run_case(case)
            self.assertFalse(case["output_root"].exists())
            self.assertFalse(lock.exists())

    def test_repository_source_pins_match_runner_sources(self):
        pins = json.loads(REPOSITORY_SOURCE_PINS.read_text(encoding="utf-8"))

        self.assertEqual(pins["version"], runner.SOURCE_PINS_VERSION)
        self.assertEqual(set(pins["sources"]), set(runner.SOURCE_PATHS))
        for label, source_path in runner.SOURCE_PATHS.items():
            self.assertEqual(
                pins["sources"][label],
                {"sha256": sha256_file(source_path)},
            )


if __name__ == "__main__":
    unittest.main()
