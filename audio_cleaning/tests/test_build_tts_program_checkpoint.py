import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "build_tts_program_checkpoint.py"
REFRESH_SCRIPT = SCRIPT.with_name("refresh_tts_program_checkpoint.sh")
SPEC = importlib.util.spec_from_file_location("build_tts_program_checkpoint", SCRIPT)
checkpoint = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(checkpoint)


class ProgramCheckpointTests(unittest.TestCase):
    def write(self, root: Path, name: str, value: dict) -> Path:
        path = root / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def inputs(self, root: Path, final_hours: float = 0.0) -> tuple[Path, ...]:
        config = self.write(
            root,
            "config.json",
            {
                "program_version": "test",
                "primary_worker": "omac",
                "milestones_hours": [10],
                "targets": {
                    "final_accepted_hours": 10,
                    "speakers_ge_10h": 1,
                    "speakers_ge_20h": 0,
                    "speakers_ge_50h": 0,
                    "female_speakers_ge_10h": 0,
                    "female_speakers_ge_20h": 0,
                    "female_speakers_ge_50h": 0,
                },
            },
        )
        publisher = self.write(
            root,
            "publisher.json",
            {
                "status": "complete",
                "published_rows": 2,
                "published_hours": 1.0,
                "final_accepted_hours": final_hours,
                "contract_complete_rows": 0,
                "validations": {
                    "unique_segment_ids": True,
                    "unique_speaker_ids": True,
                    "final_contract_audio_fingerprints_unique": True,
                    "final_contract_rights_allowed": True,
                },
            },
        )
        prior = self.write(
            root, "prior.json", {"status": "complete", "unique_video_ids": 3}
        )
        provenance = self.write(
            root,
            "provenance.json",
            {
                "status": "verified",
                "main_revision": "main",
                "parquet_revision": "parquet",
                "comparison": {"matching_shards": 1},
            },
        )
        overlap = self.write(
            root,
            "overlap.json",
            {
                "status": "complete",
                "ready_for_contract_mapping": False,
                "mapped_rows": 2,
                "mapped_base_hours": 1.0,
                "package_manifest_sha256": "sha",
            },
        )
        transfer = self.write(
            root, "transfer.json", {"job_id": "copy", "status": "running"}
        )
        return config, publisher, prior, provenance, overlap, transfer

    def write_counting_receipt(
        self, root: Path, publisher_path: Path, final_rows: int = 1
    ) -> tuple[Path, dict[str, Path]]:
        segments = root / "segments.parquet"
        speakers = root / "speakers.parquet"
        segments.write_bytes(b"segments")
        speakers.write_bytes(b"speakers")
        segments_hash = checkpoint.sha256_file(segments)
        speakers_hash = checkpoint.sha256_file(speakers)
        object_ledger = root / "objects.jsonl"
        object_ledger.write_text("{}\n", encoding="utf-8")
        review_ledger = root / "reviews.jsonl"
        review_ledger.write_text("{}\n", encoding="utf-8")
        review_protocol = self.write(
            root, "review-protocol.json", {"version": "test-review-v1"}
        )

        publisher = json.loads(publisher_path.read_text(encoding="utf-8"))
        publisher.update(
            {
                "publisher_version": checkpoint.QUERYABLE_PUBLISHER_VERSION,
                "final_quality_policy_version": "tts_final_quality_v1",
                "source_policy_sha256": "a" * 64,
                "out_segments": str(segments.resolve()),
                "out_segments_sha256": segments_hash,
                "out_speakers": str(speakers.resolve()),
                "out_speakers_sha256": speakers_hash,
            }
        )
        publisher.update(
            {
                metric: int(publisher.get(metric) or 0)
                for metric in checkpoint.DEPTH_METRICS
            }
        )
        final_hours = float(publisher.get("final_accepted_hours") or 0.0)
        publisher["by_acceptance_status"] = [
            {
                "acceptance_status": "final_accepted",
                "rows": final_rows,
                "hours": final_hours,
            }
        ]
        publisher_path.write_text(json.dumps(publisher), encoding="utf-8")

        passed = {
            "status": "passed",
            "ready_for_counting": True,
            "issue_count": 0,
            "issue_counts": {},
            "segments": str(segments.resolve()),
            "segments_sha256": segments_hash,
        }
        contract = self.write(
            root,
            "contract-audit.json",
            {
                **passed,
                "auditor_version": checkpoint.QUERYABLE_CONTRACT_AUDITOR_VERSION,
                "speakers": str(speakers.resolve()),
                "speakers_sha256": speakers_hash,
                "rows": publisher["published_rows"],
                "hours": publisher["published_hours"],
                "final_accepted_rows": final_rows,
                "final_accepted_hours": final_hours,
                "scorecard": {
                    metric: publisher[metric] for metric in checkpoint.DEPTH_METRICS
                },
            },
        )
        objects = self.write(
            root,
            "object-audit.json",
            {
                **passed,
                "auditor_version": checkpoint.QUERYABLE_OBJECT_AUDITOR_VERSION,
                "final_rows": final_rows,
                "unique_ledger_objects": final_rows,
                "content_hash_verification_requested": True,
                "content_hash_verified_objects": final_rows,
                "content_hash_verified_bytes": final_rows,
                "object_ledger": str(object_ledger.resolve()),
                "object_ledger_sha256": checkpoint.sha256_file(object_ledger),
            },
        )
        listening = self.write(
            root,
            "listening-audit.json",
            {
                **passed,
                "auditor_version": checkpoint.QUERYABLE_LISTENING_AUDITOR_VERSION,
                "segment_rows": publisher["published_rows"],
                "final_rows": final_rows,
                "final_rows_with_required_passes": final_rows,
                "review_rows": final_rows,
                "full_playback_confirmed_rows": final_rows,
                "minimum_passes": 1,
                "review_ledger": str(review_ledger.resolve()),
                "review_ledger_sha256": checkpoint.sha256_file(review_ledger),
                "review_protocols": [
                    {
                        "path": str(review_protocol.resolve()),
                        "sha256": checkpoint.sha256_file(review_protocol),
                        "version": "test-review-v1",
                    }
                ],
            },
        )

        def evidence(path: Path) -> dict[str, str]:
            return {"path": str(path.resolve()), "sha256": checkpoint.sha256_file(path)}

        source_dir = SCRIPT.parent
        source_paths = {
            "publisher": source_dir / "publish_queryable_corpus.py",
            "contract_auditor": source_dir / "audit_queryable_corpus_contract.py",
            "object_auditor": source_dir / "audit_queryable_audio_objects.py",
            "listening_auditor": source_dir / "audit_queryable_listening_reviews.py",
            "packaging_chain_auditor": source_dir
            / "audit_queryable_audio_packaging_chain.py",
            "receipt_auditor": source_dir / "audit_queryable_counting_receipt.py",
        }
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
        packaging = self.write(
            root,
            "packaging-chain-audit.json",
            {
                "status": "passed",
                "auditor_version": checkpoint.QUERYABLE_PACKAGING_CHAIN_AUDITOR_VERSION,
                "quality_policy_version": "tts_final_quality_v1",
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
                    "object_audit": evidence(objects),
                    "sources": {
                        "source_map_builder": evidence(
                            source_dir / "build_queryable_audio_source_map.py"
                        ),
                        "stager": evidence(
                            source_dir / "stage_queryable_audio_objects.py"
                        ),
                        "object_ledger_builder": evidence(
                            source_dir / "build_queryable_audio_object_ledger.py"
                        ),
                        "object_auditor": evidence(source_paths["object_auditor"]),
                        "packaging_auditor": evidence(
                            source_paths["packaging_chain_auditor"]
                        ),
                    },
                },
            },
        )
        receipt_path = self.write(
            root,
            "counting-receipt.json",
            {
                "status": "passed",
                "auditor_version": checkpoint.QUERYABLE_COUNTING_RECEIPT_VERSION,
                "publisher_version": checkpoint.QUERYABLE_PUBLISHER_VERSION,
                "final_quality_policy_version": "tts_final_quality_v1",
                "published_rows": publisher["published_rows"],
                "published_hours": publisher["published_hours"],
                "final_accepted_rows": final_rows,
                "final_accepted_hours": final_hours,
                "counted_hours": final_hours,
                "minimum_listening_passes": 1,
                "ready_for_counting": True,
                "evidence": {
                    "publisher_summary": evidence(publisher_path),
                    "contract_audit": evidence(contract),
                    "object_audit": evidence(objects),
                    "listening_audit": evidence(listening),
                    "packaging_chain_audit": evidence(packaging),
                    "segments": evidence(segments),
                    "speakers": evidence(speakers),
                    "object_ledger": evidence(object_ledger),
                    "review_ledger": evidence(review_ledger),
                    "review_protocols": [
                        {
                            **evidence(review_protocol),
                            "version": "test-review-v1",
                        }
                    ],
                    "sources": {
                        key: evidence(path) for key, path in source_paths.items()
                    },
                },
                **{metric: publisher[metric] for metric in checkpoint.DEPTH_METRICS},
            },
        )
        return receipt_path, {
            "contract": contract,
            "objects": objects,
            "listening": listening,
            "segments": segments,
            "speakers": speakers,
            "object_ledger": object_ledger,
            "review_ledger": review_ledger,
            "review_protocol": review_protocol,
            "packaging": packaging,
            "object_map": packaging_artifacts["object-map.jsonl"],
        }

    def test_optional_receipt_pin_requires_path_and_hash_together(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            receipt = Path(temp_dir) / "receipt.json"
            receipt.write_text("{}\n", encoding="utf-8")
            for path, digest in ((receipt, None), (None, "0" * 64)):
                with self.subTest(path=path, digest=digest):
                    with self.assertRaisesRegex(ValueError, "supplied together"):
                        checkpoint.validate_optional_receipt_pin(path, digest)

    def test_optional_receipt_pin_rejects_mismatch_and_accepts_exact_hash(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            receipt = Path(temp_dir) / "receipt.json"
            receipt.write_text("{}\n", encoding="utf-8")
            expected = checkpoint.sha256_file(receipt)

            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                checkpoint.validate_optional_receipt_pin(receipt, "0" * 64)
            self.assertEqual(
                checkpoint.validate_optional_receipt_pin(receipt, expected),
                expected,
            )

    def test_receipt_promotion_requires_exact_publisher_pin(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            publisher = root / "publisher.json"
            receipt = root / "receipt.json"
            publisher.write_text("{}\n", encoding="utf-8")
            receipt.write_text("{}\n", encoding="utf-8")
            receipt_hash = checkpoint.sha256_file(receipt)
            publisher_hash = checkpoint.sha256_file(publisher)

            with self.assertRaisesRegex(ValueError, "publisher summary SHA-256"):
                checkpoint.validate_promotion_pins(
                    publisher,
                    None,
                    receipt,
                    receipt_hash,
                )
            self.assertEqual(
                checkpoint.validate_promotion_pins(
                    publisher,
                    publisher_hash,
                    receipt,
                    receipt_hash,
                ),
                (publisher_hash, receipt_hash),
            )

    def test_atomic_checkpoint_write_replaces_file_and_rejects_symlink(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            output = root / "checkpoint.json"
            output.write_text('{"old": true}\n', encoding="utf-8")
            checkpoint.write_json_atomic(output, {"status": "complete"})

            self.assertEqual(
                json.loads(output.read_text(encoding="utf-8")),
                {"status": "complete"},
            )
            self.assertEqual(list(root.glob(".checkpoint.json.tmp-*")), [])
            target = root / "target.json"
            target.write_text("{}\n", encoding="utf-8")
            symlink = root / "symlink.json"
            symlink.symlink_to(target)
            with self.assertRaisesRegex(ValueError, "must not be a symlink"):
                checkpoint.write_json_atomic(symlink, {"status": "complete"})

    def test_refresh_requires_receipt_path_and_hash_together(self):
        cases = (
            ({"QUERYABLE_COUNTING_RECEIPT": "/tmp/receipt.json"}, "SHA256"),
            ({"QUERYABLE_COUNTING_RECEIPT_SHA256": "0" * 64}, "RECEIPT is required"),
            (
                {
                    "QUERYABLE_COUNTING_RECEIPT": "/tmp/receipt.json",
                    "QUERYABLE_COUNTING_RECEIPT_SHA256": "0" * 64,
                },
                "PUBLISHER_SUMMARY_SHA256",
            ),
        )
        for additions, expected in cases:
            with self.subTest(additions=additions):
                environment = {
                    **os.environ,
                    "QUERYABLE_COUNTING_RECEIPT": "",
                    "QUERYABLE_COUNTING_RECEIPT_SHA256": "",
                    "PUBLISHER_SUMMARY_SHA256": "",
                    **additions,
                }
                completed = subprocess.run(
                    [str(REFRESH_SCRIPT)],
                    check=False,
                    capture_output=True,
                    text=True,
                    env=environment,
                )
                self.assertEqual(completed.returncode, 2)
                self.assertIn(expected, completed.stderr)

    def test_zero_hour_baseline_is_fail_closed_and_checkpointed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inputs = self.inputs(Path(temp_dir))
            result = checkpoint.build_checkpoint(*inputs[:-1], [inputs[-1]])
        self.assertEqual(result["status"], "in_progress")
        self.assertEqual(result["scorecard"]["speakers_ge_50h"]["current"], 0)
        self.assertEqual(result["remaining_final_accepted_hours"], 10.0)
        self.assertEqual(result["prior_youtube_video_ids"], 3)
        self.assertEqual(len(result["evidence"]), 6)
        self.assertIn("not verified complete", result["blockers"][-1])

    def test_nonzero_summary_must_report_every_depth_metric(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inputs = self.inputs(Path(temp_dir), final_hours=1.0)
            with self.assertRaisesRegex(ValueError, "speakers_ge_10h"):
                checkpoint.build_checkpoint(*inputs[:-1], [inputs[-1]])

    def test_nonzero_summary_requires_queryable_counting_receipt(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root, final_hours=1.0)
            publisher = json.loads(inputs[1].read_text(encoding="utf-8"))
            publisher.update({metric: 0 for metric in checkpoint.DEPTH_METRICS})
            inputs[1].write_text(json.dumps(publisher), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "require a passed queryable"):
                checkpoint.build_checkpoint(*inputs[:-1], [inputs[-1]])

    def test_nonzero_summary_uses_matching_queryable_counting_receipt(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root, final_hours=1.0)
            publisher = json.loads(inputs[1].read_text(encoding="utf-8"))
            publisher.update({metric: 0 for metric in checkpoint.DEPTH_METRICS})
            publisher["published_hours"] = 1.0
            inputs[1].write_text(json.dumps(publisher), encoding="utf-8")
            receipt_path, _ = self.write_counting_receipt(root, inputs[1])
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                queryable_counting_receipt_path=receipt_path,
            )

        self.assertEqual(result["scorecard"]["final_accepted_hours"]["current"], 1.0)
        self.assertTrue(result["queryable_counting_receipt"]["ready_for_counting"])
        self.assertEqual(result["queryable_counting_receipt"]["counted_hours"], 1.0)

    def test_counting_receipt_must_bind_current_publisher_hash(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            receipt_path, _ = self.write_counting_receipt(root, inputs[1], final_rows=0)
            publisher = json.loads(inputs[1].read_text(encoding="utf-8"))
            publisher["published_hours"] = 2.0
            inputs[1].write_text(json.dumps(publisher), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "publisher summary hash mismatch"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    queryable_counting_receipt_path=receipt_path,
                )

    def test_counting_receipt_rehashes_bound_contract_audit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            receipt_path, artifacts = self.write_counting_receipt(
                root, inputs[1], final_rows=0
            )
            artifacts["contract"].write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "contract audit hash mismatch"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    queryable_counting_receipt_path=receipt_path,
                )

    def test_counting_receipt_rehashes_bound_segments(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            receipt_path, artifacts = self.write_counting_receipt(
                root, inputs[1], final_rows=0
            )
            artifacts["segments"].write_bytes(b"changed-segments")
            with self.assertRaisesRegex(ValueError, "segments hash mismatch"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    queryable_counting_receipt_path=receipt_path,
                )

    def test_counting_receipt_requires_authoritative_receipt_auditor_source(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            receipt_path, _ = self.write_counting_receipt(root, inputs[1], final_rows=0)
            fake_source = root / "fake-receipt-auditor.py"
            fake_source.write_text("# fake\n", encoding="utf-8")
            value = json.loads(receipt_path.read_text(encoding="utf-8"))
            value["evidence"]["sources"]["receipt_auditor"] = {
                "path": str(fake_source.resolve()),
                "sha256": checkpoint.sha256_file(fake_source),
            }
            receipt_path.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(
                ValueError, "receipt_auditor source path mismatch"
            ):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    queryable_counting_receipt_path=receipt_path,
                )

    def test_counting_receipt_rehashes_bound_object_and_review_evidence(self):
        cases = (
            ("object_ledger", "object ledger hash mismatch"),
            ("review_ledger", "review ledger hash mismatch"),
            ("review_protocol", "review protocol 1 hash mismatch"),
        )
        for artifact_key, expected_error in cases:
            with self.subTest(artifact_key=artifact_key):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    inputs = self.inputs(root, final_hours=1.0)
                    receipt_path, artifacts = self.write_counting_receipt(
                        root, inputs[1]
                    )
                    artifacts[artifact_key].write_text("changed", encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, expected_error):
                        checkpoint.build_checkpoint(
                            *inputs[:-1],
                            [inputs[-1]],
                            queryable_counting_receipt_path=receipt_path,
                        )

    def test_counting_receipt_requires_complete_full_playback_confirmation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root, final_hours=1.0)
            receipt_path, artifacts = self.write_counting_receipt(root, inputs[1])
            listening = json.loads(artifacts["listening"].read_text())
            listening["full_playback_confirmed_rows"] = 0
            artifacts["listening"].write_text(json.dumps(listening), encoding="utf-8")
            receipt = json.loads(receipt_path.read_text())
            receipt["evidence"]["listening_audit"]["sha256"] = (
                checkpoint.sha256_file(artifacts["listening"])
            )
            receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
            with self.assertRaisesRegex(
                ValueError, "full-playback confirmation is incomplete"
            ):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    queryable_counting_receipt_path=receipt_path,
                )

    def test_counting_receipt_requires_current_packaging_chain_evidence(self):
        cases = (
            ("old_version", "receipt version mismatch"),
            ("changed_object_map", "packaging object_map hash mismatch"),
            ("substituted_source", "packaging stager source path mismatch"),
            ("boolean_count", "nonnegative JSON integer"),
        )
        for mutation, expected_error in cases:
            with self.subTest(mutation=mutation):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    inputs = self.inputs(root)
                    receipt_path, artifacts = self.write_counting_receipt(
                        root, inputs[1], final_rows=0
                    )
                    if mutation == "old_version":
                        value = json.loads(receipt_path.read_text(encoding="utf-8"))
                        value["auditor_version"] = (
                            "queryable_counting_receipt_auditor_v2"
                        )
                        receipt_path.write_text(json.dumps(value), encoding="utf-8")
                    elif mutation == "changed_object_map":
                        artifacts["object_map"].write_text(
                            "changed\n", encoding="utf-8"
                        )
                    else:
                        fake_source = root / "fake-stager.py"
                        packaging = json.loads(
                            artifacts["packaging"].read_text(encoding="utf-8")
                        )
                        if mutation == "substituted_source":
                            fake_source.write_text("# fake\n", encoding="utf-8")
                            packaging["evidence"]["sources"]["stager"] = {
                                "path": str(fake_source.resolve()),
                                "sha256": checkpoint.sha256_file(fake_source),
                            }
                        else:
                            packaging["final_rows"] = False
                        artifacts["packaging"].write_text(
                            json.dumps(packaging), encoding="utf-8"
                        )
                        value = json.loads(receipt_path.read_text(encoding="utf-8"))
                        value["evidence"]["packaging_chain_audit"]["sha256"] = (
                            checkpoint.sha256_file(artifacts["packaging"])
                        )
                        receipt_path.write_text(json.dumps(value), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, expected_error):
                        checkpoint.build_checkpoint(
                            *inputs[:-1],
                            [inputs[-1]],
                            queryable_counting_receipt_path=receipt_path,
                        )

    def test_transfer_requires_zero_difference_verification(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inputs = list(self.inputs(Path(temp_dir)))
            transfer = inputs[-1]
            transfer.write_text(
                json.dumps({"job_id": "copy", "status": "complete"}), encoding="utf-8"
            )
            result = checkpoint.build_checkpoint(*inputs[:-1], [transfer])
            self.assertIn("not verified complete", result["blockers"][-1])

            transfer.write_text(
                json.dumps(
                    {
                        "job_id": "copy",
                        "status": "complete",
                        "verification_differences": 0,
                    }
                ),
                encoding="utf-8",
            )
            result = checkpoint.build_checkpoint(*inputs[:-1], [transfer])
            self.assertFalse(any("Transfer job" in item for item in result["blockers"]))

    def test_optional_canonical_queue_and_evidence_are_checkpointed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            queue = self.write(
                root,
                "queue.json",
                {
                    "version": "queue_v1",
                    "counted_additive_hours": 0.0,
                    "sources": [
                        {
                            "source_id": "canonical",
                            "candidate_hours": 1.0,
                            "queue_status": "overlap_closed",
                            "prior_disjoint_additive_hours": 0.0,
                        }
                    ],
                },
            )
            extra = self.write(root, "extra.json", {"status": "complete"})
            result = checkpoint.build_checkpoint(
                *inputs[:-1], [inputs[-1]], queue, [extra]
            )

        self.assertEqual(
            result["canonical_source_queue"]["counted_additive_hours"], 0.0
        )
        self.assertEqual(
            result["canonical_source_queue"]["sources"][0]["source_id"], "canonical"
        )
        self.assertEqual(len(result["evidence"]), 8)
        self.assertIn("zero prior-disjoint additive hours", result["blockers"][-1])

    def test_typed_and_additional_evidence_paths_are_deduplicated(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inputs = self.inputs(Path(temp_dir))
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                additional_evidence_paths=[inputs[-1]],
            )

        evidence_paths = [row["path"] for row in result["evidence"]]
        self.assertEqual(len(evidence_paths), 6)
        self.assertEqual(len(evidence_paths), len(set(evidence_paths)))

    def remote_host_availability_input(self, root: Path) -> Path:
        return self.write(
            root,
            "remote-host-availability.json",
            {
                "audit_version": "remote_host_availability_audit_v2",
                "status": "blocked_recent_system_sleep_observed",
                "captured_at": "2026-07-16T17:19:15+00:00",
                "host": "omacs-test.local",
                "evidence_sha256": "a" * 64,
                "lookback_hours": 4.0,
                "ac_system_sleep_minutes": 1,
                "prevent_system_sleep_assertion": False,
                "prevent_user_idle_system_sleep_assertion": True,
                "availability_basis": "unverified",
                "guard_evidence": None,
                "guard_evidence_sha256": None,
                "guard_captured_at": None,
                "guard_pid": None,
                "guard_controller_id": None,
                "guard_controller_pid": None,
                "guard_command": None,
                "guard_binding_verified": False,
                "guard_observation_duration_sec": None,
                "guard_spans_lookback": False,
                "recent_ac_sleep_event_count": 40,
                "recent_ac_sleep_duration_sec": 3661,
                "sleep_log_lookback_coverage_verified": True,
                "earliest_sleep_event_started_at": "2026-07-16T12:15:00+00:00",
                "week_scale_job_ready": False,
                "blocker": "Recent AC-powered system sleep was observed.",
                "operator_intervention_required_now": True,
                "safe_next_action": (
                    "obtain_authorized_power_availability_remediation_or_migrate_worker"
                ),
                "remote_state_changed_by_audit": False,
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            },
        )

    def test_remote_host_availability_is_a_typed_checkpoint_blocker(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            availability = self.remote_host_availability_input(root)
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                remote_host_availability_audit_path=availability,
            )

        summary = result["remote_host_availability"]
        self.assertEqual(summary["status"], "blocked_recent_system_sleep_observed")
        self.assertFalse(summary["week_scale_job_ready"])
        self.assertTrue(summary["operator_intervention_required_now"])
        self.assertEqual(summary["final_accepted_hours"], 0.0)
        self.assertIn("week-scale work", result["blockers"][-1])
        self.assertEqual(len(result["evidence"]), 7)

    def test_remote_host_availability_internal_inconsistency_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            availability = self.remote_host_availability_input(root)
            value = json.loads(availability.read_text(encoding="utf-8"))
            value["operator_intervention_required_now"] = False
            availability.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "internally inconsistent"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    remote_host_availability_audit_path=availability,
                )

    def test_pending_guarded_availability_requires_observation_not_intervention(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            availability = self.remote_host_availability_input(root)
            value = json.loads(availability.read_text(encoding="utf-8"))
            value.update(
                status="guard_active_sleep_free_observation_pending",
                blocker="System-sleep prevention is active; observation is pending.",
                prevent_system_sleep_assertion=True,
                availability_basis="bounded_controller_guard",
                guard_evidence="/guard.txt",
                guard_evidence_sha256="b" * 64,
                guard_captured_at="2026-07-16T17:15:00+00:00",
                guard_pid=900,
                guard_controller_id="k2_to_omac_controller_20260715",
                guard_controller_pid=800,
                guard_command="/usr/bin/caffeinate -s -w 800",
                guard_binding_verified=True,
                guard_observation_duration_sec=255.0,
                guard_spans_lookback=False,
                operator_intervention_required_now=False,
                safe_next_action=(
                    "observe_guarded_host_until_lookback_window_is_sleep_free"
                ),
            )
            availability.write_text(json.dumps(value), encoding="utf-8")
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                remote_host_availability_audit_path=availability,
            )

        self.assertFalse(
            result["remote_host_availability"]["operator_intervention_required_now"]
        )
        self.assertIn("pending guarded observation", result["blockers"][-1])

    def test_verified_guarded_availability_is_queryable_without_a_blocker(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            availability = self.remote_host_availability_input(root)
            value = json.loads(availability.read_text(encoding="utf-8"))
            value.update(
                status="verified_long_running_host_availability",
                blocker=None,
                prevent_system_sleep_assertion=True,
                availability_basis="bounded_controller_guard",
                guard_evidence="/guard.txt",
                guard_evidence_sha256="b" * 64,
                guard_captured_at="2026-07-16T13:19:15+00:00",
                guard_pid=900,
                guard_controller_id="k2_to_omac_controller_20260715",
                guard_controller_pid=800,
                guard_command="/usr/bin/caffeinate -s -w 800",
                guard_binding_verified=True,
                guard_observation_duration_sec=14400.0,
                guard_spans_lookback=True,
                recent_ac_sleep_event_count=0,
                recent_ac_sleep_duration_sec=0,
                week_scale_job_ready=True,
                operator_intervention_required_now=False,
                safe_next_action="continue_existing_jobs_without_power_changes",
            )
            availability.write_text(json.dumps(value), encoding="utf-8")
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                remote_host_availability_audit_path=availability,
            )

        summary = result["remote_host_availability"]
        self.assertEqual(summary["status"], "verified_long_running_host_availability")
        self.assertTrue(summary["week_scale_job_ready"])
        self.assertFalse(
            any("Remote host availability" in blocker for blocker in result["blockers"])
        )

    def remote_access_visibility_input(self, root: Path) -> Path:
        return self.write(
            root,
            "remote-access-visibility.json",
            {
                "audit_scope": "client_side_ssh_reachability_only",
                "audit_version": "omac_ssh_reachability_observation_v1",
                "candidate_audio_hours": 0.0,
                "captured_at": "2026-07-19T22:34:47Z",
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
                "jump_authentication_observed": True,
                "jump_host_alias": "k2",
                "omac_remote_command_executed": False,
                "omac_ssh_banner_observed": False,
                "operator_intervention_required_now": False,
                "probe_connect_timeout_sec": 12,
                "probe_count": 4,
                "remote_runtime_state_observed": False,
                "remote_state_changed_by_observation": False,
                "safe_next_action": (
                    "retry_read_only_observation_without_restart_or_parallel_launch"
                ),
                "status": "jump_reachable_omac_ssh_banner_timeout",
                "target_alias": "omac",
                "terminal_error": "Connection timed out during banner exchange",
            },
        )

    def test_remote_access_visibility_is_typed_without_changing_runtime_state(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            visibility = self.remote_access_visibility_input(root)
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                remote_access_visibility_observation_path=visibility,
            )

        summary = result["remote_access_visibility"]
        self.assertEqual(summary["status"], "jump_reachable_omac_ssh_banner_timeout")
        self.assertTrue(summary["jump_authentication_observed"])
        self.assertFalse(summary["omac_remote_command_executed"])
        self.assertFalse(summary["remote_runtime_state_observed"])
        self.assertEqual(summary["final_accepted_hours"], 0.0)
        self.assertIn("currently unobservable", result["blockers"][-1])
        self.assertEqual(len(result["evidence"]), 7)

    def test_remote_access_visibility_rejects_claimed_omac_banner(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            visibility = self.remote_access_visibility_input(root)
            value = json.loads(visibility.read_text(encoding="utf-8"))
            value["omac_ssh_banner_observed"] = True
            visibility.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "observation is inconsistent"):
                checkpoint.build_remote_access_visibility_summary(value)

    def test_remote_access_visibility_rejects_nonzero_hours(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            visibility = self.remote_access_visibility_input(root)
            value = json.loads(visibility.read_text(encoding="utf-8"))
            value["counted_hours"] = 1.0
            with self.assertRaisesRegex(ValueError, "must remain zero-hour"):
                checkpoint.build_remote_access_visibility_summary(value)

    def downstream_sleep_guard_readiness_input(self, root: Path) -> Path:
        scripts = root / "scripts"
        scripts.mkdir()
        names = sorted(checkpoint.EXPECTED_OMAC_DOWNSTREAM_RUNNERS)
        records = []
        for name in names:
            script = scripts / name
            script.write_text(f"#!/bin/sh\n# {name}\n", encoding="utf-8")
            records.append(
                {
                    "path": str(script.resolve()),
                    "sha256": checkpoint.sha256_file(script),
                }
            )
        return self.write(
            root,
            "downstream-sleep-guard-readiness.json",
            {
                "active_remote_chain_modified": False,
                "audit_version": "omac_downstream_sleep_guard_readiness_v1",
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "current_remote_chain_guard_coverage_verified": False,
                "deployed_to_omac": False,
                "final_accepted_hours": 0.0,
                "generated_at": "2026-07-22T00:45:20Z",
                "local_source_records": records,
                "local_source_status": ("verified_process_bound_sleep_guards_prepared"),
                "remote_observation": {
                    "cdjk_relay_result": "omac_target_name_not_resolvable",
                    "configured_proxyjump_result": "ssh_banner_exchange_timeout",
                    "direct_private_endpoint_result": "tcp_connect_timeout",
                    "omac_remote_command_executed": False,
                    "remote_runtime_state_observed": False,
                    "remote_state_changed_by_observation": False,
                    "target_alias": "omac",
                },
                "safe_next_action": (
                    "capture_read_only_omac_state_then_deploy_only_at_a_verified_"
                    "terminal_chain_boundary_before_any_relaunch"
                ),
                "status": (
                    "verified_local_sources_not_deployed_remote_state_unobservable"
                ),
                "validation": {
                    "focused_runner_tests": 31,
                    "full_repository_tests": 653,
                    "shell_syntax_checked_scripts": 5,
                    "test_result": "pass",
                },
            },
        )

    def test_downstream_sleep_guard_readiness_is_typed_and_blocking(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            readiness = self.downstream_sleep_guard_readiness_input(root)
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                downstream_sleep_guard_readiness_path=readiness,
            )

        summary = result["downstream_sleep_guard_readiness"]
        self.assertEqual(summary["runner_count"], 5)
        self.assertFalse(summary["deployed_to_omac"])
        self.assertFalse(summary["current_remote_chain_guard_coverage_verified"])
        self.assertEqual(summary["final_accepted_hours"], 0.0)
        self.assertIn("not deployed", result["blockers"][-1])
        self.assertEqual(len(result["evidence"]), 7)

    def test_downstream_sleep_guard_rejects_false_deployment_claim(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            readiness = self.downstream_sleep_guard_readiness_input(root)
            value = json.loads(readiness.read_text(encoding="utf-8"))
            value["deployed_to_omac"] = True
            with self.assertRaisesRegex(ValueError, "internally inconsistent"):
                checkpoint.build_downstream_sleep_guard_readiness_summary(value)

    def test_downstream_sleep_guard_rejects_source_drift(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            readiness = self.downstream_sleep_guard_readiness_input(root)
            value = json.loads(readiness.read_text(encoding="utf-8"))
            script = Path(value["local_source_records"][0]["path"])
            script.write_text("changed\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "runner hash mismatch"):
                checkpoint.build_downstream_sleep_guard_readiness_summary(value)

    def test_downstream_sleep_guard_rejects_nonzero_hours(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            readiness = self.downstream_sleep_guard_readiness_input(root)
            value = json.loads(readiness.read_text(encoding="utf-8"))
            value["counted_hours"] = 1.0
            with self.assertRaisesRegex(ValueError, "must remain zero-hour"):
                checkpoint.build_downstream_sleep_guard_readiness_summary(value)

    def hf_expanded_coverage_input(self, root: Path) -> Path:
        states = (
            "authoritative_registry",
            "policy_governed_not_registry",
            "triage_decision_not_registry",
            "unclassified_not_registry",
        )
        rows = []
        for index, state in enumerate(states, 1):
            rows.append(
                {
                    "repo_id": f"owner/repo-{index}",
                    "revision": str(index) * 40,
                    "repository_bytes": index * 10,
                    "coverage_state": state,
                    "declared_license": "cc-by-4.0" if index == 4 else None,
                    "rights_status": "license_declared_policy_review",
                    "audit_priority_tier": 1 if index == 4 else None,
                    "audit_priority_reason": (
                        "public_with_declared_license_requires_provenance_audit"
                        if index == 4
                        else None
                    ),
                    "candidate_audio_hours": 0.0,
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                }
            )
        input_path = self.write(root, "input.json", {"status": "pinned"})
        record = {
            "path": str(input_path),
            "sha256": checkpoint.sha256_file(input_path),
        }
        return self.write(
            root,
            "hf-expanded-coverage.json",
            {
                "report_version": "hf_audit_coverage_gap_v1",
                "status": "verified_revision_bound_coverage_gap",
                "generated_at": "2026-07-20T00:21:42+00:00",
                "inputs": {
                    "discovery": [record],
                    "registry": record,
                    "triage": record,
                    "policy": record,
                },
                "discovered_source_count": 4,
                "discovered_repository_bytes": 100,
                "coverage_counts": {state: 1 for state in states},
                "registry_coverage_bytes": 10,
                "unclassified_source_count": 1,
                "unclassified_repository_bytes": 40,
                "unclassified_queue": [rows[-1]],
                "sources": rows,
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            },
        )

    def test_hf_expanded_coverage_is_typed_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            coverage = self.hf_expanded_coverage_input(root)
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                hf_expanded_coverage_gap_path=coverage,
            )

        summary = result["hf_expanded_discovery_coverage"]
        self.assertEqual(summary["discovered_source_count"], 4)
        self.assertEqual(summary["unclassified_source_count"], 1)
        self.assertEqual(summary["unclassified_queue"][0]["repo_id"], "owner/repo-4")
        self.assertEqual(summary["final_accepted_hours"], 0.0)
        self.assertIn("1 revision-pinned repositories", result["blockers"][-1])
        self.assertEqual(len(result["evidence"]), 7)

    def test_hf_expanded_coverage_rejects_nonzero_hours(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            coverage = self.hf_expanded_coverage_input(Path(temp_dir))
            value = json.loads(coverage.read_text(encoding="utf-8"))
            value["final_accepted_hours"] = 1.0
            with self.assertRaisesRegex(ValueError, "must remain zero-hour"):
                checkpoint.build_hf_expanded_coverage_summary(value)

    def test_hf_expanded_coverage_accepts_typed_zero_unclassified_queue(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            coverage = self.hf_expanded_coverage_input(Path(temp_dir))
            value = json.loads(coverage.read_text(encoding="utf-8"))
            value["sources"][-1]["coverage_state"] = "triage_decision_not_registry"
            value["sources"][-1]["audit_priority_tier"] = None
            value["sources"][-1]["audit_priority_reason"] = None
            value["coverage_counts"]["triage_decision_not_registry"] = 2
            value["coverage_counts"]["unclassified_not_registry"] = 0
            value["unclassified_source_count"] = 0
            value["unclassified_repository_bytes"] = 0
            value["unclassified_queue"] = []
            summary = checkpoint.build_hf_expanded_coverage_summary(value)
        self.assertEqual(summary["unclassified_source_count"], 0)
        self.assertEqual(summary["unclassified_repository_bytes"], 0)
        self.assertEqual(summary["unclassified_queue"], [])

    def test_hf_expanded_coverage_rejects_unreconciled_queue(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            coverage = self.hf_expanded_coverage_input(Path(temp_dir))
            value = json.loads(coverage.read_text(encoding="utf-8"))
            value["unclassified_repository_bytes"] = 39
            with self.assertRaisesRegex(ValueError, "unclassified bytes"):
                checkpoint.build_hf_expanded_coverage_summary(value)

    def test_acquisition_and_commissioned_routes_are_planning_only(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            acquisition = self.write(
                root,
                "acquisition.json",
                {
                    "version": "acquisition_v1",
                    "counted_hours": 0.0,
                    "leads": [
                        {
                            "lead_id": "vendor",
                            "acquisition_status": "license_required",
                            "candidate_hours": 0.0,
                            "claimed_nepali_hours_per_listing": 10000.0,
                            "combined_unique_claimed_hours": None,
                            "full_dataset_rights_status": "permission_required",
                        }
                    ],
                },
            )
            collection = self.write(
                root,
                "collection.json",
                {
                    "version": "collection_v1",
                    "collection_status": "planning_only_not_contracted",
                    "speaker_target": 385,
                    "gross_recording_target_hours": 12500.0,
                    "acceptance_target_hours": 10000.0,
                    "planning_assumptions": {"yield": 0.8},
                    "scorecard_projection": {"speakers_ge_50h": 20},
                    "counted_hours": 0.0,
                },
            )
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                acquisition_queue_path=acquisition,
                commissioned_collection_path=collection,
            )

        self.assertEqual(result["acquisition_queue"]["counted_hours"], 0.0)
        self.assertIsNone(
            result["acquisition_queue"]["leads"][0]["combined_unique_claimed_hours"]
        )
        self.assertEqual(result["commissioned_collection"]["speaker_target"], 385)
        self.assertEqual(result["commissioned_collection"]["counted_hours"], 0.0)
        self.assertIn("not contracted", result["blockers"][-1])
        self.assertEqual(len(result["evidence"]), 8)

    def test_remote_jobs_are_preserved_and_hashed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            remote_job = self.write(
                root,
                "remote_job.json",
                {
                    "job_id": "remote-audit",
                    "kind": "contract_audit",
                    "status": "waiting",
                    "phase": "upstream",
                    "pid": 123,
                },
            )
            result = checkpoint.build_checkpoint(
                *inputs[:-1], [inputs[-1]], remote_job_paths=[remote_job]
            )

        self.assertEqual(result["remote_jobs"][0]["job_id"], "remote-audit")
        self.assertEqual(result["remote_jobs"][0]["status"], "waiting")
        self.assertEqual(len(result["evidence"]), 7)

    def test_transfer_controller_is_valid_remote_job(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            controller = self.write(
                root,
                "controller.json",
                {
                    "controller_id": "transfer-controller",
                    "kind": "sequential_transfer_controller",
                    "status": "launching",
                    "phase": "v1",
                    "pid": 456,
                },
            )
            result = checkpoint.build_checkpoint(
                *inputs[:-1], [inputs[-1]], remote_job_paths=[controller]
            )

        self.assertEqual(
            result["remote_jobs"][0]["controller_id"], "transfer-controller"
        )
        self.assertEqual(result["remote_jobs"][0]["status"], "launching")

    def remote_liveness_inputs(self, root: Path):
        snapshot_sha = "a" * 64
        stale = ["stale-a.json", "stale-b.json", "stale-c.json"]
        liveness = self.write(
            root,
            "liveness.json",
            {
                "audit_version": "remote_job_liveness_audit_v1",
                "status": "verified_live_transfer_with_stale_superseded_records",
                "snapshot_sha256": snapshot_sha,
                "snapshot_host": "omacs-MacBook-Pro.local",
                "controller_id": "controller",
                "controller_pid": 100,
                "current_transfer_job_id": "transfer",
                "current_transfer_pid": 101,
                "current_transfer_attempts_completed": 50,
                "current_transfer_max_attempts": 64,
                "current_transfer_attempts_remaining": 14,
                "stale_superseded_running_record_count": 3,
                "stale_superseded_running_records": stale,
                "dependent_job_count": 4,
                "operator_intervention_required_now": False,
                "safe_next_action": "continue_observation_without_parallel_launch",
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            },
        )
        progress = self.write(
            root,
            "progress.json",
            {
                "audit_version": "remote_job_liveness_progress_audit_v1",
                "status": "verified_retry_progress_with_active_rsync",
                "before_snapshot_sha256": "b" * 64,
                "after_snapshot_sha256": snapshot_sha,
                "before_captured_at": "2026-07-16T07:00:00+00:00",
                "after_captured_at": "2026-07-16T09:00:00+00:00",
                "observation_interval_sec": 7200.0,
                "controller_id": "controller",
                "controller_pid": 100,
                "current_transfer_job_id": "transfer",
                "current_transfer_pid": 101,
                "attempts_completed_before": 46,
                "attempts_completed_after": 50,
                "attempt_advance": 4,
                "max_attempts": 64,
                "attempts_remaining_after": 14,
                "after_transfer_activity_age_sec": 120.0,
                "active_direct_rsync_child_count": 1,
                "stale_superseded_running_record_count": 3,
                "stale_superseded_running_records": stale,
                "dependent_job_count": 4,
                "dependent_chain_status": "stable_live_waiting_with_recent_heartbeats",
                "transfer_completion_verified": False,
                "operator_intervention_required_now": False,
                "safe_next_action": "continue_observation_without_parallel_launch",
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            },
        )
        return liveness, progress

    def remote_continuity_input(self, root: Path):
        return self.write(
            root,
            "continuity.json",
            {
                "audit_version": "remote_job_liveness_continuity_audit_v1",
                "status": "verified_same_attempt_rsync_continuity",
                "before_snapshot_sha256": "a" * 64,
                "after_snapshot_sha256": "c" * 64,
                "before_captured_at": "2026-07-16T09:00:00+00:00",
                "after_captured_at": "2026-07-16T10:00:00+00:00",
                "observation_interval_sec": 3600.0,
                "controller_id": "controller",
                "controller_pid": 100,
                "current_transfer_job_id": "transfer",
                "current_transfer_pid": 101,
                "attempts_completed_before": 50,
                "attempts_completed_after": 50,
                "attempt_advance": 0,
                "max_attempts": 64,
                "attempts_remaining_after": 14,
                "direct_rsync_pid": 300,
                "direct_rsync_elapsed_advance_sec": 3600,
                "stale_superseded_running_record_count": 3,
                "stale_superseded_running_records": [
                    "stale-a.json",
                    "stale-b.json",
                    "stale-c.json",
                ],
                "dependent_job_count": 4,
                "transfer_completion_verified": False,
                "operator_intervention_required_now": False,
                "safe_next_action": "continue_observation_without_parallel_launch",
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            },
        )

    def remote_rollover_input(self, root: Path) -> Path:
        return self.write(
            root,
            "rollover.json",
            {
                "audit_version": "remote_job_liveness_rollover_audit_v1",
                "status": "verified_serialized_transfer_rollover",
                "before_snapshot_sha256": "a" * 64,
                "after_snapshot_sha256": "b" * 64,
                "before_captured_at": "2026-07-16T21:00:00+00:00",
                "after_captured_at": "2026-07-16T21:20:00+00:00",
                "observation_interval_sec": 1200.0,
                "snapshot_host": "omacs-MacBook-Pro.local",
                "controller_id": "controller",
                "controller_pid": 100,
                "controller_phase": "v1",
                "previous_transfer_job_id": "transfer-round-1",
                "previous_transfer_pid": 101,
                "previous_transfer_status": "failed",
                "previous_transfer_attempts_completed": 64,
                "previous_transfer_max_attempts": 64,
                "previous_transfer_exit_code": 12,
                "replacement_transfer_job_id": "transfer-round-2",
                "replacement_transfer_pid": 102,
                "replacement_transfer_status": "running",
                "replacement_transfer_attempts_completed": 0,
                "replacement_transfer_max_attempts": 64,
                "replacement_transfer_attempts_remaining": 64,
                "transfer_manifest_sha256": "c" * 64,
                "active_direct_rsync_child_count": 1,
                "active_direct_rsync_child_pids": [103],
                "stale_superseded_running_record_count": 3,
                "stale_superseded_running_records": [
                    "stale-a.json",
                    "stale-b.json",
                    "stale-c.json",
                ],
                "dependent_job_count": 4,
                "dependent_chain_status": (
                    "stable_live_waiting_with_recent_heartbeats"
                ),
                "rollover_serialization_status": (
                    "one_terminal_predecessor_one_live_replacement"
                ),
                "transfer_completion_verified": False,
                "operator_intervention_required_now": False,
                "safe_next_action": "continue_observation_without_parallel_launch",
                "candidate_audio_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
            },
        )

    def test_remote_rollover_is_validated_and_queryable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            rollover = self.remote_rollover_input(root)
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                remote_rollover_audit_path=rollover,
            )

        remote = result["remote_job_liveness"]
        self.assertEqual(
            remote["status"], "verified_serialized_transfer_rollover_not_complete"
        )
        self.assertEqual(remote["previous_transfer_attempts_completed"], 64)
        self.assertEqual(remote["current_transfer_job_id"], "transfer-round-2")
        self.assertEqual(remote["attempts_remaining_after"], 64)
        self.assertFalse(remote["transfer_completion_verified"])
        self.assertEqual(remote["counted_hours"], 0.0)
        self.assertIn("verified serialized retry rollover", result["blockers"][-1])
        self.assertEqual(len(result["evidence"]), 7)

    def test_remote_rollover_rejects_invalid_replacement_retry_budget(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            rollover = self.remote_rollover_input(root)
            value = json.loads(rollover.read_text(encoding="utf-8"))
            value["replacement_transfer_attempts_remaining"] = 63
            rollover.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "replacement retry budget"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    remote_rollover_audit_path=rollover,
                )

    def test_remote_rollover_rejects_retry_progress_inputs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            rollover = self.remote_rollover_input(root)
            liveness, progress = self.remote_liveness_inputs(root)
            with self.assertRaisesRegex(ValueError, "mutually exclusive"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    remote_liveness_audit_path=liveness,
                    remote_progress_audit_path=progress,
                    remote_rollover_audit_path=rollover,
                )

    def test_remote_rollover_rejects_nonzero_hours(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            rollover = self.remote_rollover_input(root)
            value = json.loads(rollover.read_text(encoding="utf-8"))
            value["counted_hours"] = 1.0
            rollover.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must remain zero-hour"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    remote_rollover_audit_path=rollover,
                )

    def test_remote_liveness_pair_is_validated_and_queryable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                remote_liveness_audit_path=liveness,
                remote_progress_audit_path=progress,
            )

        remote = result["remote_job_liveness"]
        self.assertEqual(remote["status"], "verified_retry_progress_not_complete")
        self.assertEqual(remote["attempt_advance"], 4)
        self.assertEqual(remote["attempts_remaining_after"], 14)
        self.assertFalse(remote["transfer_completion_verified"])
        self.assertEqual(remote["counted_hours"], 0.0)
        self.assertIn("verified forward retry progress", result["blockers"][-1])
        self.assertEqual(len(result["evidence"]), 8)

    def test_hf_discovery_drift_audit_is_validated_and_queryable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            drift = self.write(
                root,
                "hf-drift.json",
                {
                    "audit_version": "hf_discovery_revision_drift_audit_v1",
                    "status": (
                        "verified_no_repository_revision_inventory_or_rights_drift"
                    ),
                    "generated_at": "2026-07-16T18:00:00+00:00",
                    "baseline_source_count": 2,
                    "current_source_count": 2,
                    "current_repository_ids": ["owner/one", "owner/two"],
                    "authoritative_coverage_source_count": 3,
                    "authoritative_coverage_complete": False,
                    "baseline_coverage_counts": {
                        "authoritative_registry": 2,
                    },
                    "repository_set_unchanged": True,
                    "new_repository_count": 0,
                    "new_repositories": [],
                    "missing_repository_count": 0,
                    "missing_repositories": [],
                    "changed_repository_count": 0,
                    "changed_repositories": [],
                    "revision_drift_count": 0,
                    "inventory_drift_count": 0,
                    "rights_or_access_drift_count": 0,
                    "payload_retrieval_status": "not_retrieved_metadata_only",
                    "remote_state_changed_by_audit": False,
                    "safe_next_action": (
                        "continue_using_authoritative_revision_bound_registry"
                    ),
                    "inputs": {
                        "baseline_discovery": {"path": "/a", "sha256": "a" * 64},
                        "current_discovery": {"path": "/b", "sha256": "b" * 64},
                        "current_summary": {"path": "/c", "sha256": "c" * 64},
                        "authoritative_coverage": {
                            "path": "/d",
                            "sha256": "d" * 64,
                        },
                    },
                    "candidate_audio_hours": 0.0,
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                },
            )
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                hf_discovery_drift_audit_path=drift,
            )

        freshness = result["hf_discovery_revision_freshness"]
        self.assertEqual(freshness["current_source_count"], 2)
        self.assertFalse(freshness["authoritative_coverage_complete"])
        self.assertEqual(freshness["changed_repository_count"], 0)
        self.assertEqual(freshness["counted_hours"], 0.0)
        self.assertEqual(len(result["evidence"]), 7)

    def test_hf_discovery_drift_audits_reconcile_authoritative_union(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            first = self.write(
                root,
                "hf-drift-1.json",
                {
                    "audit_version": "hf_discovery_revision_drift_audit_v1",
                    "status": (
                        "verified_no_repository_revision_inventory_or_rights_drift"
                    ),
                    "generated_at": "2026-07-16T18:00:00+00:00",
                    "baseline_source_count": 2,
                    "current_source_count": 2,
                    "current_repository_ids": ["owner/one", "owner/two"],
                    "authoritative_coverage_source_count": 3,
                    "authoritative_coverage_complete": False,
                    "baseline_coverage_counts": {"authoritative_registry": 2},
                    "repository_set_unchanged": True,
                    "new_repository_count": 0,
                    "new_repositories": [],
                    "missing_repository_count": 0,
                    "missing_repositories": [],
                    "changed_repository_count": 0,
                    "changed_repositories": [],
                    "revision_drift_count": 0,
                    "inventory_drift_count": 0,
                    "rights_or_access_drift_count": 0,
                    "payload_retrieval_status": "not_retrieved_metadata_only",
                    "remote_state_changed_by_audit": False,
                    "safe_next_action": (
                        "continue_using_authoritative_revision_bound_registry"
                    ),
                    "inputs": {
                        "baseline_discovery": {"path": "/a", "sha256": "a" * 64},
                        "current_discovery": {"path": "/b", "sha256": "b" * 64},
                        "current_summary": {"path": "/c", "sha256": "c" * 64},
                        "authoritative_coverage": {
                            "path": "/d",
                            "sha256": "d" * 64,
                        },
                    },
                    "candidate_audio_hours": 0.0,
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                },
            )
            second_value = json.loads(first.read_text(encoding="utf-8"))
            second_value["current_repository_ids"] = ["owner/two", "owner/three"]
            second_value["inputs"]["baseline_discovery"] = {
                "path": "/e",
                "sha256": "e" * 64,
            }
            second_value["inputs"]["current_discovery"] = {
                "path": "/f",
                "sha256": "f" * 64,
            }
            second = self.write(root, "hf-drift-2.json", second_value)
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                hf_discovery_drift_audit_path=[first, second],
            )

        freshness = result["hf_discovery_revision_freshness"]
        self.assertEqual(
            freshness["status"], "verified_full_authoritative_repository_freshness"
        )
        self.assertEqual(freshness["audit_count"], 2)
        self.assertEqual(freshness["current_source_observation_count"], 4)
        self.assertEqual(freshness["overlap_repository_count"], 1)
        self.assertEqual(freshness["current_source_count"], 3)
        self.assertTrue(freshness["authoritative_coverage_complete"])
        self.assertEqual(len(result["evidence"]), 8)

    def test_hf_discovery_drift_audit_rejects_changed_revision(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            drift = self.write(
                root,
                "hf-drift.json",
                {
                    "audit_version": "hf_discovery_revision_drift_audit_v1",
                    "status": "drift_detected_requires_authoritative_reaudit",
                    "candidate_audio_hours": 0.0,
                    "counted_hours": 0.0,
                    "final_accepted_hours": 0.0,
                },
            )
            with self.assertRaisesRegex(ValueError, "is not verified"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    hf_discovery_drift_audit_path=drift,
                )

    def test_remote_liveness_pair_rejects_snapshot_chain_mismatch(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)
            value = json.loads(progress.read_text(encoding="utf-8"))
            value["after_snapshot_sha256"] = "c" * 64
            progress.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "after-snapshot"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    remote_liveness_audit_path=liveness,
                    remote_progress_audit_path=progress,
                )

    def test_remote_liveness_pair_rejects_attempt_mismatch(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)
            value = json.loads(liveness.read_text(encoding="utf-8"))
            value["current_transfer_attempts_completed"] = 49
            liveness.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "attempt counts differ"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    remote_liveness_audit_path=liveness,
                    remote_progress_audit_path=progress,
                )

    def test_remote_liveness_pair_rejects_nonzero_hours(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)
            value = json.loads(progress.read_text(encoding="utf-8"))
            value["counted_hours"] = 1.0
            progress.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must remain zero-hour"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    remote_liveness_audit_path=liveness,
                    remote_progress_audit_path=progress,
                )

    def test_remote_continuity_is_validated_and_queryable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)
            continuity = self.remote_continuity_input(root)
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                remote_liveness_audit_path=liveness,
                remote_progress_audit_path=progress,
                remote_continuity_audit_path=continuity,
            )

        latest = result["remote_job_liveness"]["latest_same_attempt_continuity"]
        self.assertEqual(latest["status"], "verified_same_attempt_rsync_continuity")
        self.assertEqual(latest["attempt_advance"], 0)
        self.assertEqual(latest["direct_rsync_pid"], 300)
        self.assertFalse(latest["transfer_completion_verified"])
        self.assertEqual(len(result["evidence"]), 9)

    def test_remote_continuity_rejects_snapshot_chain_mismatch(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)
            continuity = self.remote_continuity_input(root)
            value = json.loads(continuity.read_text(encoding="utf-8"))
            value["before_snapshot_sha256"] = "d" * 64
            continuity.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "do not adjoin"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    remote_liveness_audit_path=liveness,
                    remote_progress_audit_path=progress,
                    remote_continuity_audit_path=continuity,
                )

    def test_remote_continuity_chain_is_validated_and_latest_is_queryable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)
            first = self.remote_continuity_input(root)
            second_value = json.loads(first.read_text(encoding="utf-8"))
            second_value.update(
                before_snapshot_sha256="c" * 64,
                after_snapshot_sha256="d" * 64,
                before_captured_at="2026-07-16T10:00:00+00:00",
                after_captured_at="2026-07-16T10:30:00+00:00",
                observation_interval_sec=1800.0,
                direct_rsync_elapsed_advance_sec=1800,
            )
            second = self.write(root, "continuity-2.json", second_value)
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                remote_liveness_audit_path=liveness,
                remote_progress_audit_path=progress,
                remote_continuity_audit_path=[first, second],
            )

        latest = result["remote_job_liveness"]["latest_same_attempt_continuity"]
        self.assertEqual(latest["before_snapshot_sha256"], "c" * 64)
        self.assertEqual(latest["after_snapshot_sha256"], "d" * 64)
        self.assertEqual(latest["chain_length"], 2)
        self.assertEqual(latest["chain_observation_interval_sec"], 5400.0)
        self.assertEqual(len(result["evidence"]), 10)

    def omac_transfer_resume_fixture(self):
        transfer = {
            "job_id": "k2_to_omac_v2_resume_r1",
            "status": "running",
            "pid": 101,
            "active_rsync_pid": 102,
            "bandwidth_limit_kib": 5000,
            "transfer_manifest_sha256": "2" * 64,
            "attempts_completed": 0,
            "max_attempts": 64,
        }
        controller = {
            "controller_id": "controller-resume",
            "kind": "sequential_transfer_controller",
            "status": "waiting",
            "phase": "v2",
            "pid": 100,
            "active_transfer_pid": 101,
            "current_job": "/jobs/k2_to_omac_v2_resume_r1.json",
        }
        audit = {
            "audit_version": checkpoint.OMAC_TRANSFER_RESUME_AUDIT_VERSION,
            "status": "verified_omac_v2_resume_live",
            "snapshot": "/catalog/snapshot.json",
            "snapshot_sha256": "3" * 64,
            "snapshot_captured_at": "2026-07-22T19:10:49+00:00",
            "snapshot_host": "omacs-MacBook-Pro.local",
            "controller_id": "controller-resume",
            "controller_pid": 100,
            "controller_updated_age_sec": 30.0,
            "current_transfer_job_id": "k2_to_omac_v2_resume_r1",
            "current_transfer_pid": 101,
            "current_transfer_activity_age_sec": 60.0,
            "current_transfer_record_activity_stale": False,
            "current_transfer_activity_evidence": (
                "recent_job_or_log_and_live_recorded_rsync_process"
            ),
            "current_transfer_attempts_completed": 0,
            "current_transfer_max_attempts": 64,
            "current_transfer_attempts_remaining": 64,
            "active_rsync_pid": 102,
            "active_rsync_state": "SN",
            "active_rsync_elapsed": "15:49",
            "bandwidth_limit_kib": 5000,
            "v2_manifest_sha256": "2" * 64,
            "reconciled_predecessor_job_id": "k2_to_omac_v2_resume_old",
            "verified_complete_v1_job_id": "k2_to_omac_v1_complete",
            "v1_manifest_sha256": "1" * 64,
            "live_transfer_worker_count": 1,
            "stale_running_transfer_record_count": 0,
            "transfer_completion_status": "in_progress_not_verified_complete",
            "operator_intervention_required_now": False,
            "safe_next_action": "continue_bounded_transfer_and_recapture_liveness",
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        return audit, transfer, controller

    def test_omac_transfer_resume_summary_is_current_and_zero_hour(self):
        audit, transfer, controller = self.omac_transfer_resume_fixture()
        summary = checkpoint.build_omac_transfer_resume_summary(
            audit, [transfer], [controller]
        )
        self.assertEqual(
            summary["status"], "verified_omac_v2_resume_live_not_complete"
        )
        self.assertEqual(summary["current_transfer_job_id"], transfer["job_id"])
        self.assertFalse(summary["full_transfer_completion_verified"])
        self.assertEqual(summary["final_accepted_hours"], 0.0)
        self.assertEqual(
            summary["current_transfer_activity_evidence"],
            "recent_job_or_log_and_live_recorded_rsync_process",
        )

    def test_omac_transfer_resume_rejects_inconsistent_activity_evidence(self):
        audit, transfer, controller = self.omac_transfer_resume_fixture()
        audit["current_transfer_record_activity_stale"] = True
        with self.assertRaisesRegex(ValueError, "activity evidence is inconsistent"):
            checkpoint.build_omac_transfer_resume_summary(
                audit, [transfer], [controller]
            )

    def test_omac_transfer_resume_rejects_transfer_identity_mismatch(self):
        audit, transfer, controller = self.omac_transfer_resume_fixture()
        transfer["active_rsync_pid"] = 999
        with self.assertRaisesRegex(ValueError, "active_rsync_pid"):
            checkpoint.build_omac_transfer_resume_summary(
                audit, [transfer], [controller]
            )

    def test_omac_transfer_resume_replaces_historical_current_state(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            audit, transfer_value, controller_value = (
                self.omac_transfer_resume_fixture()
            )
            transfer_path = inputs[-1]
            transfer_path.write_text(json.dumps(transfer_value), encoding="utf-8")
            controller_path = self.write(root, "controller.json", controller_value)
            audit_path = self.write(root, "resume-audit.json", audit)
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [transfer_path],
                remote_job_paths=[controller_path],
                omac_transfer_resume_audit_path=audit_path,
            )

        remote = result["remote_job_liveness"]
        self.assertEqual(
            remote["status"], "verified_omac_v2_resume_live_not_complete"
        )
        self.assertEqual(remote["controller_id"], "controller-resume")
        self.assertIn("recovery is verified live", " ".join(result["blockers"]))
        self.assertEqual(remote["final_accepted_hours"], 0.0)

    def omac_downstream_relaunch_fixture(self, runner_sha256):
        definitions = (
            ("post", "post_transfer_audit", "transfer", None, 201, 301),
            (
                "query",
                "queryable_reproduction_audit",
                "upstream",
                "post",
                202,
                302,
            ),
            ("ast", "indicvoices_ast_pilot", "upstream", "query", 203, 303),
            (
                "fingerprint",
                "indicvoices_fingerprint_audit",
                "upstream",
                "ast",
                204,
                304,
            ),
            (
                "full",
                "indicvoices_ast_full_quality",
                "upstream",
                "fingerprint",
                205,
                305,
            ),
        )
        ids = {key: f"{key}-resume" for key, *_rest in definitions}
        dependent_jobs = []
        remote_jobs = [
            {
                "controller_id": "controller-resume",
                "status": "waiting",
                "phase": "v2",
                "pid": 100,
            }
        ]
        for key, role, phase, upstream_key, pid, guard_pid in definitions:
            dependent_jobs.append(
                {
                    "job_id": ids[key],
                    "status": "waiting",
                    "phase": phase,
                    "process_role": role,
                    "pid": pid,
                    "sleep_guard_pid": guard_pid,
                    "heartbeat_age_sec": 20.0,
                    "upstream_job_id": ids[upstream_key] if upstream_key else None,
                }
            )
            remote_jobs.append(
                {
                    "job_id": ids[key],
                    "status": "waiting",
                    "phase": phase,
                    "pid": pid,
                    "active_child_pid": None,
                    "sleep_guard": {
                        "pid": guard_pid,
                        "bound_pid": pid,
                        "binding": "process_bound_caffeinate",
                    },
                }
            )
        audit = {
            "audit_version": checkpoint.OMAC_DOWNSTREAM_RELAUNCH_AUDIT_VERSION,
            "status": "verified_omac_downstream_relaunch_waiting",
            "snapshot": "/catalog/snapshot.json",
            "snapshot_sha256": "a" * 64,
            "snapshot_captured_at": "2026-07-22T19:34:53+00:00",
            "snapshot_host": "omacs-MacBook-Pro.local",
            "controller_id": "controller-resume",
            "controller_pid": 100,
            "current_transfer_job_id": "transfer",
            "current_transfer_pid": 101,
            "active_rsync_pid": 102,
            "dependent_job_count": 5,
            "live_waiting_runner_count": 5,
            "live_process_bound_sleep_guard_count": 5,
            "dependent_jobs": dependent_jobs,
            "chain_status": "serialized_live_waiting_with_process_bound_sleep_guards",
            "downstream_compute_started": False,
            "transfer_completion_verified": False,
            "operator_intervention_required_now": False,
            "safe_next_action": "continue_serialized_waiting_chain_without_parallel_launch",
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        deployment = {
            "observation_version": checkpoint.OMAC_DOWNSTREAM_DEPLOYMENT_VERSION,
            "status": "captured_deployed_guarded_runner_hashes",
            "captured_at": "2026-07-22T19:38:00Z",
            "host": "omacs-MacBook-Pro.local",
            "deployed_to_omac": True,
            "active_remote_chain_modified": True,
            "terminal_old_chain_verified_before_relaunch": True,
            "runner_sha256": runner_sha256,
            "controller_id": "controller-resume",
            "dependent_job_ids": [row["job_id"] for row in dependent_jobs],
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        return audit, deployment, remote_jobs

    def test_omac_downstream_relaunch_summary_verifies_deployment(self):
        runner_hashes = {name: "a" * 64 for name in checkpoint.EXPECTED_OMAC_DOWNSTREAM_RUNNERS}
        audit, deployment, remote_jobs = self.omac_downstream_relaunch_fixture(
            runner_hashes
        )
        summary = checkpoint.build_omac_downstream_relaunch_summary(
            audit, deployment, {"runner_sha256": runner_hashes}, remote_jobs
        )
        self.assertEqual(
            summary["status"], "verified_deployed_live_guarded_downstream_chain"
        )
        self.assertTrue(summary["current_remote_chain_guard_coverage_verified"])
        self.assertEqual(summary["live_process_bound_sleep_guard_count"], 5)
        self.assertEqual(summary["final_accepted_hours"], 0.0)

    def test_omac_downstream_relaunch_rejects_remote_hash_drift(self):
        runner_hashes = {name: "a" * 64 for name in checkpoint.EXPECTED_OMAC_DOWNSTREAM_RUNNERS}
        audit, deployment, remote_jobs = self.omac_downstream_relaunch_fixture(
            runner_hashes
        )
        deployment["runner_sha256"] = {**runner_hashes, next(iter(runner_hashes)): "b" * 64}
        with self.assertRaisesRegex(ValueError, "hashes do not match"):
            checkpoint.build_omac_downstream_relaunch_summary(
                audit, deployment, {"runner_sha256": runner_hashes}, remote_jobs
            )

    def test_omac_downstream_relaunch_replaces_not_deployed_blocker(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            readiness_path = self.downstream_sleep_guard_readiness_input(root)
            readiness_value = json.loads(readiness_path.read_text(encoding="utf-8"))
            runner_hashes = {
                Path(record["path"]).name: record["sha256"]
                for record in readiness_value["local_source_records"]
            }
            audit, deployment, remote_values = self.omac_downstream_relaunch_fixture(
                runner_hashes
            )
            audit_path = self.write(root, "downstream-relaunch.json", audit)
            deployment_path = self.write(root, "downstream-deployment.json", deployment)
            remote_paths = [
                self.write(root, f"remote-{index}.json", value)
                for index, value in enumerate(remote_values)
            ]
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                remote_job_paths=remote_paths,
                downstream_sleep_guard_readiness_path=readiness_path,
                omac_downstream_relaunch_audit_path=audit_path,
                omac_downstream_deployment_observation_path=deployment_path,
            )

        summary = result["downstream_sleep_guard_readiness"]
        self.assertTrue(summary["deployed_to_omac"])
        self.assertTrue(summary["active_remote_chain_modified"])
        self.assertFalse(summary["downstream_compute_started"])
        self.assertNotIn("not deployed", " ".join(result["blockers"]))

    def test_remote_continuity_chain_rejects_gap(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)
            first = self.remote_continuity_input(root)
            second_value = json.loads(first.read_text(encoding="utf-8"))
            second_value.update(
                before_snapshot_sha256="e" * 64,
                after_snapshot_sha256="d" * 64,
            )
            second = self.write(root, "continuity-2.json", second_value)
            with self.assertRaisesRegex(ValueError, "not contiguous"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    remote_liveness_audit_path=liveness,
                    remote_progress_audit_path=progress,
                    remote_continuity_audit_path=[first, second],
                )

    def test_remote_continuity_chains_can_surround_current_progress(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)
            latest = self.remote_continuity_input(root)
            preceding_first_value = json.loads(latest.read_text(encoding="utf-8"))
            preceding_first_value.update(
                before_snapshot_sha256="d" * 64,
                after_snapshot_sha256="e" * 64,
                attempts_completed_before=46,
                attempts_completed_after=46,
                attempts_remaining_after=18,
                direct_rsync_pid=200,
            )
            preceding_first = self.write(
                root, "continuity-preceding-1.json", preceding_first_value
            )
            preceding_second_value = dict(preceding_first_value)
            preceding_second_value.update(
                before_snapshot_sha256="e" * 64,
                after_snapshot_sha256="b" * 64,
            )
            preceding_second = self.write(
                root, "continuity-preceding-2.json", preceding_second_value
            )
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                remote_liveness_audit_path=liveness,
                remote_progress_audit_path=progress,
                remote_continuity_audit_path=[
                    preceding_first,
                    preceding_second,
                    latest,
                ],
            )

        remote = result["remote_job_liveness"]
        preceding = remote["preceding_same_attempt_continuity"]
        self.assertEqual(preceding["chain_length"], 2)
        self.assertEqual(preceding["chain_before_snapshot_sha256"], "d" * 64)
        self.assertEqual(preceding["chain_after_snapshot_sha256"], "b" * 64)
        self.assertEqual(preceding["direct_rsync_pid"], 200)
        latest_summary = remote["latest_same_attempt_continuity"]
        self.assertEqual(latest_summary["chain_length"], 1)
        self.assertEqual(latest_summary["chain_before_snapshot_sha256"], "a" * 64)
        self.assertEqual(latest_summary["chain_after_snapshot_sha256"], "c" * 64)
        self.assertEqual(latest_summary["direct_rsync_pid"], 300)
        self.assertEqual(len(result["evidence"]), 11)

    def test_remote_continuity_preceding_chain_rejects_gap(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)
            latest = self.remote_continuity_input(root)
            preceding_first_value = json.loads(latest.read_text(encoding="utf-8"))
            preceding_first_value.update(
                before_snapshot_sha256="d" * 64,
                after_snapshot_sha256="e" * 64,
                attempts_completed_before=46,
                attempts_completed_after=46,
                attempts_remaining_after=18,
                direct_rsync_pid=200,
            )
            preceding_first = self.write(
                root, "continuity-preceding-1.json", preceding_first_value
            )
            preceding_second_value = dict(preceding_first_value)
            preceding_second_value.update(
                before_snapshot_sha256="f" * 64,
                after_snapshot_sha256="b" * 64,
            )
            preceding_second = self.write(
                root, "continuity-preceding-2.json", preceding_second_value
            )
            with self.assertRaisesRegex(ValueError, "not contiguous"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    remote_liveness_audit_path=liveness,
                    remote_progress_audit_path=progress,
                    remote_continuity_audit_path=[
                        preceding_first,
                        preceding_second,
                        latest,
                    ],
                )

    def test_remote_continuity_can_precede_current_progress(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)
            continuity = self.remote_continuity_input(root)
            value = json.loads(continuity.read_text(encoding="utf-8"))
            value.update(
                before_snapshot_sha256="d" * 64,
                after_snapshot_sha256="b" * 64,
                attempts_completed_before=46,
                attempts_completed_after=46,
                attempts_remaining_after=18,
            )
            continuity.write_text(json.dumps(value), encoding="utf-8")
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                remote_liveness_audit_path=liveness,
                remote_progress_audit_path=progress,
                remote_continuity_audit_path=continuity,
            )

        preceding = result["remote_job_liveness"]["preceding_same_attempt_continuity"]
        self.assertEqual(preceding["position"], "before_current_progress")
        self.assertEqual(preceding["attempts_completed_after"], 46)

    def test_remote_continuity_rejects_attempt_mismatch(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)
            continuity = self.remote_continuity_input(root)
            value = json.loads(continuity.read_text(encoding="utf-8"))
            value["attempts_completed_after"] = 49
            continuity.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "attempt counts"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    remote_liveness_audit_path=liveness,
                    remote_progress_audit_path=progress,
                    remote_continuity_audit_path=continuity,
                )

    def test_remote_continuity_rejects_nonzero_hours(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)
            continuity = self.remote_continuity_input(root)
            value = json.loads(continuity.read_text(encoding="utf-8"))
            value["counted_hours"] = 1.0
            continuity.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must remain zero-hour"):
                checkpoint.build_checkpoint(
                    *inputs[:-1],
                    [inputs[-1]],
                    remote_liveness_audit_path=liveness,
                    remote_progress_audit_path=progress,
                    remote_continuity_audit_path=continuity,
                )

    def test_prompt_source_and_assignment_plans_are_exposed_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            collection = self.write(
                root,
                "collection.json",
                {
                    "version": "collection_v1",
                    "collection_status": "planning_only_not_contracted",
                    "speaker_target": 2,
                    "gross_recording_target_hours": 40.0,
                    "acceptance_target_hours": 32.0,
                    "counted_hours": 0.0,
                },
            )
            prompt_queue = self.write(
                root,
                "prompt_queue.json",
                {
                    "version": "prompt_queue_v1",
                    "counted_hours": 0.0,
                    "sources": [
                        {
                            "source_id": "commissioned",
                            "source_type": "commissioned_original",
                            "queue_status": "contract_required",
                            "rights_status": "permission_required",
                            "eligible_prompt_hours": 0.0,
                        }
                    ],
                },
            )
            assignment = self.write(
                root,
                "assignment.json",
                {
                    "version": "assignment_v1",
                    "collection_plan_sha256": checkpoint.sha256_file(collection),
                    "unique_gross_prompt_hours": 15.0,
                    "assigned_gross_recording_hours": 40.0,
                    "prompt_tiers": [{"tier_id": "base"}],
                    "split_policy": {"group_isolation_unit": "split_group_id"},
                    "counted_hours": 0.0,
                },
            )
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                commissioned_collection_path=collection,
                prompt_source_queue_path=prompt_queue,
                prompt_assignment_plan_path=assignment,
            )

        self.assertEqual(result["prompt_source_queue"]["eligible_prompt_hours"], 0.0)
        self.assertEqual(
            result["prompt_assignment_plan"]["unique_gross_prompt_hours"], 15.0
        )
        self.assertEqual(result["prompt_assignment_plan"]["counted_hours"], 0.0)
        self.assertIn(
            "zero rights-cleared eligible prompt hours", result["blockers"][-1]
        )
        self.assertEqual(len(result["evidence"]), 9)

    def test_external_action_queue_is_exposed_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            action_queue = self.write(
                root,
                "actions.json",
                {
                    "version": "actions_v1",
                    "open_action_count": 1,
                    "counted_hours": 0.0,
                    "actions": [
                        {
                            "action_id": "authorize_worker",
                            "priority": 1,
                            "owner_role": "infrastructure_owner",
                            "action_class": "credential_authorization",
                            "status": "awaiting_explicit_authorization",
                            "blocking_scope": "one_source",
                            "dependencies": [],
                            "unlocks": ["retrieval pilot"],
                            "counted_hours": 0.0,
                        }
                    ],
                },
            )
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                external_action_queue_path=action_queue,
            )

        self.assertEqual(result["external_action_queue"]["open_action_count"], 1)
        self.assertEqual(result["external_action_queue"]["counted_hours"], 0.0)
        self.assertEqual(
            result["external_action_queue"]["actions"][0]["action_id"],
            "authorize_worker",
        )
        self.assertIn("1 unresolved owner actions", result["blockers"][-1])
        self.assertEqual(len(result["evidence"]), 7)

    def repeated_timeout_fixture(self):
        liveness = {
            "controller_id": "controller",
            "controller_pid": 10,
            "current_transfer_job_id": "current",
            "current_transfer_pid": 20,
            "after_snapshot_sha256": "1" * 64,
            "attempts_completed_after": 3,
            "max_attempts": 64,
            "attempts_remaining_after": 61,
            "latest_same_attempt_continuity": {
                "direct_rsync_pid": 104,
                "attempts_completed_after": 3,
            },
        }
        availability = {
            "status": "verified_long_running_host_availability",
            "guard_spans_lookback": True,
            "recent_ac_sleep_event_count": 0,
        }
        runtimes = [1818.0, 1820.0, 1817.0]
        delays = [30, 60, 120]
        value = {
            "audit_version": "omac_repeated_timeout_audit_v1",
            "status": "verified_three_consecutive_guarded_rsync_poll_timeouts",
            "generated_at": "2026-07-16T22:53:10+00:00",
            "inputs": {
                "transfer_log": {"path": "/log", "sha256": "5" * 64},
                "snapshot": {"path": "/snapshot", "sha256": "1" * 64},
                "progress_audit": {"path": "/progress", "sha256": "2" * 64},
                "transport_audit": {"path": "/transport", "sha256": "3" * 64},
                "availability_audit": {
                    "path": "/availability",
                    "sha256": "4" * 64,
                },
            },
            "host": "omacs-MacBook-Pro.local",
            "controller_id": "controller",
            "controller_pid": 10,
            "current_transfer_job_id": "current",
            "current_transfer_pid": 20,
            "configured_rsync_timeout_sec": 1800,
            "timeout_event_count": 3,
            "timeout_attempts": [
                {
                    "attempt": index,
                    "configured_timeout_sec": 1800,
                    "retry_delay_sec": delays[index - 1],
                    "estimated_active_runtime_sec": runtimes[index - 1],
                    "timeout_rsync_pid": 100 + index,
                }
                for index in range(1, 4)
            ],
            "active_attempt_number": 4,
            "active_attempt_started_at": "2026-07-16T22:51:22+00:00",
            "active_direct_rsync_pid": 104,
            "attempts_completed": 3,
            "max_attempts": 64,
            "attempts_remaining": 61,
            "retry_delay_sequence_sec": delays,
            "estimated_active_runtime_sequence_sec": runtimes,
            "system_sleep_event_observed_during_series": False,
            "guard_covers_full_timeout_series": True,
            "transport_localized_attempt_number": 3,
            "transport_localization": "upstream_of_omac_payload_write_observation",
            "root_cause_status": "not_identified",
            "root_cause_not_distinguished_between": [
                "k2_sender_or_source_storage_responsiveness",
                "network_path_responsiveness",
            ],
            "diagnosis": "bounded",
            "transfer_completion_verified": False,
            "operator_intervention_required_now": False,
            "safe_next_action": "continue_existing_transfer_without_parallel_launch",
            "remote_state_changed_by_audit": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        return value, liveness, availability

    def test_repeated_timeout_summary_is_typed_and_fail_closed(self):
        value, liveness, availability = self.repeated_timeout_fixture()
        summary = checkpoint.build_omac_repeated_timeout_summary(
            value,
            liveness,
            availability,
            "2" * 64,
            "4" * 64,
        )
        self.assertEqual(summary["timeout_event_count"], 3)
        self.assertEqual(summary["active_attempt_number"], 4)
        self.assertEqual(summary["root_cause_status"], "not_identified")
        self.assertEqual(summary["final_accepted_hours"], 0.0)

    def test_repeated_timeout_active_rsync_must_match_continuity(self):
        value, liveness, availability = self.repeated_timeout_fixture()
        value["active_direct_rsync_pid"] = 999
        with self.assertRaisesRegex(ValueError, "active rsync differs"):
            checkpoint.build_omac_repeated_timeout_summary(
                value,
                liveness,
                availability,
                "2" * 64,
                "4" * 64,
            )

    def test_repeated_timeout_selected_progress_hash_must_match(self):
        value, liveness, availability = self.repeated_timeout_fixture()
        with self.assertRaisesRegex(ValueError, "progress audit does not match"):
            checkpoint.build_omac_repeated_timeout_summary(
                value,
                liveness,
                availability,
                "9" * 64,
                "4" * 64,
            )

    def test_repeated_timeout_root_cause_claim_is_rejected(self):
        value, liveness, availability = self.repeated_timeout_fixture()
        value["root_cause_status"] = "identified"
        with self.assertRaisesRegex(ValueError, "diagnosis is not fail closed"):
            checkpoint.build_omac_repeated_timeout_summary(
                value,
                liveness,
                availability,
                "2" * 64,
                "4" * 64,
            )

    def k2_sender_stall_fixture(self):
        _repeated_value, liveness, _availability = self.repeated_timeout_fixture()
        repeated = {
            "attempts_completed": 3,
            "active_attempt_number": 4,
            "timeout_event_count": 3,
        }
        value = {
            "audit_version": "k2_sender_stall_audit_v1",
            "status": "verified_k2_sender_idle_with_source_fd_at_eof_and_empty_tcp_queues",
            "generated_at": "2026-07-16T23:27:00+00:00",
            "inputs": {
                "cross_host_binding": {"path": "/binding", "sha256": "1" * 64},
                "before_probe": {"path": "/before", "sha256": "2" * 64},
                "after_probe": {"path": "/after", "sha256": "3" * 64},
            },
            "omac_host": "omacs-MacBook-Pro.local",
            "k2_host": "Khatra-Dev-Nepals-Mac-Studio.local",
            "current_transfer_job_id": "current",
            "current_transfer_pid": 20,
            "active_attempt_number": 5,
            "attempts_completed": 4,
            "max_attempts": 64,
            "attempts_remaining": 60,
            "omac_receiver_rsync_pid": 30,
            "omac_receiver_ssh_pid": 31,
            "k2_sender_pid": 40,
            "k2_sender_parent_sshd_pid": 39,
            "observation_interval_sec": 89.0,
            "sender_cpu_time_advance_sec": 0.0,
            "sender_parent_cpu_time_advance_sec": 0.0,
            "source_file_path": "/Volumes/T9/asr_work/queryable/file.parquet",
            "source_file_inode": 77,
            "source_file_size_bytes": 1000,
            "source_fd_offset_bytes": 1000,
            "source_fd_at_eof": True,
            "source_fd_open_mode": "read_only",
            "source_file_changed": False,
            "sender_tcp_state": "ESTABLISHED",
            "sender_tcp_local_endpoint": "192.168.10.30.22",
            "sender_tcp_remote_endpoint": "192.168.10.41.50000",
            "sender_tcp_receive_queue_bytes": 0,
            "sender_tcp_send_queue_bytes": 0,
            "active_source_read_progress_observed": False,
            "localized_wait": "k2_sender_idle_with_source_fd_positioned_at_eof_before_observed_tcp_queueing",
            "root_cause_status": "not_identified",
            "root_cause_not_distinguished_between": [
                "rsync_or_ssh_application_protocol_wait",
                "network_path_responsiveness",
                "omac_receiver_responsiveness",
            ],
            "diagnosis": "bounded",
            "transfer_completion_verified": False,
            "operator_intervention_required_now": False,
            "safe_next_action": "continue_existing_transfer_without_parallel_launch",
            "remote_state_changed_by_audit": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        return value, liveness, repeated

    def test_k2_sender_stall_is_typed_as_next_retry_boundary(self):
        value, liveness, repeated = self.k2_sender_stall_fixture()
        summary = checkpoint.build_k2_sender_stall_summary(value, liveness, repeated)
        self.assertEqual(summary["active_attempt_number"], 5)
        self.assertEqual(
            summary["chronology_status"],
            "one_retry_boundary_after_selected_remote_liveness",
        )
        self.assertTrue(summary["source_fd_at_eof"])
        self.assertEqual(summary["root_cause_status"], "not_identified")
        self.assertEqual(summary["final_accepted_hours"], 0.0)

    def test_k2_sender_stall_retry_chronology_is_enforced(self):
        value, liveness, repeated = self.k2_sender_stall_fixture()
        value["attempts_completed"] = 3
        with self.assertRaisesRegex(ValueError, "retry chronology differs"):
            checkpoint.build_k2_sender_stall_summary(value, liveness, repeated)

    def test_k2_sender_stall_source_offset_must_equal_size(self):
        value, liveness, repeated = self.k2_sender_stall_fixture()
        value["source_fd_offset_bytes"] = 999
        with self.assertRaisesRegex(ValueError, "source-file evidence is inconsistent"):
            checkpoint.build_k2_sender_stall_summary(value, liveness, repeated)

    def test_k2_sender_stall_root_cause_claim_is_rejected(self):
        value, liveness, repeated = self.k2_sender_stall_fixture()
        value["root_cause_status"] = "identified"
        with self.assertRaisesRegex(ValueError, "diagnosis is not fail closed"):
            checkpoint.build_k2_sender_stall_summary(value, liveness, repeated)

    def omac_k2_cross_endpoint_fixture(self):
        sender_value, liveness, repeated = self.k2_sender_stall_fixture()
        sender = checkpoint.build_k2_sender_stall_summary(
            sender_value, liveness, repeated
        )
        value = {
            "audit_version": "omac_k2_cross_endpoint_stall_audit_v1",
            "status": "verified_cross_endpoint_idle_with_stable_incomplete_partial",
            "generated_at": "2026-07-16T23:53:19+00:00",
            "inputs": {
                "k2_sender_stall_audit": {
                    "path": "/sender",
                    "sha256": "1" * 64,
                },
                "before_probe": {"path": "/before", "sha256": "2" * 64},
                "after_probe": {"path": "/after", "sha256": "3" * 64},
            },
            **{
                field: sender[field]
                for field in (
                    "omac_host",
                    "k2_host",
                    "current_transfer_job_id",
                    "current_transfer_pid",
                    "active_attempt_number",
                    "attempts_completed",
                    "max_attempts",
                    "attempts_remaining",
                    "omac_receiver_rsync_pid",
                    "omac_receiver_ssh_pid",
                    "k2_sender_pid",
                    "k2_sender_parent_sshd_pid",
                    "source_file_path",
                    "source_file_inode",
                    "source_file_size_bytes",
                    "source_fd_offset_bytes",
                )
            },
            "observation_interval_sec": 105.0,
            "receiver_cpu_time_advance_sec": 0.0,
            "receiver_ssh_cpu_time_advance_sec": 0.0,
            "sender_cpu_time_advance_sec": 0.0,
            "sender_parent_cpu_time_advance_sec": 0.0,
            "source_fd_at_eof": True,
            "source_file_changed": False,
            "destination_final_path": (
                "/Users/omac/nepali_tts_10000h/k2_mirror/asr_work/queryable/file.parquet"
            ),
            "destination_final_missing": True,
            "destination_partial_path": (
                "/Users/omac/nepali_tts_10000h/k2_mirror/asr_work/queryable/"
                ".rsync-partial/file.parquet"
            ),
            "destination_partial_inode": 66,
            "destination_partial_size_bytes": 900,
            "destination_partial_missing_bytes": 100,
            "destination_partial_changed": False,
            "receiver_open_payload_regular_file_count": 0,
            "omac_tcp_state": "ESTABLISHED",
            "omac_tcp_local_endpoint": "192.168.10.41:50000",
            "omac_tcp_remote_endpoint": "192.168.10.30:22",
            "omac_tcp_receive_queue_bytes": 0,
            "omac_tcp_send_queue_bytes": 0,
            "k2_tcp_state": "ESTABLISHED",
            "k2_tcp_local_endpoint": "192.168.10.30:22",
            "k2_tcp_remote_endpoint": "192.168.10.41:50000",
            "k2_tcp_receive_queue_bytes": 0,
            "k2_tcp_send_queue_bytes": 0,
            "active_cross_endpoint_progress_observed": False,
            "localized_wait": (
                "cross_endpoint_idle_after_source_fd_eof_with_stable_incomplete_partial"
            ),
            "root_cause_status": "not_identified",
            "root_cause_not_distinguished_between": [
                "rsync_or_ssh_application_protocol_wait",
                "network_path_responsiveness_below_observed_queueing",
                "filesystem_or_process_state_not_visible_to_bounded_samples",
            ],
            "diagnosis": "bounded",
            "transfer_completion_verified": False,
            "operator_intervention_required_now": False,
            "safe_next_action": "continue_existing_transfer_without_parallel_launch",
            "remote_state_changed_by_audit": False,
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        return value, sender

    def test_omac_k2_cross_endpoint_stall_is_typed_as_same_attempt(self):
        value, sender = self.omac_k2_cross_endpoint_fixture()
        summary = checkpoint.build_omac_k2_cross_endpoint_stall_summary(
            value, sender, "1" * 64
        )
        self.assertEqual(summary["active_attempt_number"], 5)
        self.assertEqual(
            summary["chronology_status"], "same_attempt_as_k2_sender_stall"
        )
        self.assertEqual(summary["destination_partial_missing_bytes"], 100)
        self.assertEqual(summary["root_cause_status"], "not_identified")
        self.assertEqual(summary["final_accepted_hours"], 0.0)

    def test_omac_k2_cross_endpoint_partial_gap_is_enforced(self):
        value, sender = self.omac_k2_cross_endpoint_fixture()
        value["destination_partial_missing_bytes"] = 99
        with self.assertRaisesRegex(ValueError, "file evidence is inconsistent"):
            checkpoint.build_omac_k2_cross_endpoint_stall_summary(
                value, sender, "1" * 64
            )

    def test_omac_k2_cross_endpoint_reverse_socket_binding_is_enforced(self):
        value, sender = self.omac_k2_cross_endpoint_fixture()
        value["k2_tcp_remote_endpoint"] = "192.168.10.41:50001"
        with self.assertRaisesRegex(ValueError, "TCP evidence is inconsistent"):
            checkpoint.build_omac_k2_cross_endpoint_stall_summary(
                value, sender, "1" * 64
            )

    def test_omac_k2_cross_endpoint_root_cause_claim_is_rejected(self):
        value, sender = self.omac_k2_cross_endpoint_fixture()
        value["root_cause_status"] = "identified"
        with self.assertRaisesRegex(ValueError, "diagnosis is not fail closed"):
            checkpoint.build_omac_k2_cross_endpoint_stall_summary(
                value, sender, "1" * 64
            )

    def test_omac_k2_cross_endpoint_sender_hash_must_match(self):
        value, sender = self.omac_k2_cross_endpoint_fixture()
        with self.assertRaisesRegex(ValueError, "sender audit does not match"):
            checkpoint.build_omac_k2_cross_endpoint_stall_summary(
                value, sender, "9" * 64
            )

    def remote_phase_transition_fixture(self):
        _sender_value, liveness, _repeated = self.k2_sender_stall_fixture()
        cross_value, sender = self.omac_k2_cross_endpoint_fixture()
        cross = checkpoint.build_omac_k2_cross_endpoint_stall_summary(
            cross_value, sender, "1" * 64
        )
        value = {
            "audit_version": "remote_job_liveness_phase_transition_audit_v1",
            "status": "verified_serialized_transfer_phase_transition",
            "generated_at": "2026-07-19T22:05:28+00:00",
            "before_snapshot": "/before.json",
            "before_snapshot_sha256": "1" * 64,
            "before_captured_at": "2026-07-16T22:53:59+00:00",
            "after_snapshot": "/after.json",
            "after_snapshot_sha256": "4" * 64,
            "after_captured_at": "2026-07-19T22:05:15+00:00",
            "observation_interval_sec": 256276.0,
            "snapshot_host": "omacs-MacBook-Pro.local",
            "controller_id": "controller",
            "controller_pid": 10,
            "before_phase": "v1",
            "after_phase": "v2",
            "previous_transfer_job_id": "current",
            "previous_transfer_pid": 20,
            "previous_transfer_attempts_completed": 13,
            "previous_transfer_status": "complete",
            "previous_transfer_verification_differences": 0,
            "previous_manifest_sha256": "5" * 64,
            "replacement_transfer_job_id": "next",
            "replacement_transfer_pid": 30,
            "replacement_transfer_status": "running",
            "replacement_transfer_attempts_completed": 61,
            "replacement_transfer_max_attempts": 64,
            "replacement_transfer_attempts_remaining": 3,
            "replacement_manifest_sha256": "6" * 64,
            "active_direct_rsync_child_count": 1,
            "active_direct_rsync_child_pids": [31],
            "stale_superseded_running_record_count": 3,
            "stale_superseded_running_records": ["a.json", "b.json", "c.json"],
            "dependent_job_count": 4,
            "dependent_chain_status": "stable_live_waiting_with_recent_heartbeats",
            "phase_transition_serialization_status": (
                "one_verified_predecessor_one_live_next_phase_worker"
            ),
            "full_transfer_completion_verified": False,
            "operator_intervention_required_now": False,
            "safe_next_action": "continue_observation_without_parallel_launch",
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        return value, liveness, cross

    def test_remote_phase_transition_is_typed_after_v1_diagnosis(self):
        value, liveness, cross = self.remote_phase_transition_fixture()
        summary = checkpoint.build_remote_phase_transition_summary(
            value, liveness, cross
        )
        self.assertEqual(
            summary["status"],
            "verified_serialized_transfer_phase_transition_not_complete",
        )
        self.assertEqual(summary["previous_transfer_status"], "complete")
        self.assertEqual(summary["previous_transfer_attempts_completed"], 13)
        self.assertEqual(summary["current_phase"], "v2")
        self.assertEqual(summary["attempts_completed_after"], 61)
        self.assertEqual(summary["attempts_remaining_after"], 3)
        self.assertFalse(summary["full_transfer_completion_verified"])
        self.assertEqual(summary["final_accepted_hours"], 0.0)

    def test_remote_phase_transition_must_chain_selected_snapshot(self):
        value, liveness, cross = self.remote_phase_transition_fixture()
        value["before_snapshot_sha256"] = "9" * 64
        with self.assertRaisesRegex(
            ValueError, "does not chain from selected liveness"
        ):
            checkpoint.build_remote_phase_transition_summary(value, liveness, cross)

    def test_remote_phase_transition_requires_zero_difference_verification(self):
        value, liveness, cross = self.remote_phase_transition_fixture()
        value["previous_transfer_verification_differences"] = 1
        with self.assertRaisesRegex(ValueError, "predecessor evidence is inconsistent"):
            checkpoint.build_remote_phase_transition_summary(value, liveness, cross)

    def test_remote_phase_transition_replacement_budget_is_enforced(self):
        value, liveness, cross = self.remote_phase_transition_fixture()
        value["replacement_transfer_attempts_remaining"] = 4
        with self.assertRaisesRegex(ValueError, "replacement evidence is inconsistent"):
            checkpoint.build_remote_phase_transition_summary(value, liveness, cross)

    def test_remote_phase_transition_must_follow_cross_endpoint_attempt(self):
        value, liveness, cross = self.remote_phase_transition_fixture()
        value["previous_transfer_attempts_completed"] = 4
        with self.assertRaisesRegex(
            ValueError, "does not follow cross-endpoint evidence"
        ):
            checkpoint.build_remote_phase_transition_summary(value, liveness, cross)

    def test_remote_phase_transition_full_completion_claim_is_rejected(self):
        value, liveness, cross = self.remote_phase_transition_fixture()
        value["full_transfer_completion_verified"] = True
        with self.assertRaisesRegex(ValueError, "claims full completion"):
            checkpoint.build_remote_phase_transition_summary(value, liveness, cross)

    def remote_phase_rollover_fixture(self):
        phase_value, liveness, cross = self.remote_phase_transition_fixture()
        phase = checkpoint.build_remote_phase_transition_summary(
            phase_value, liveness, cross
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            rollover_path = self.remote_rollover_input(Path(temp_dir))
            rollover_value = json.loads(rollover_path.read_text(encoding="utf-8"))
        rollover_value.update(
            {
                "before_snapshot_sha256": phase["after_snapshot_sha256"],
                "controller_id": phase["controller_id"],
                "controller_pid": phase["controller_pid"],
                "controller_phase": phase["current_phase"],
                "previous_transfer_job_id": phase["current_transfer_job_id"],
                "previous_transfer_pid": phase["current_transfer_pid"],
                "previous_transfer_attempts_completed": 64,
                "previous_transfer_max_attempts": phase["max_attempts"],
                "replacement_transfer_job_id": "next-round-2",
                "replacement_transfer_pid": 40,
                "replacement_transfer_attempts_completed": 29,
                "replacement_transfer_attempts_remaining": 35,
                "transfer_manifest_sha256": phase["transfer_manifest_sha256"],
                "active_direct_rsync_child_pids": [41],
                "stale_superseded_running_records": phase[
                    "stale_superseded_running_records"
                ],
            }
        )
        rollover = checkpoint.build_remote_rollover_summary(rollover_value)
        return phase, rollover

    def test_remote_phase_rollover_preserves_completed_first_tranche(self):
        phase, rollover = self.remote_phase_rollover_fixture()
        summary = checkpoint.build_remote_phase_rollover_summary(phase, rollover)
        self.assertEqual(
            summary["status"],
            "verified_serialized_transfer_phase_transition_with_rollover_not_complete",
        )
        self.assertEqual(summary["previous_transfer_status"], "complete")
        self.assertEqual(summary["rolled_transfer_status"], "failed")
        self.assertEqual(summary["rolled_transfer_attempts_completed"], 64)
        self.assertEqual(summary["current_transfer_job_id"], "next-round-2")
        self.assertEqual(summary["attempts_completed_after"], 29)
        self.assertEqual(summary["attempts_remaining_after"], 35)
        self.assertFalse(summary["full_transfer_completion_verified"])
        self.assertEqual(summary["final_accepted_hours"], 0.0)

    def test_remote_phase_rollover_must_chain_selected_snapshot(self):
        phase, rollover = self.remote_phase_rollover_fixture()
        rollover["before_snapshot_sha256"] = "9" * 64
        with self.assertRaisesRegex(ValueError, "does not chain"):
            checkpoint.build_remote_phase_rollover_summary(phase, rollover)

    def test_remote_phase_rollover_is_typed_in_checkpoint(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)
            phase_value, _phase_liveness, _cross = (
                self.remote_phase_transition_fixture()
            )
            phase_value.update(
                {
                    "before_snapshot_sha256": "a" * 64,
                    "after_snapshot_sha256": "4" * 64,
                    "controller_pid": 100,
                    "previous_transfer_job_id": "transfer",
                    "previous_transfer_pid": 101,
                    "previous_transfer_attempts_completed": 51,
                    "replacement_transfer_job_id": "next",
                    "replacement_transfer_pid": 102,
                }
            )
            phase_path = self.write(root, "phase.json", phase_value)
            rollover_path = self.remote_rollover_input(root)
            rollover_value = json.loads(rollover_path.read_text(encoding="utf-8"))
            rollover_value.update(
                {
                    "before_snapshot_sha256": "4" * 64,
                    "controller_id": "controller",
                    "controller_pid": 100,
                    "controller_phase": "v2",
                    "previous_transfer_job_id": "next",
                    "previous_transfer_pid": 102,
                    "previous_transfer_attempts_completed": 64,
                    "previous_transfer_max_attempts": 64,
                    "replacement_transfer_job_id": "next-round-2",
                    "replacement_transfer_pid": 103,
                    "replacement_transfer_attempts_completed": 29,
                    "replacement_transfer_attempts_remaining": 35,
                    "transfer_manifest_sha256": "6" * 64,
                    "active_direct_rsync_child_pids": [104],
                    "stale_superseded_running_records": [
                        "a.json",
                        "b.json",
                        "c.json",
                    ],
                }
            )
            rollover_path.write_text(json.dumps(rollover_value), encoding="utf-8")
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                remote_liveness_audit_path=liveness,
                remote_progress_audit_path=progress,
                remote_phase_transition_audit_path=phase_path,
                remote_rollover_audit_path=rollover_path,
            )

        remote = result["remote_job_liveness"]
        self.assertEqual(remote["previous_transfer_status"], "complete")
        self.assertEqual(remote["rolled_transfer_status"], "failed")
        self.assertEqual(remote["current_transfer_job_id"], "next-round-2")
        self.assertIn("next-phase replacement", result["blockers"][-1])
        self.assertEqual(len(result["evidence"]), 10)

    def remote_completion_fixture(self):
        phase = {
            "status": "verified_serialized_transfer_phase_transition_not_complete",
            "after_snapshot_sha256": "4" * 64,
            "controller_id": "controller",
            "controller_pid": 10,
            "previous_transfer_job_id": "first",
            "previous_transfer_manifest_sha256": "5" * 64,
            "current_transfer_job_id": "next",
            "current_transfer_pid": 30,
            "attempts_completed_after": 61,
            "max_attempts": 64,
            "transfer_manifest_sha256": "6" * 64,
            "stale_superseded_running_records": ["a.json", "b.json", "c.json"],
            "full_transfer_completion_verified": False,
        }
        value = {
            "audit_version": "remote_job_liveness_completion_audit_v1",
            "status": "verified_serialized_transfer_completion",
            "generated_at": "2026-07-19T22:20:00+00:00",
            "before_snapshot": "/before.json",
            "before_snapshot_sha256": "4" * 64,
            "before_captured_at": "2026-07-19T22:05:15+00:00",
            "after_snapshot": "/after.json",
            "after_snapshot_sha256": "7" * 64,
            "after_captured_at": "2026-07-19T22:19:15+00:00",
            "observation_interval_sec": 840.0,
            "snapshot_host": "omacs-MacBook-Pro.local",
            "controller_id": "controller",
            "controller_pid": 10,
            "controller_status": "complete",
            "controller_phase": "complete",
            "first_transfer_job_id": "first",
            "first_transfer_manifest_sha256": "5" * 64,
            "first_transfer_verification_differences": 0,
            "final_transfer_job_id": "next",
            "final_transfer_pid": 30,
            "final_transfer_attempts_completed": 64,
            "final_transfer_max_attempts": 64,
            "final_transfer_manifest_sha256": "6" * 64,
            "final_transfer_verification_differences": 0,
            "stale_superseded_running_record_count": 3,
            "stale_superseded_running_records": ["a.json", "b.json", "c.json"],
            "live_transfer_worker_count_after": 0,
            "live_final_rsync_child_count_after": 0,
            "dependent_job_count": 4,
            "dependent_statuses": {
                "omac_post_transfer_audits_20260715": "running",
                "omac_queryable_publisher_20260715": "waiting",
                "omac_manifest_ast_20260715": "waiting",
                "omac_fingerprint_backfill_20260715": "waiting",
            },
            "failed_or_interrupted_dependents": [],
            "dependent_chain_status": "existing_serialized_downstream_chain_released",
            "full_transfer_completion_verified": True,
            "operator_intervention_required_now": False,
            "safe_next_action": "continue_existing_serialized_downstream_chain",
            "candidate_audio_hours": 0.0,
            "counted_hours": 0.0,
            "final_accepted_hours": 0.0,
        }
        return value, phase

    def test_remote_completion_is_typed_and_remains_zero_hour(self):
        value, phase = self.remote_completion_fixture()
        summary = checkpoint.build_remote_completion_summary(value, phase)
        self.assertEqual(summary["status"], "verified_serialized_transfer_completion")
        self.assertTrue(summary["full_transfer_completion_verified"])
        self.assertTrue(summary["transfer_completion_verified"])
        self.assertEqual(summary["final_transfer_attempts_completed"], 64)
        self.assertEqual(
            summary["dependent_statuses"]["omac_post_transfer_audits_20260715"],
            "running",
        )
        self.assertEqual(summary["final_accepted_hours"], 0.0)

    def test_remote_completion_must_chain_phase_transition_snapshot(self):
        value, phase = self.remote_completion_fixture()
        value["before_snapshot_sha256"] = "9" * 64
        with self.assertRaisesRegex(ValueError, "does not chain from phase transition"):
            checkpoint.build_remote_completion_summary(value, phase)

    def test_remote_completion_rejects_final_transfer_identity_change(self):
        value, phase = self.remote_completion_fixture()
        value["final_transfer_job_id"] = "unexpected"
        with self.assertRaisesRegex(ValueError, "final-tranche evidence"):
            checkpoint.build_remote_completion_summary(value, phase)

    def test_remote_completion_rejects_nonzero_hours(self):
        value, phase = self.remote_completion_fixture()
        value["counted_hours"] = 1.0
        with self.assertRaisesRegex(ValueError, "must remain zero-hour"):
            checkpoint.build_remote_completion_summary(value, phase)

    def test_remote_completion_failed_dependents_require_inspection(self):
        value, phase = self.remote_completion_fixture()
        value["dependent_statuses"]["omac_post_transfer_audits_20260715"] = "failed"
        value["failed_or_interrupted_dependents"] = [
            "omac_post_transfer_audits_20260715"
        ]
        value["dependent_chain_status"] = "existing_serialized_downstream_chain_failed"
        value["operator_intervention_required_now"] = True
        value["safe_next_action"] = "inspect_existing_serialized_downstream_failure"
        summary = checkpoint.build_remote_completion_summary(value, phase)
        self.assertTrue(summary["operator_intervention_required_now"])
        self.assertEqual(
            summary["safe_next_action"],
            "inspect_existing_serialized_downstream_failure",
        )

    def test_remote_completion_accepts_phase_rollover_chain(self):
        phase, rollover = self.remote_phase_rollover_fixture()
        combined = checkpoint.build_remote_phase_rollover_summary(phase, rollover)
        value, _prior_phase = self.remote_completion_fixture()
        value.update(
            {
                "before_snapshot_sha256": combined["after_snapshot_sha256"],
                "controller_id": combined["controller_id"],
                "controller_pid": combined["controller_pid"],
                "first_transfer_job_id": combined["previous_transfer_job_id"],
                "first_transfer_manifest_sha256": combined[
                    "previous_transfer_manifest_sha256"
                ],
                "final_transfer_job_id": combined["current_transfer_job_id"],
                "final_transfer_pid": combined["current_transfer_pid"],
                "final_transfer_manifest_sha256": combined["transfer_manifest_sha256"],
                "stale_superseded_running_records": combined[
                    "stale_superseded_running_records"
                ],
            }
        )
        summary = checkpoint.build_remote_completion_summary(value, combined)
        self.assertTrue(summary["full_transfer_completion_verified"])
        self.assertEqual(
            summary["final_transfer_job_id"], combined["current_transfer_job_id"]
        )

    def test_remote_completion_replaces_live_phase_in_checkpoint(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            inputs = self.inputs(root)
            liveness, progress = self.remote_liveness_inputs(root)

            phase_value, _phase_liveness, _cross = (
                self.remote_phase_transition_fixture()
            )
            phase_value.update(
                {
                    "before_snapshot_sha256": "a" * 64,
                    "after_snapshot_sha256": "4" * 64,
                    "controller_pid": 100,
                    "previous_transfer_job_id": "transfer",
                    "previous_transfer_pid": 101,
                    "previous_transfer_attempts_completed": 51,
                    "replacement_transfer_job_id": "next",
                    "replacement_transfer_pid": 102,
                }
            )
            phase_path = self.write(root, "phase.json", phase_value)

            completion_value, _phase_summary = self.remote_completion_fixture()
            completion_value.update(
                {
                    "controller_pid": 100,
                    "first_transfer_job_id": "transfer",
                    "final_transfer_pid": 102,
                }
            )
            completion_path = self.write(root, "completion.json", completion_value)
            result = checkpoint.build_checkpoint(
                *inputs[:-1],
                [inputs[-1]],
                remote_liveness_audit_path=liveness,
                remote_progress_audit_path=progress,
                remote_phase_transition_audit_path=phase_path,
                remote_completion_audit_path=completion_path,
            )

        remote = result["remote_job_liveness"]
        self.assertEqual(remote["status"], "verified_serialized_transfer_completion")
        self.assertTrue(remote["full_transfer_completion_verified"])
        self.assertNotIn(
            "full mirror completion is not verified", " ".join(result["blockers"])
        )
        self.assertIn(
            "downstream chain is not verified complete", result["blockers"][-1]
        )
        self.assertEqual(len(result["evidence"]), 10)


if __name__ == "__main__":
    unittest.main()
