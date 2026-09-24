import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_full_translation_audio_provenance.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_full_translation_audio_provenance", SCRIPT)
assert SPEC and SPEC.loader
audit_script = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit_script)


class FullTranslationAudioProvenanceAuditTests(unittest.TestCase):
    def write_json(self, path, value):
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def update_json(self, path, callback):
        value = json.loads(path.read_text(encoding="utf-8"))
        callback(value)
        path.write_text(json.dumps(value), encoding="utf-8")

    def write_tsv(self, path, fields, rows):
        with path.open("w", encoding="utf-8", newline="") as target:
            writer = csv.DictWriter(target, fieldnames=fields, delimiter="\t")
            writer.writeheader()
            writer.writerows(rows)
        return path

    def write_inputs(self, root):
        repo_id = "owner/translated"
        revision = "a" * 40
        expected_rows = 1062
        expected_hours = 2.36
        expected_risk_rows = 51
        expected_risk_hours = round(expected_risk_rows * 8.0 / 3600.0, 6)
        expected_listening_rows = 160
        expected_listening_hours = 0.4
        expected_reference_rows = 272400
        expected_license = "cc-by-4.0"
        payload_paths = sorted(audit_script.expected_payload_paths(3))
        payload_sizes = [100, 110, 120]
        payload_bytes = sum(payload_sizes)

        card = root / "README.md"
        card.write_text(
            """---
language:
- ne
- en
task_categories:
- automatic-speech-recognition
license: cc-by-4.0
---

# Nepali Speech Dataset for Whisper

Nepali audio recordings with English translations.

- **Total samples:** 1062
- **Audio format:** WAV, 16kHz
- **Source language:** Nepali (ne)
- **Target language:** English (en)

print(sample['sentence'])  # English translation
""",
            encoding="utf-8",
        )
        card_hash = audit_script.sha256_file(card)
        card_blob = audit_script.git_blob_sha1(card)
        siblings = [
            {"rfilename": ".gitattributes", "size": 10, "blobId": "b" * 40},
            {"rfilename": "README.md", "size": card.stat().st_size, "blobId": card_blob},
        ]
        for index, (name, size) in enumerate(zip(payload_paths, payload_sizes), 1):
            siblings.append(
                {
                    "rfilename": name,
                    "size": size,
                    "blobId": f"{index:040x}",
                    "lfs": {"sha256": f"{index:064x}", "size": size},
                }
            )
        repository_bytes = sum(row["size"] for row in siblings)
        discovery = root / "discovery.jsonl"
        discovery.write_text(
            json.dumps(
                {
                    "repo_id": repo_id,
                    "revision": revision,
                    "declared_license": expected_license,
                    "gated": "False",
                    "private": False,
                    "repository_files": 5,
                    "repository_bytes": repository_bytes,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        repository = self.write_json(
            root / "repository.json",
            {
                "id": repo_id,
                "sha": revision,
                "private": False,
                "gated": False,
                "tags": [f"license:{expected_license}"],
                "cardData": {
                    "license": expected_license,
                    "language": ["ne", "en"],
                    "task_categories": ["automatic-speech-recognition"],
                },
                "siblings": siblings,
            },
        )
        retrieval = self.write_json(
            root / "retrieval.json",
            {
                "status": "verified_revision_bound_retrieval",
                "repo_id": repo_id,
                "revision": revision,
                "source_path": "README.md",
                "credential_mode": "public_unauthenticated",
                "credential_value_recorded": False,
                "bytes": card.stat().st_size,
                "sha256": card_hash,
                "response_headers": {"x_repo_commit": revision, "etag": f'"{card_blob}"'},
            },
        )

        full_fields = [
            "repo_id", "parquet_file", "row_group", "row_index_in_group", "path",
            "duration_sec", "samplerate", "channels", "format", "byte_len",
            "audio_sha1", "text_norm_sha1", "local_catalog_text_overlap", "text_chars",
        ]
        quality_fields = [
            "row_id", "repo_id", "parquet_file", "row_group", "row_index_in_group",
            "path", "duration_sec", "samplerate", "channels", "format", "subtype",
            "byte_len", "audio_sha1", "pcm_sha256", "rms_dbfs", "peak_dbfs",
            "silence_ratio", "clipping_ratio", "risk_flags", "text_chars",
        ]
        rates = [16000] * 103 + [44100] * 465 + [48000] * 494
        channels = [1] * 390 + [2] * 672
        full_rows = []
        quality_rows = []
        row_number = 0
        for parquet_file in payload_paths:
            for group, count in ((0, 100), (1, 100), (2, 100), (3, 54)):
                for row_index in range(count):
                    digest_index = row_number + 1
                    encoded = f"{digest_index:040x}"
                    pcm = f"{digest_index:064x}"
                    common = {
                        "repo_id": repo_id,
                        "parquet_file": parquet_file,
                        "row_group": str(group),
                        "row_index_in_group": str(row_index),
                        "path": f"audio-{digest_index}.wav",
                        "duration_sec": "8.0",
                        "samplerate": str(rates[row_number]),
                        "channels": str(channels[row_number]),
                        "format": "WAV",
                        "byte_len": "1000",
                        "audio_sha1": encoded,
                        "text_chars": "50",
                    }
                    full_rows.append(
                        {
                            **common,
                            "text_norm_sha1": f"{digest_index + expected_rows:040x}",
                            "local_catalog_text_overlap": "False",
                        }
                    )
                    quality_rows.append(
                        {
                            "row_id": f"{parquet_file}:rg{group}:row{row_index}",
                            **common,
                            "subtype": "PCM_16",
                            "pcm_sha256": pcm,
                            "rms_dbfs": "-20.0",
                            "peak_dbfs": "-2.0",
                            "silence_ratio": "0.1",
                            "clipping_ratio": "0.0",
                            "risk_flags": "very_quiet" if row_number < expected_risk_rows else "",
                        }
                    )
                    row_number += 1
        full_rows_path = self.write_tsv(root / "full.tsv", full_fields, full_rows)
        quality_rows_path = self.write_tsv(root / "quality.tsv", quality_fields, quality_rows)

        format_counts = {}
        for row in quality_rows:
            key = f"{row['channels']}ch_{row['samplerate']}hz_WAV_PCM_16"
            format_counts[key] = format_counts.get(key, 0) + 1
        summary = {
            "repo_id": repo_id,
            "parquet_files": 3,
            "parquet_bytes": payload_bytes,
            "metadata_rows": expected_rows,
            "sample_rows": expected_rows,
            "sample_duration_hours": expected_hours,
            "sample_unique_audio_sha1": expected_rows,
            "local_catalog_text_overlap_sample_rows": 0,
            "decode_error_rows": 0,
            "missing_audio_rows": 0,
            "samplerates": sorted(audit_script.EXPECTED_SAMPLE_RATE_COUNTS),
            "channels": sorted(audit_script.EXPECTED_CHANNEL_COUNTS),
            "formats": ["WAV"],
            "full_row_coverage": True,
        }
        full_audit = self.write_json(
            root / "full.json",
            {
                "status": "candidate_full_embedded_audio_duration_audited_not_counted",
                "repos": [repo_id],
                "repo_count": 1,
                "sample_rows": expected_rows,
                "sample_duration_hours": expected_hours,
                "full_row_coverage": True,
                "errors": [],
                "repo_summaries": [summary],
                "counted_clean_hours": 0.0,
            },
        )
        quality_audit = self.write_json(
            root / "quality.json",
            {
                "status": "risk_rows_found",
                "repo_id": repo_id,
                "source_full_row_coverage": True,
                "source_rows": expected_rows,
                "audited_rows": expected_rows,
                "duration_hours": expected_hours,
                "decode_error_rows": 0,
                "missing_audio_rows": 0,
                "unique_encoded_audio_sha1": expected_rows,
                "unique_pcm_sha256": expected_rows,
                "internal_exact_pcm_duplicate_groups": 0,
                "internal_exact_pcm_duplicate_rows": 0,
                "internal_exact_pcm_duplicate_surplus_rows": 0,
                "risk_rows": expected_risk_rows,
                "risk_hours": expected_risk_hours,
                "risk_flag_counts": {"very_quiet": expected_risk_rows},
                "format_counts": format_counts,
                "errors": [],
                "counted_clean_hours": 0.0,
            },
        )
        cross = self.write_json(
            root / "cross.json",
            {
                "status": "ok_no_cross_corpus_pcm_overlap",
                "source": repo_id,
                "hf_hash_rows": expected_rows,
                "reference_rows": expected_reference_rows,
                "reference_fingerprinted_rows": expected_reference_rows,
                "reference_error_manifest_count": 0,
                "reference_missing_audio_files": 0,
                "reference_decode_error_rows": 0,
                "overlap_rows": 0,
                "overlap_hf_rows": 0,
                "overlap_hf_duration_hours": 0.0,
                "counted_clean_hours": 0.0,
            },
        )
        listening_pack = self.write_json(
            root / "pack.json",
            {
                "status": "ready_for_human_review",
                "repo_id": repo_id,
                "target_rows": expected_listening_rows,
                "sample_rows": expected_listening_rows,
                "sample_hours": expected_listening_hours,
                "copied_audio_files": expected_listening_rows,
                "labeled_rows": 0,
                "unlabeled_rows": expected_listening_rows,
                "missing_audio_files": 0,
                "risk_population_rows": expected_risk_rows,
                "selected_risk_rows": expected_risk_rows,
                "bucket_counts": {"qc_risk": 51, "random_nonrisk": 109},
                "counted_clean_hours": 0.0,
            },
        )
        listening_labels = self.write_json(
            root / "labels.json",
            {
                "review_rows": expected_listening_rows,
                "labeled_rows": 0,
                "unlabeled_rows": expected_listening_rows,
                "decision_counts": {"unlabeled": expected_listening_rows},
                "duration_hours_by_decision": {"unlabeled": expected_listening_hours},
            },
        )
        provenance = self.write_json(
            root / "provenance.json",
            {
                "repo_id": repo_id,
                "hf_sha": revision,
                "private": False,
                "gated": False,
                "license_tag": expected_license,
                "card_license": expected_license,
                "license_evidence_status": "explicit_cc_by_4_0",
                "readme_sha256": card_hash,
                "readme_bytes": card.stat().st_size,
                "readme_has_named_upstream_source": False,
                "readme_has_attribution_detail": False,
                "readme_has_consent_or_rights_detail": False,
                "file_summary": {
                    "file_count": 5,
                    "total_bytes": repository_bytes,
                    "files": [{"path": row["rfilename"], "size": row["size"]} for row in siblings],
                },
                "audited_audio_rows": expected_rows,
                "audited_audio_hours": expected_hours,
                "full_row_coverage": True,
                "cross_pcm_status": "ok_no_cross_corpus_pcm_overlap",
                "listening_pack_status": "ready_for_human_review",
                "listening_pack_rows": expected_listening_rows,
                "provenance_status": "license_evidence_present_upstream_source_incomplete",
                "counted_clean_hours": 0.0,
            },
        )
        triage = self.write_json(
            root / "triage.json",
            {
                "decisions": [
                    {
                        "repo_id": repo_id,
                        "revision": revision,
                        "declared_license": expected_license,
                        "decision": "hold_asr_original_recording_provenance_missing",
                    }
                ]
            },
        )
        kwargs = {
            "discovery_path": discovery,
            "repository_info_path": repository,
            "retrieval_summary_path": retrieval,
            "source_card_path": card,
            "provenance_path": provenance,
            "full_audio_audit_path": full_audit,
            "full_audio_rows_path": full_rows_path,
            "quality_audit_path": quality_audit,
            "quality_rows_path": quality_rows_path,
            "cross_corpus_path": cross,
            "listening_pack_path": listening_pack,
            "listening_labels_path": listening_labels,
            "triage_path": triage,
            "repo_id": repo_id,
            "revision": revision,
            "expected_license": expected_license,
            "expected_rows": expected_rows,
            "expected_payload_shards": 3,
            "expected_payload_bytes": payload_bytes,
            "expected_hours": expected_hours,
            "expected_risk_rows": expected_risk_rows,
            "expected_risk_hours": expected_risk_hours,
            "expected_listening_rows": expected_listening_rows,
            "expected_listening_hours": expected_listening_hours,
            "expected_reference_rows": expected_reference_rows,
            "output": root / "out.json",
        }
        return kwargs

    def run_fixture(self, mutate=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        kwargs = self.write_inputs(Path(temporary.name))
        if mutate:
            mutate(kwargs)
        return audit_script.audit(**kwargs)

    def test_full_translation_source_remains_zero_hour(self):
        result = self.run_fixture()
        self.assertEqual(
            result["status"],
            "verified_exact_revision_full_audio_translation_text_and_rights_blocked",
        )
        self.assertEqual(result["measured_audio_rows"], 1062)
        self.assertEqual(result["candidate_audio_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_revision_drift_is_rejected(self):
        def mutate(kwargs):
            self.update_json(kwargs["repository_info_path"], lambda value: value.update(sha="b" * 40))
        with self.assertRaisesRegex(ValueError, "identity mismatch"):
            self.run_fixture(mutate)

    def test_duplicate_lfs_identity_is_rejected(self):
        def mutate(kwargs):
            def duplicate(value):
                value["siblings"][3]["lfs"]["sha256"] = value["siblings"][2]["lfs"]["sha256"]
            self.update_json(kwargs["repository_info_path"], duplicate)
        with self.assertRaisesRegex(ValueError, "LFS hashes are not unique"):
            self.run_fixture(mutate)

    def test_full_row_overlap_drift_is_rejected(self):
        def mutate(kwargs):
            lines = kwargs["full_audio_rows_path"].read_text().splitlines()
            cells = lines[1].split("\t")
            cells[12] = "True"
            lines[1] = "\t".join(cells)
            kwargs["full_audio_rows_path"].write_text("\n".join(lines) + "\n")
        with self.assertRaisesRegex(ValueError, "text overlap"):
            self.run_fixture(mutate)

    def test_pcm_duplicate_drift_is_rejected(self):
        def mutate(kwargs):
            lines = kwargs["quality_rows_path"].read_text().splitlines()
            first = lines[1].split("\t")
            second = lines[2].split("\t")
            second[13] = first[13]
            lines[2] = "\t".join(second)
            kwargs["quality_rows_path"].write_text("\n".join(lines) + "\n")
        with self.assertRaisesRegex(ValueError, "PCM hashes are not unique"):
            self.run_fixture(mutate)

    def test_cross_corpus_overlap_drift_is_rejected(self):
        def mutate(kwargs):
            self.update_json(kwargs["cross_corpus_path"], lambda value: value.update(overlap_rows=1))
        with self.assertRaisesRegex(ValueError, "overlap_rows mismatch"):
            self.run_fixture(mutate)

    def test_completed_listening_requires_a_new_decision(self):
        def mutate(kwargs):
            self.update_json(kwargs["listening_labels_path"], lambda value: value.update(labeled_rows=1))
        with self.assertRaisesRegex(ValueError, "completed labels"):
            self.run_fixture(mutate)

    def test_triage_promotion_drift_is_rejected(self):
        def mutate(kwargs):
            self.update_json(
                kwargs["triage_path"],
                lambda value: value["decisions"][0].update(decision="retrieve"),
            )
        with self.assertRaisesRegex(ValueError, "triage decision mismatch"):
            self.run_fixture(mutate)

    def test_provenance_promotion_drift_is_rejected(self):
        def mutate(kwargs):
            self.update_json(
                kwargs["provenance_path"],
                lambda value: value.update(readme_has_named_upstream_source=True),
            )
        with self.assertRaisesRegex(ValueError, "named_upstream_source changed"):
            self.run_fixture(mutate)

    def test_declared_text_overlap_profile_is_accepted(self):
        def mutate(kwargs):
            lines = kwargs["full_audio_rows_path"].read_text().splitlines()
            for index in range(1, 32):
                cells = lines[index].split("\t")
                cells[12] = "True"
                lines[index] = "\t".join(cells)
            kwargs["full_audio_rows_path"].write_text("\n".join(lines) + "\n")

            def update_summary(value):
                summary = value["repo_summaries"][0]
                summary["local_catalog_text_overlap_sample_rows"] = 31
                summary["estimated_locally_fresh_after_text_overlap_hours"] = 1.5

            self.update_json(kwargs["full_audio_audit_path"], update_summary)
            kwargs["expected_text_overlap_rows"] = 31
            kwargs["expected_locally_fresh_text_hours"] = 1.5

        result = self.run_fixture(mutate)
        self.assertEqual(result["local_catalog_exact_text_overlap_rows"], 31)
        self.assertEqual(result["historical_locally_fresh_text_estimate_hours"], 1.5)

    def test_text_overlap_count_drift_is_rejected(self):
        def mutate(kwargs):
            kwargs["expected_text_overlap_rows"] = 1

        with self.assertRaisesRegex(ValueError, "overlap"):
            self.run_fixture(mutate)

    def test_listening_target_can_exceed_sampled_rows(self):
        def mutate(kwargs):
            self.update_json(
                kwargs["listening_pack_path"],
                lambda value: value.update(target_rows=200),
            )
            kwargs["expected_listening_target_rows"] = 200

        result = self.run_fixture(mutate)
        self.assertEqual(result["listening_rows"], 160)

    def test_all_16khz_profile_confirms_card_claim(self):
        def mutate(kwargs):
            full_lines = kwargs["full_audio_rows_path"].read_text().splitlines()
            for index in range(1, len(full_lines)):
                cells = full_lines[index].split("\t")
                cells[6] = "16000"
                full_lines[index] = "\t".join(cells)
            kwargs["full_audio_rows_path"].write_text("\n".join(full_lines) + "\n")

            quality_lines = kwargs["quality_rows_path"].read_text().splitlines()
            for index in range(1, len(quality_lines)):
                cells = quality_lines[index].split("\t")
                cells[7] = "16000"
                quality_lines[index] = "\t".join(cells)
            kwargs["quality_rows_path"].write_text("\n".join(quality_lines) + "\n")

            self.update_json(
                kwargs["full_audio_audit_path"],
                lambda value: value["repo_summaries"][0].update(samplerates=[16000]),
            )
            self.update_json(
                kwargs["quality_audit_path"],
                lambda value: value.update(
                    format_counts={
                        "1ch_16000hz_WAV_PCM_16": 390,
                        "2ch_16000hz_WAV_PCM_16": 672,
                    }
                ),
            )
            kwargs["expected_sample_rate_counts"] = {16000: 1062}

        result = self.run_fixture(mutate)
        self.assertEqual(
            result["measured_audio_format_status"],
            "card_16khz_claim_confirmed_by_full_row_ledger",
        )
        self.assertEqual(result["measured_rows_outside_16khz"], 0)


if __name__ == "__main__":
    unittest.main()
