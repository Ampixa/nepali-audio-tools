import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_queryable_counting_receipt.py"
SPEC = importlib.util.spec_from_file_location(
    "audit_queryable_counting_receipt", SCRIPT
)
receipt = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(receipt)
SCRIPTS = Path(__file__).parents[1] / "scripts"
SOURCES = Path(__file__).parents[1] / "sources"


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


contract_auditor = load_script("audit_queryable_corpus_contract")
object_auditor = load_script("audit_queryable_audio_objects")
listening_auditor = load_script("audit_queryable_listening_reviews")
packaging_chain_auditor = load_script("audit_queryable_audio_packaging_chain")
source_map_builder = load_script("build_queryable_audio_source_map")
object_stager = load_script("stage_queryable_audio_objects")
object_ledger_builder = load_script("build_queryable_audio_object_ledger")
checkpoint_builder = load_script("build_tts_program_checkpoint")


class QueryableCountingReceiptTests(unittest.TestCase):
    def sha256(self, path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def write_json(self, root: Path, name: str, value: dict) -> Path:
        path = root / name
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def fixture(self, root: Path, final_rows: int = 2, final_hours: float = 1.25):
        segments = root / "segments.parquet"
        speakers = root / "speakers.parquet"
        segments.write_bytes(b"pinned-segments")
        speakers.write_bytes(b"pinned-speakers")
        segment_hash = self.sha256(segments)
        speaker_hash = self.sha256(speakers)
        sources = []
        for name in ("publisher.py", "contract.py", "objects.py", "listening.py"):
            path = root / name
            path.write_text(f"# {name}\n", encoding="utf-8")
            sources.append(path)
        object_ledger = root / "object-ledger.jsonl"
        object_ledger.write_text("{}\n", encoding="utf-8")
        review_ledger = root / "review-ledger.jsonl"
        review_ledger.write_text("{}\n", encoding="utf-8")
        protocol = self.write_json(
            root, "review-protocol.json", {"version": "test-review-v1"}
        )
        validations = {key: True for key in receipt.PUBLISHER_VALIDATIONS}
        depth = {
            "speakers_ge_10h": 3,
            "speakers_ge_20h": 2,
            "speakers_ge_50h": 1,
            "female_speakers_ge_10h": 2,
            "female_speakers_ge_20h": 1,
            "female_speakers_ge_50h": 1,
        }
        publisher = {
            "status": "complete",
            "publisher_version": receipt.PUBLISHER_VERSION,
            "final_quality_policy_version": receipt.QUALITY_POLICY_VERSION,
            "source_policy_sha256": "a" * 64,
            "published_rows": 5,
            "published_hours": 2.0,
            "contract_complete_rows": 4,
            "final_accepted_hours": final_hours,
            "by_acceptance_status": [
                {
                    "acceptance_status": "final_accepted",
                    "rows": final_rows,
                    "hours": final_hours,
                }
            ],
            "out_segments": str(segments.resolve()),
            "out_segments_sha256": segment_hash,
            "out_speakers": str(speakers.resolve()),
            "out_speakers_sha256": speaker_hash,
            "validations": validations,
            **depth,
        }
        contract = {
            "status": "passed",
            "auditor_version": receipt.CONTRACT_AUDITOR_VERSION,
            "ready_for_counting": True,
            "issue_count": 0,
            "issue_counts": {},
            "segments": str(segments.resolve()),
            "segments_sha256": segment_hash,
            "speakers": str(speakers.resolve()),
            "speakers_sha256": speaker_hash,
            "rows": 5,
            "hours": 2.0,
            "contract_complete_rows": 4,
            "final_accepted_rows": final_rows,
            "final_accepted_hours": final_hours,
            "final_quality_policy_version": receipt.QUALITY_POLICY_VERSION,
            "source_policy_sha256": "a" * 64,
            "scorecard": depth,
        }
        objects = {
            "status": "passed",
            "auditor_version": receipt.OBJECT_AUDITOR_VERSION,
            "ready_for_counting": True,
            "issue_count": 0,
            "issue_counts": {},
            "segments": str(segments.resolve()),
            "segments_sha256": segment_hash,
            "final_rows": final_rows,
            "unique_final_audio_refs": final_rows,
            "unique_ledger_objects": final_rows,
            "content_hash_verification_requested": True,
            "content_hash_verified_objects": final_rows,
            "content_hash_verified_bytes": final_rows,
            "object_ledger": str(object_ledger.resolve()),
            "object_ledger_sha256": self.sha256(object_ledger),
        }
        listening = {
            "status": "passed",
            "auditor_version": receipt.LISTENING_AUDITOR_VERSION,
            "ready_for_counting": True,
            "issue_count": 0,
            "issue_counts": {},
            "segments": str(segments.resolve()),
            "segments_sha256": segment_hash,
            "segment_rows": 5,
            "final_rows": final_rows,
            "final_rows_with_required_passes": final_rows,
            "review_rows": final_rows * 2,
            "full_playback_confirmed_rows": final_rows * 2,
            "minimum_passes": 2,
            "review_ledger": str(review_ledger.resolve()),
            "review_ledger_sha256": self.sha256(review_ledger),
            "review_protocols": [
                {
                    "path": str(protocol.resolve()),
                    "sha256": self.sha256(protocol),
                    "version": "test-review-v1",
                }
            ],
        }
        reports = [
            self.write_json(root, "publisher.json", publisher),
            self.write_json(root, "contract.json", contract),
            self.write_json(root, "objects.json", objects),
            self.write_json(root, "listening.json", listening),
        ]

        def evidence(path: Path) -> dict[str, str]:
            return {"path": str(path.resolve()), "sha256": self.sha256(path)}

        packaging_artifacts = {}
        for name in (
            "quality-ledger.jsonl",
            "source-map-summary.json",
            "source-map.jsonl",
            "stager-summary.json",
            "object-map.jsonl",
            "object-ledger-summary.json",
        ):
            path = root / name
            path.write_text("{}\n", encoding="utf-8")
            packaging_artifacts[name] = path
        packaging_sources = {}
        for name in ("source-map-builder.py", "stager.py", "object-builder.py"):
            path = root / name
            path.write_text(f"# {name}\n", encoding="utf-8")
            packaging_sources[name] = path
        packaging_source = root / "packaging-chain.py"
        packaging_source.write_text("# packaging-chain.py\n", encoding="utf-8")
        packaging = self.write_json(
            root,
            "packaging.json",
            {
                "status": "passed",
                "auditor_version": receipt.PACKAGING_CHAIN_AUDITOR_VERSION,
                "quality_policy_version": receipt.QUALITY_POLICY_VERSION,
                "final_rows": final_rows,
                "unique_objects": final_rows,
                "unique_object_bytes": final_rows,
                "content_hash_verified_objects": final_rows,
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
                "ready_for_counting_receipt": True,
                "evidence": {
                    "segments": evidence(segments),
                    "quality_ledger": evidence(
                        packaging_artifacts["quality-ledger.jsonl"]
                    ),
                    "source_map_summary": evidence(
                        packaging_artifacts["source-map-summary.json"]
                    ),
                    "source_map": evidence(packaging_artifacts["source-map.jsonl"]),
                    "stager_summary": evidence(
                        packaging_artifacts["stager-summary.json"]
                    ),
                    "object_map": evidence(packaging_artifacts["object-map.jsonl"]),
                    "object_ledger_summary": evidence(
                        packaging_artifacts["object-ledger-summary.json"]
                    ),
                    "object_ledger": evidence(object_ledger),
                    "object_audit": evidence(reports[2]),
                    "sources": {
                        "source_map_builder": evidence(
                            packaging_sources["source-map-builder.py"]
                        ),
                        "stager": evidence(packaging_sources["stager.py"]),
                        "object_ledger_builder": evidence(
                            packaging_sources["object-builder.py"]
                        ),
                        "object_auditor": evidence(sources[2]),
                        "packaging_auditor": evidence(packaging_source),
                    },
                },
            },
        )
        args = []
        for path in reports:
            args.extend((path, self.sha256(path)))
        args.extend((segments, segment_hash, speakers, speaker_hash))
        for path in sources:
            args.extend((path, self.sha256(path)))
        args.extend(
            (
                object_ledger,
                self.sha256(object_ledger),
                review_ledger,
                self.sha256(review_ledger),
                [protocol],
                [self.sha256(protocol)],
                packaging,
                self.sha256(packaging),
                packaging_source,
                self.sha256(packaging_source),
            )
        )
        return (
            args,
            [*reports, packaging],
            [*sources, packaging_source],
            segments,
            speakers,
        )

    def test_seals_joint_nonzero_counting_evidence(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            args, _, _, _, _ = self.fixture(Path(temp_dir))
            report = receipt.audit(*args)
        self.assertTrue(report["ready_for_counting"])
        self.assertEqual(report["final_accepted_rows"], 2)
        self.assertEqual(report["final_accepted_hours"], 1.25)
        self.assertEqual(report["minimum_listening_passes"], 2)
        self.assertEqual(report["speakers_ge_50h"], 1)
        self.assertEqual(
            report["evidence"]["sources"]["receipt_auditor"]["path"],
            str(SCRIPT.resolve()),
        )
        self.assertEqual(
            report["evidence"]["sources"]["receipt_auditor"]["sha256"],
            self.sha256(SCRIPT),
        )

    def test_seals_reports_emitted_by_all_real_auditors(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            policy = self.write_json(
                root,
                "policy.json",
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
            policy_hash = self.sha256(policy)
            row = {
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
            segments = root / "segments.parquet"
            speakers = root / "speakers.parquet"
            pq.write_table(pa.Table.from_pylist([row]), segments)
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

            segment_hash = self.sha256(segments)
            source_root = root / "source-audio"
            source_audio = source_root / "speaker" / "segment-1.wav"
            source_audio.parent.mkdir(parents=True)
            source_audio.write_bytes(b"audio")
            quality_ledger = root / "quality-ledger.jsonl"
            quality_ledger.write_text(
                json.dumps(
                    {
                        "id": "segment-1",
                        "resolved_audio_path": str(source_audio.resolve()),
                        "audio_sha256": self.sha256(source_audio),
                        "audio_bytes": source_audio.stat().st_size,
                        "quality_policy_version": receipt.QUALITY_POLICY_VERSION,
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
            source_output = root / "source-output"
            source_map = source_output / "source-map.jsonl"
            source_map_summary = source_output / "summary.json"
            source_map_builder.build(
                segments,
                segment_hash,
                quality_ledger,
                self.sha256(quality_ledger),
                source_root,
                source_map,
                source_map_summary,
                batch_size=1,
                commit_interval=1,
            )
            package = root / "package"
            object_stager.stage(
                segments,
                segment_hash,
                source_map,
                self.sha256(source_map),
                source_root,
                package,
                batch_size=1,
                commit_interval=1,
            )
            object_map = package / "final_audio_object_map.jsonl"
            object_ledger_output = root / "object-ledger-output"
            object_ledger = object_ledger_output / "objects.jsonl"
            object_ledger_summary = object_ledger_output / "summary.json"
            object_ledger_builder.build(
                segments,
                segment_hash,
                object_map,
                self.sha256(object_map),
                package / "audio",
                object_ledger,
                object_ledger_summary,
                batch_size=1,
                commit_interval=1,
            )
            objects = object_auditor.audit(
                segments,
                object_ledger,
                package / "audio",
                expected_segments_sha256=segment_hash,
                expected_ledger_sha256=self.sha256(object_ledger),
                batch_size=1,
            )
            object_report = self.write_json(root, "objects.json", objects)
            packaging_path = root / "packaging.json"
            packaging = packaging_chain_auditor.audit(
                segments,
                segment_hash,
                quality_ledger,
                self.sha256(quality_ledger),
                source_map_summary,
                self.sha256(source_map_summary),
                source_map,
                self.sha256(source_map),
                package / "summary.json",
                self.sha256(package / "summary.json"),
                object_map,
                self.sha256(object_map),
                object_ledger_summary,
                self.sha256(object_ledger_summary),
                object_ledger,
                self.sha256(object_ledger),
                object_report,
                self.sha256(object_report),
                SCRIPTS / "build_queryable_audio_source_map.py",
                self.sha256(SCRIPTS / "build_queryable_audio_source_map.py"),
                SCRIPTS / "stage_queryable_audio_objects.py",
                self.sha256(SCRIPTS / "stage_queryable_audio_objects.py"),
                SCRIPTS / "build_queryable_audio_object_ledger.py",
                self.sha256(SCRIPTS / "build_queryable_audio_object_ledger.py"),
                SCRIPTS / "audit_queryable_audio_objects.py",
                self.sha256(SCRIPTS / "audit_queryable_audio_objects.py"),
            )
            self.write_json(root, "packaging.json", packaging)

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
                        "review_protocol_sha256": self.sha256(protocol),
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
            listening = listening_auditor.audit(
                segments,
                reviews,
                batch_size=1,
                review_protocol_paths=[protocol],
            )

            segment_hash = self.sha256(segments)
            speaker_hash = self.sha256(speakers)
            depth = contract["scorecard"]
            publisher = {
                "status": "complete",
                "publisher_version": receipt.PUBLISHER_VERSION,
                "final_quality_policy_version": receipt.QUALITY_POLICY_VERSION,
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
                "out_segments_sha256": segment_hash,
                "out_speakers": str(speakers.resolve()),
                "out_speakers_sha256": speaker_hash,
                "validations": {key: True for key in receipt.PUBLISHER_VALIDATIONS},
                **depth,
            }
            report_paths = [
                self.write_json(root, "publisher.json", publisher),
                self.write_json(root, "contract.json", contract),
                object_report,
                self.write_json(root, "listening.json", listening),
            ]
            args = []
            for path in report_paths:
                args.extend((path, self.sha256(path)))
            args.extend((segments, segment_hash, speakers, speaker_hash))
            for path in (
                SCRIPTS / "publish_queryable_corpus.py",
                SCRIPTS / "audit_queryable_corpus_contract.py",
                SCRIPTS / "audit_queryable_audio_objects.py",
                SCRIPTS / "audit_queryable_listening_reviews.py",
            ):
                args.extend((path, self.sha256(path)))
            args.extend(
                (
                    object_ledger,
                    self.sha256(object_ledger),
                    reviews,
                    self.sha256(reviews),
                    [protocol],
                    [self.sha256(protocol)],
                )
            )
            args.extend(
                (
                    packaging_path,
                    self.sha256(packaging_path),
                    SCRIPTS / "audit_queryable_audio_packaging_chain.py",
                    self.sha256(SCRIPTS / "audit_queryable_audio_packaging_chain.py"),
                )
            )
            sealed = receipt.audit(*args)
            checkpoint_summary = checkpoint_builder.build_queryable_counting_summary(
                sealed, report_paths[0], publisher
            )

        self.assertTrue(contract["ready_for_counting"])
        self.assertTrue(objects["ready_for_counting"])
        self.assertTrue(packaging["ready_for_counting_receipt"])
        self.assertTrue(listening["ready_for_counting"])
        self.assertEqual(sealed["final_accepted_rows"], 1)
        self.assertEqual(sealed["final_accepted_hours"], 0.001389)
        self.assertTrue(checkpoint_summary["packaging_chain_verified"])
        self.assertEqual(
            sealed["evidence"]["packaging_chain_audit"]["path"],
            str(packaging_path.resolve()),
        )

    def test_zero_hour_package_can_be_sealed_without_counting_hours(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            args, _, _, _, _ = self.fixture(Path(temp_dir), 0, 0.0)
            report = receipt.audit(*args)
        self.assertEqual(report["final_accepted_hours"], 0.0)
        self.assertEqual(report["counted_hours"], 0.0)

    def test_rejects_changed_input_report(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            args, reports, _, _, _ = self.fixture(Path(temp_dir))
            reports[0].write_text("{}\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "publisher summary"):
                receipt.audit(*args)

    def test_rejects_changed_published_artifact(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            args, _, _, segments, _ = self.fixture(Path(temp_dir))
            segments.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "segments"):
                receipt.audit(*args)

    def test_rejects_cross_report_segment_identity_mismatch(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            args, reports, _, _, _ = self.fixture(root)
            report = json.loads(reports[2].read_text(encoding="utf-8"))
            report["segments_sha256"] = "b" * 64
            reports[2] = self.write_json(root, "objects.json", report)
            args[5] = self.sha256(reports[2])
            packaging = json.loads(reports[4].read_text(encoding="utf-8"))
            packaging["evidence"]["object_audit"]["sha256"] = args[5]
            reports[4].write_text(
                json.dumps(packaging, sort_keys=True) + "\n", encoding="utf-8"
            )
            args[27] = self.sha256(reports[4])
            with self.assertRaisesRegex(ValueError, "object audit segments hash"):
                receipt.audit(*args)

    def test_rejects_failed_independent_audit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            args, reports, _, _, _ = self.fixture(root)
            report = json.loads(reports[1].read_text(encoding="utf-8"))
            report.update(status="failed", ready_for_counting=False, issue_count=1)
            report["issue_counts"] = {"bad": 1}
            reports[1] = self.write_json(root, "contract.json", report)
            args[3] = self.sha256(reports[1])
            with self.assertRaisesRegex(ValueError, "contract audit status"):
                receipt.audit(*args)

    def test_rejects_publisher_contract_hour_mismatch(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            args, reports, _, _, _ = self.fixture(root)
            report = json.loads(reports[1].read_text(encoding="utf-8"))
            report["final_accepted_hours"] = 1.0
            reports[1] = self.write_json(root, "contract.json", report)
            args[3] = self.sha256(reports[1])
            with self.assertRaisesRegex(ValueError, "contract final accepted hours"):
                receipt.audit(*args)

    def test_rejects_incomplete_object_hash_verification(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            args, reports, _, _, _ = self.fixture(root)
            report = json.loads(reports[2].read_text(encoding="utf-8"))
            report["content_hash_verified_objects"] = 1
            reports[2] = self.write_json(root, "objects.json", report)
            args[5] = self.sha256(reports[2])
            packaging = json.loads(reports[4].read_text(encoding="utf-8"))
            packaging["evidence"]["object_audit"]["sha256"] = args[5]
            reports[4].write_text(
                json.dumps(packaging, sort_keys=True) + "\n", encoding="utf-8"
            )
            args[27] = self.sha256(reports[4])
            with self.assertRaisesRegex(ValueError, "verified object count"):
                receipt.audit(*args)

    def test_rejects_final_rows_without_required_listening_passes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            args, reports, _, _, _ = self.fixture(root)
            report = json.loads(reports[3].read_text(encoding="utf-8"))
            report["final_rows_with_required_passes"] = 1
            reports[3] = self.write_json(root, "listening.json", report)
            args[7] = self.sha256(reports[3])
            with self.assertRaisesRegex(ValueError, "required passes"):
                receipt.audit(*args)

    def test_rejects_incomplete_full_playback_confirmation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            args, reports, _, _, _ = self.fixture(root)
            report = json.loads(reports[3].read_text(encoding="utf-8"))
            report["full_playback_confirmed_rows"] -= 1
            reports[3] = self.write_json(root, "listening.json", report)
            args[7] = self.sha256(reports[3])
            with self.assertRaisesRegex(
                ValueError, "full-playback confirmation coverage"
            ):
                receipt.audit(*args)

    def test_rejects_unpinned_or_changed_auditor_source(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            args, _, sources, _, _ = self.fixture(Path(temp_dir))
            sources[2].write_text("# changed\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "object_auditor source"):
                receipt.audit(*args)

    def test_rejects_changed_underlying_ledgers_and_protocol(self):
        cases = (
            ("object-ledger.jsonl", "object ledger"),
            ("review-ledger.jsonl", "review ledger"),
            ("review-protocol.json", "review protocol"),
        )
        for filename, expected_error in cases:
            with self.subTest(filename=filename):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    args, _, _, _, _ = self.fixture(root)
                    (root / filename).write_text("changed\n", encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, expected_error):
                        receipt.audit(*args)

    def test_rejects_changed_or_inconsistent_packaging_chain(self):
        cases = (
            ("report", "packaging chain audit"),
            ("nested_object_map", "packaging chain object_map evidence"),
            ("auditor_source", "packaging_chain_auditor source"),
        )
        for mutation, expected_error in cases:
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    args, reports, sources, _, _ = self.fixture(root)
                    if mutation == "report":
                        reports[4].write_text("{}\n", encoding="utf-8")
                    elif mutation == "nested_object_map":
                        (root / "object-map.jsonl").write_text(
                            "changed\n", encoding="utf-8"
                        )
                    else:
                        sources[4].write_text("# changed\n", encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, expected_error):
                        receipt.audit(*args)

    def test_rejects_resigned_packaging_row_or_byte_mismatch(self):
        cases = (
            ("final_rows", 1, "packaging chain final row count"),
            ("unique_object_bytes", 3, "packaging chain verified bytes"),
        )
        for field, value, expected_error in cases:
            with self.subTest(field=field):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    args, reports, _, _, _ = self.fixture(root)
                    packaging = json.loads(reports[4].read_text(encoding="utf-8"))
                    packaging[field] = value
                    reports[4].write_text(
                        json.dumps(packaging, sort_keys=True) + "\n",
                        encoding="utf-8",
                    )
                    args[27] = self.sha256(reports[4])
                    with self.assertRaisesRegex(ValueError, expected_error):
                        receipt.audit(*args)


if __name__ == "__main__":
    unittest.main()
