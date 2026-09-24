from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "audit_hf_infobay_pair.py"
SPEC = importlib.util.spec_from_file_location("audit_hf_infobay_pair", SCRIPT)
assert SPEC and SPEC.loader
auditor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(auditor)


class HfInfoBayPairAuditTests(unittest.TestCase):
    single_repo = "InfoBayAI/Nepali-Call-Center-Audio-Dataset-Single-Channel"
    single_revision = "a" * 40
    dual_repo = "InfoBayAI/Nepali_Call_Center_Audio_Dataset_Dual_Channel"
    dual_revision = "b" * 40

    @staticmethod
    def write_json(path: Path, value: dict) -> Path:
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    @staticmethod
    def mutate(path: Path, callback) -> None:
        value = json.loads(path.read_text(encoding="utf-8"))
        callback(value)
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")

    def listing_fixture(
        self,
        root: Path,
        channel: str,
        repo_id: str,
        revision: str,
        all_language_hours: int,
    ) -> tuple[dict, dict[str, Path]]:
        card = root / f"{channel}_README.md"
        card.write_text(
            "---\nlicense: cc-by-4.0\n---\n"
            f"This is a {channel}-channel dataset containing {all_language_hours:,} hours "
            "of calls across 32 languages.\n"
            "Duration: 235,410 hours\n"
            "Sampling Rate: 8000 Hz\n"
            "Recordings were procured through formal agreements. "
            "This dataset is provided for research and educational purposes only. "
            "It contains only sample data. Enterprise licensing options are available.\n",
            encoding="utf-8",
        )
        card_blob = auditor.git_blob_sha1(card)
        card_sha = auditor.sha256_file(card)
        paths = auditor.expected_paths(channel)
        files = []
        audio_files = []
        for index, path in enumerate(sorted(paths)):
            if path == ".gitattributes":
                row = {
                    "path": path,
                    "size": 10,
                    "blob_id": "1" * 40,
                    "lfs_sha256": None,
                }
            elif path == "README.md":
                row = {
                    "path": path,
                    "size": card.stat().st_size,
                    "blob_id": card_blob,
                    "lfs_sha256": None,
                }
            else:
                row = {
                    "path": path,
                    "size": 100 + index,
                    "blob_id": f"{index + 2:040x}",
                    "lfs_sha256": f"{index + 2:064x}",
                }
                audio_files.append(dict(row))
            files.append(row)
        repository_bytes = sum(row["size"] for row in files)
        audio_bytes = sum(row["size"] for row in audio_files)
        inventory = self.write_json(
            root / f"{channel}_inventory.json",
            {
                "status": "verified",
                "repo_id": repo_id,
                "requested_revision": revision,
                "resolved_revision": revision,
                "private": False,
                "gated": "auto",
                "credential_mode": "cached_token",
                "credential_value_recorded": False,
                "payload_retrieval_status": "not_retrieved",
                "license_tags": ["cc-by-4.0"],
                "repository_files": len(files),
                "repository_bytes": repository_bytes,
                "audio_file_count": len(audio_files),
                "audio_bytes": audio_bytes,
                "files": files,
                "audio_files": audio_files,
                "support_files": [
                    {
                        "path": "README.md",
                        "size": card.stat().st_size,
                        "blob_id": card_blob,
                        "lfs_sha256": None,
                    }
                ],
                "counted_hours": 0.0,
            },
        )
        manifest = root / f"{channel}_manifest.jsonl"
        manifest.write_text(
            json.dumps(
                {
                    "status": "verified",
                    "source_path": "README.md",
                    "repo_id": repo_id,
                    "revision": revision,
                    "credential_mode": "cached_token",
                    "credential_value_recorded": False,
                    "bytes": card.stat().st_size,
                    "sha256": card_sha,
                    "git_blob_sha1": card_blob,
                    "expected_git_blob_sha1": card_blob,
                    "counted_hours": 0.0,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        summary = self.write_json(
            root / f"{channel}_summary.json",
            {
                "status": "verified",
                "collection": "support_files",
                "repo_id": repo_id,
                "revision": revision,
                "credential_mode": "cached_token",
                "credential_value_recorded": False,
                "selected_source_paths": ["README.md"],
                "files": 1,
                "inventory_sha256": auditor.sha256_file(inventory),
                "manifest_sha256": auditor.sha256_file(manifest),
                "counted_hours": 0.0,
            },
        )
        listing = {
            "repo_id": repo_id,
            "revision": revision,
            "channel_configuration": channel,
            "repository_audio_files": len(audio_files),
            "repository_audio_bytes": audio_bytes,
            "claimed_nepali_hours": 235410.0,
            "claimed_all_language_hours": float(all_language_hours),
            "claimed_languages": 32,
            "claimed_sample_rate": 8000,
            "inventory_sha256": auditor.sha256_file(inventory),
            "retrieval_manifest_sha256": auditor.sha256_file(manifest),
            "source_card_sha256": card_sha,
            "source_card_git_blob_sha1": card_blob,
            "repository_scope": "samples_only",
            "full_payload_retrieval_status": "not_available_in_repository",
            "transcript_payload_status": "not_present_in_repository_inventory",
            "full_dataset_rights_status": "permission_required",
            "counted_hours": 0.0,
        }
        return listing, {
            "inventory": inventory,
            "manifest": manifest,
            "summary": summary,
            "card": card,
            "repository_bytes": repository_bytes,
            "audio_bytes": audio_bytes,
            "repository_files": len(files),
            "audio_files": len(audio_files),
        }

    def fixture(self, root: Path) -> tuple[dict, dict[str, Path]]:
        single_listing, single = self.listing_fixture(
            root, "single", self.single_repo, self.single_revision, 2467010
        )
        dual_listing, dual = self.listing_fixture(
            root, "dual", self.dual_repo, self.dual_revision, 2065026
        )
        discovery = root / "discovery.jsonl"
        discovery.write_text(
            "\n".join(
                json.dumps(
                    {
                        "repo_id": repo_id,
                        "revision": revision,
                        "repository_files": data["repository_files"],
                        "repository_bytes": data["repository_bytes"],
                        "declared_license": "cc-by-4.0",
                        "private": False,
                        "gated": "auto",
                        "counted_hours": 0.0,
                    }
                )
                for repo_id, revision, data in (
                    (self.single_repo, self.single_revision, single),
                    (self.dual_repo, self.dual_revision, dual),
                )
            )
            + "\n",
            encoding="utf-8",
        )
        triage = self.write_json(
            root / "triage.json",
            {
                "counted_hours": 0.0,
                "decisions": [
                    {
                        "repo_id": self.single_repo,
                        "revision": self.single_revision,
                        "declared_license": "cc-by-4.0",
                        "decision": "hold_gated_card_unavailable",
                    },
                    {
                        "repo_id": self.dual_repo,
                        "revision": self.dual_revision,
                        "declared_license": "cc-by-4.0",
                        "decision": "hold_gated_card_unavailable",
                    },
                ],
            },
        )
        dual_tree = f"https://huggingface.co/datasets/{self.dual_repo}/tree/{self.dual_revision}"
        dual_card = f"https://huggingface.co/datasets/{self.dual_repo}/blob/{self.dual_revision}/README.md"
        policy = self.write_json(
            root / "policy.json",
            {
                "sources": {
                    "infobay_call_center_full": {
                        "source_url": dual_tree,
                        "rights_evidence_url": dual_card,
                        "rights_status": "permission_required",
                        "license": None,
                        "policy_note": "The repositories contain samples only.",
                    }
                }
            },
        )
        acquisition = self.write_json(
            root / "acquisition.json",
            {
                "counted_hours": 0.0,
                "leads": [
                    {
                        "lead_id": "infobay_nepali_call_center_full",
                        "evidence_revisions": {
                            "single_channel": self.single_revision,
                            "dual_channel": self.dual_revision,
                        },
                        "repository_scope": "samples_only",
                        "full_dataset_rights_status": "permission_required",
                        "acquisition_status": "enterprise_license_and_manifest_required",
                        "combined_unique_claimed_hours": None,
                        "cross_listing_audio_identity_status": "unresolved",
                        "claimed_hours": 235410.0,
                        "claimed_nepali_hours_per_listing": 235410.0,
                        "sample_card_license": "CC-BY-4.0",
                        "source_card_sample_rate": 8000,
                        "candidate_hours": 0.0,
                        "vendor_diligence_requirements": [f"requirement {index}" for index in range(8)],
                    }
                ],
            },
        )
        paired = self.write_json(
            root / "paired.json",
            {
                "status": "verified_licensing_lead",
                "source_group": "infobay_nepali_call_center",
                "listing_claim_sum_hours": 470820.0,
                "combined_unique_claimed_hours": None,
                "cross_listing_audio_identity_status": "unresolved",
                "full_dataset_rights_status": "permission_required",
                "acquisition_status": "enterprise_license_and_manifest_required",
                "tts_suitability_status": "unresolved_high_risk",
                "candidate_hours": 0.0,
                "counted_hours": 0.0,
                "final_accepted_hours": 0.0,
                "listings": [single_listing, dual_listing],
            },
        )
        kwargs = {
            "discovery_path": discovery,
            "triage_path": triage,
            "source_policy_path": policy,
            "acquisition_queue_path": acquisition,
            "paired_card_audit_path": paired,
            "single_inventory_path": single["inventory"],
            "single_retrieval_summary_path": single["summary"],
            "single_retrieval_manifest_path": single["manifest"],
            "single_source_card_path": single["card"],
            "dual_inventory_path": dual["inventory"],
            "dual_retrieval_summary_path": dual["summary"],
            "dual_retrieval_manifest_path": dual["manifest"],
            "dual_source_card_path": dual["card"],
            "single_repo_id": self.single_repo,
            "single_revision": self.single_revision,
            "dual_repo_id": self.dual_repo,
            "dual_revision": self.dual_revision,
            "expected_license": "cc-by-4.0",
            "expected_single_repository_files": single["repository_files"],
            "expected_single_repository_bytes": single["repository_bytes"],
            "expected_single_audio_files": single["audio_files"],
            "expected_single_audio_bytes": single["audio_bytes"],
            "expected_dual_repository_files": dual["repository_files"],
            "expected_dual_repository_bytes": dual["repository_bytes"],
            "expected_dual_audio_files": dual["audio_files"],
            "expected_dual_audio_bytes": dual["audio_bytes"],
            "expected_nepali_hours": 235410.0,
            "expected_single_all_language_hours": 2467010.0,
            "expected_dual_all_language_hours": 2065026.0,
            "expected_languages": 32,
            "expected_sample_rate": 8000,
        }
        return kwargs, {
            "discovery": discovery,
            "triage": triage,
            "policy": policy,
            "acquisition": acquisition,
            "paired": paired,
            "single_inventory": single["inventory"],
            "single_manifest": single["manifest"],
            "single_card": single["card"],
        }

    def test_pair_is_authoritative_but_zero_hour(self):
        with tempfile.TemporaryDirectory() as temporary:
            result = auditor.audit(**self.fixture(Path(temporary))[0])
        self.assertEqual(result["status"], auditor.STATUS)
        self.assertEqual(len(result["members"]), 2)
        self.assertEqual(result["repository_sample_audio_files"], 9)
        self.assertIsNone(result["combined_unique_claimed_hours"])
        self.assertEqual(result["candidate_audio_hours"], 0.0)
        self.assertEqual(result["final_accepted_hours"], 0.0)

    def test_discovery_revision_drift_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            kwargs, _ = self.fixture(Path(temporary))
            kwargs["single_revision"] = "c" * 40
            with self.assertRaisesRegex(ValueError, "single discovery revision"):
                auditor.audit(**kwargs)

    def test_duplicate_audio_lfs_hash_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            kwargs, paths = self.fixture(Path(temporary))
            self.mutate(
                paths["single_inventory"],
                lambda value: (
                    value["audio_files"][1].update(lfs_sha256=value["audio_files"][0]["lfs_sha256"]),
                    next(
                        row for row in value["files"] if row["path"] == value["audio_files"][1]["path"]
                    ).update(lfs_sha256=value["audio_files"][0]["lfs_sha256"]),
                ),
            )
            with self.assertRaisesRegex(ValueError, "LFS hashes are not unique"):
                auditor.audit(**kwargs)

    def test_retrieval_manifest_hash_drift_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            kwargs, paths = self.fixture(Path(temporary))
            paths["single_manifest"].write_text("{}\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "README retrieval row"):
                auditor.audit(**kwargs)

    def test_source_card_tamper_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            kwargs, paths = self.fixture(Path(temporary))
            paths["single_card"].write_text("changed\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "byte count|Git blob|SHA-256"):
                auditor.audit(**kwargs)

    def test_triage_drift_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            kwargs, paths = self.fixture(Path(temporary))
            self.mutate(
                paths["triage"],
                lambda value: value["decisions"][0].update(decision="promote"),
            )
            with self.assertRaisesRegex(ValueError, "triage decision"):
                auditor.audit(**kwargs)

    def test_policy_rights_drift_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            kwargs, paths = self.fixture(Path(temporary))
            self.mutate(
                paths["policy"],
                lambda value: value["sources"]["infobay_call_center_full"].update(
                    rights_status="redistributable"
                ),
            )
            with self.assertRaisesRegex(ValueError, "rights or license status"):
                auditor.audit(**kwargs)

    def test_acquisition_revision_drift_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            kwargs, paths = self.fixture(Path(temporary))
            self.mutate(
                paths["acquisition"],
                lambda value: value["leads"][0]["evidence_revisions"].update(
                    single_channel="d" * 40
                ),
            )
            with self.assertRaisesRegex(ValueError, "acquisition queue InfoBay revisions"):
                auditor.audit(**kwargs)

    def test_unique_claim_promotion_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            kwargs, paths = self.fixture(Path(temporary))
            self.mutate(
                paths["paired"],
                lambda value: value.update(combined_unique_claimed_hours=235410.0),
            )
            with self.assertRaisesRegex(ValueError, "improperly assigns unique"):
                auditor.audit(**kwargs)

    def test_paired_listing_evidence_drift_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            kwargs, paths = self.fixture(Path(temporary))
            self.mutate(
                paths["paired"],
                lambda value: value["listings"][0].update(repository_audio_files=4),
            )
            with self.assertRaisesRegex(ValueError, "listing evidence mismatch"):
                auditor.audit(**kwargs)


if __name__ == "__main__":
    unittest.main()
