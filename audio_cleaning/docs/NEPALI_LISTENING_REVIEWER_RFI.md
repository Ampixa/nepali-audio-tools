# Nepali Listening Reviewer Staffing RFI

Status: draft for owner, legal, security, and procurement review. Not sent. This
document does not authorize audio access, personal-data collection, staffing,
contracting, or payment.

## Request

Provide a no-audio-first capability and pricing proposal for human listening
review of private Nepali (`ne-NP`) clean-TTS candidates. The initial operational
stage is 20 playback hours. Later stages are conditional on measured review
throughput, adjudication demand, acceptance yield, access-control performance,
and owner approval.

The current machine-audited minimum is one complete human pass per proposed
final row. Therefore 10,000 final-accepted audio hours require at least 10,000
normal-speed playback hours before replays, rejected material, quality-control
duplicates, adjudication, or any future second-pass requirement. Those reserves
are unmeasured and must be reported separately.

## Capability response

Return organization-level information only. Do not send reviewer names, identity
documents, contact details, audio, transcripts, credentials, signed agreements,
or other personal or confidential material in the initial response.

The proposal must state:

- legal entity, operating jurisdictions, subcontractors, and reviewer-management
  model;
- available Nepali-proficient reviewer count and evidence-validation method;
- supported dialect and code-switch coverage;
- sustainable normal-speed playback hours per reviewer per week;
- aggregate capacity for 20, 400, 1,500, 3,000, 5,000, 7,500, and 10,000
  playback-hour stages;
- proposed sampling, blind-repeat, escalation, and adjudication controls, with
  their additional playback-hour cost shown separately;
- pricing per completed playback hour, platform, management, security, quality
  control, adjudication, and rework;
- secure review location, device, network, logging, access-revocation, incident,
  retention, and deletion controls;
- whether independent reviewer assignment can be guaranteed if the protocol is
  revised to require multiple passes;
- earliest pilot start, staffing ramp schedule, and dependencies.

Do not claim that machine classification, waveform inspection, transcript-only
review, accelerated playback, partial playback, or unlabeled quality-control
samples satisfy human listening requirements.

## Review contract

Every review must use a stable pseudonymous reviewer ID and the pinned
`nepali_clean_tts_listening_v1` protocol. The current protocol SHA-256 is:

```text
bac193c8e4a91a7b4e345101537d32ef353cd73fd5ca93656d15dc3446eb8bb7
```

For each assigned segment, the delivered export must preserve the source row and
order and include explicit known labels, full-playback confirmation, reviewer
pseudonym, and a timezone-aware review timestamp. The hash-pinned assignment
sheet supplies the protocol version and hash for every row. Blank, `review`,
unknown, inferred, or machine-prefilled labels fail. If TTS suitability is
collected for any row in an export, it must be collected for every row.

The review operator must receive an exact assignment-summary SHA-256 and the
matching `queryable_listening_review_ui_registry_v2` file and SHA-256. Registry
v2 must record a maximum of 20 assigned playback hours for the first pilot and
an actual assigned workload no greater than that ceiling. Before release, the
exact assignment and registry summary must pass
`audit_queryable_listening_review_handoff.py` under the same 20-hour ceiling.
The passing audit does not itself authorize release. Returned shards are accepted
only under the filenames registered for that reviewer.
Partial returns may be measured only by
`run_queryable_listening_review_progress_cycle.py` using that same exact
handoff-audit hash and its registered shard boundaries. The runner must produce
each successive immutable progress snapshot, validate it against its immediate
predecessor, register all snapshots and adjacent continuity receipts in one
gap-free hash-pinned history manifest, and pass the independent chain audit.
Full returns must pass
`build_queryable_listening_review_export_registry.py` under the identical
contract, then
`assemble_queryable_listening_reviews.py`, and finally
`audit_queryable_listening_reviews.py` before any row can be promoted. The
legacy one-file converter is not the production assignment path. Reviewer
staffing and completed review workload still count zero corpus hours; only rows
satisfying every final-acceptance gate count.

## Access and privacy

No audio is released during capability review. Before a 20-hour pilot, require
approved confidentiality, data-processing, storage-location, subcontractor,
retention, deletion, breach-notification, and least-privilege access terms.

Repository and queryable-corpus records may contain pseudonymous reviewer IDs and
non-sensitive evidence references only. Reviewer identity, payment, employment,
contact, signed agreement, and access credential records remain in an approved
access-controlled system and are not copied into manifests or checkpoints.

## Staged decision gates

1. Review the no-audio capability response and security posture.
2. Approve legal, privacy, procurement, and access terms.
3. Assign at most 20 playback hours under matching immutable assignment-summary
   and review-UI-registry hashes; verify the registry's enforced ceiling and
   actual assigned workload with a passing independent handoff audit before
   release.
4. Audit export completeness, provenance, label consistency, throughput,
   disagreement, replay, adjudication, incident, and deletion evidence.
5. Re-estimate reserve hours and cost before any 400-hour assignment.
6. Require a new owner approval at every later milestone.

No stage is automatic. A proposal, contract, assigned pack, or completed review
does not establish final acceptance by itself.
