# Queryable Corpus Publisher

## Purpose

`audio_cleaning/scripts/publish_queryable_corpus.py` is the canonical path for
publishing contract-aware segment and speaker indexes. It starts from pinned
v6 inputs, preserves their payload, applies validated enrichments or additions,
and writes new artifacts atomically. It never overwrites v6 by default.
The active publisher remains `queryable_corpus_publisher_v3`; new promotions use
`contract_version=queryable_v2`.

Existing v6 rows may have stale `audio_available`, `audio_ref`, or quality
fields. Enrichment records therefore use `audio_resolved_available`,
`audio_resolved_ref`, `quality_cleanliness`, `quality_snr_proxy_db`, and
`quality_music_score`. These contract fields can point to audited external
evidence without rewriting the frozen legacy payload.

Only rows with `acceptance_status=final_accepted` count toward the active
10,000-hour program target. The speaker index separately records
`final_accepted_hours` and
`final_accepted_segments`; its existing total-hour fields remain unchanged.
Publisher summaries report strict and all-corpus speaker depth at 10, 20, and
50 hours.

## Pinned v6 inputs

| Artifact | SHA256 |
| --- | --- |
| `unified_queryable_v6.parquet` | `e6898ee511c77066a840d4d0e48842d89c53083b8a908e1480792fa6757e434c` |
| `unified_speaker_index_v6.parquet` | `9701e7e6cc2e2a465ace338cc58172ba59d1059b4b6ed1b3083078cf3d0a190f` |
| active `queryable_source_policy_v7.json` | `d995590cc2c1c8f675a074927d8a3471f1ec3b8cf54a6be9fd6a6e505dd4822b` |
| historical `queryable_source_policy_v6.json` | `e3f875f76463ddc2a8b96847c8a1582dbd37cba410473d041c4711083479a77f` |
| historical `queryable_source_policy_v5.json` | `dd718ada83ba14cbcc1ea7643c1522c9d1ae1521387708d9cd155f1fb2e628c6` |
| historical `queryable_source_policy_v4.json` | `3d02c74c88cfa412200de2203bb9423820f06d00e7fea4a70ea779174b2e392a` |
| historical `queryable_source_policy_v3.json` | `c6294f7563b89ef00fc897e881e77a14d8603c20f878899378577e9fc97b6072` |
| `queryable_source_policy_v2.json` | `3cb74d61fa647b0e6492460756878a58b3180379a53735301c2e90e269d5fc1a` |
| reproduction `queryable_source_policy_v1.json` | `7dd51a5db45068718fae014625ce61f84baee66fb21b9d2620971204a559bd41` |
| active listening protocol v1 | `bac193c8e4a91a7b4e345101537d32ef353cd73fd5ca93656d15dc3446eb8bb7` |

## Inputs

- `--enrichment`: JSONL or Parquet rows keyed by an ID already in the pinned
  base. An enrichment must supply the full queryable contract and cannot change
  any frozen v6 field.
- `--addition`: JSONL or Parquet rows with a new unique ID, the original segment
  fields, and the full queryable contract.
- `--reference-audio-fingerprints`: optional JSONL or line-oriented ledgers used
  to reject final audio already accepted elsewhere.

Enrichments and additions must agree with the source policy. Final rows require
available clean-TTS audio, a complete quality contract, a unique fingerprint,
and `redistributable` or `research_only` rights with license evidence.
`permission_required` and `unknown_do_not_train` rows cannot become final.
The v2 contract also requires an explicit retrieval ID, positive sample rate and
channel count for resolved audio, and `review_status=human_pass` for every
`final_accepted` row. Legacy v6 rows receive null retrieval/channel evidence and
`review_status=not_reviewed`, so they remain contract-incomplete.
Publication also fails if any final row references a speaker absent from the
speaker index; accepted speaker-depth totals cannot silently omit final audio.

## Remote run

Run full publication on a checked remote worker, not on the orchestration Mac:

```bash
nice -n 10 python3 publish_queryable_corpus.py \
  --base-segments input/unified_queryable_v6.parquet \
  --base-segments-sha256 e6898ee511c77066a840d4d0e48842d89c53083b8a908e1480792fa6757e434c \
  --base-speakers input/unified_speaker_index_v6.parquet \
  --base-speakers-sha256 9701e7e6cc2e2a465ace338cc58172ba59d1059b4b6ed1b3083078cf3d0a190f \
  --source-policy queryable_source_policy_v7.json \
  --out-segments output/unified_queryable_contract_v6.parquet \
  --out-speakers output/unified_speaker_index_contract_v6.parquet \
  --summary output/publish_summary.json
```

Add `--enrichment PATH`, `--addition PATH`, and fingerprint ledgers as needed.
Review the summary and verify output hashes before moving any candidate.

Independently audit each output package on the remote worker before counting it:

```bash
nice -n 10 python3 audit_queryable_corpus_contract.py \
  --segments output/unified_queryable_contract_v6.parquet \
  --segments-sha256 <published-segment-sha256> \
  --speakers output/unified_speaker_index_contract_v6.parquet \
  --speakers-sha256 <published-speaker-sha256> \
  --source-policy queryable_source_policy_v7.json \
  --reference-audio-fingerprints prior_accepted_fingerprints.jsonl \
  --output output/contract_audit.json
```

The auditor reads Parquet in bounded batches and reconciles final rows against
the speaker index. Repeat `--reference-audio-fingerprints` for every prior
accepted milestone ledger; cross-milestone duplicates fail the audit. A passed
contract audit is required but is not sufficient by itself: physical
audio-object, listening-review, and benchmark evidence remain separate
completion gates.

Run the accepted-audio packaging chain through the source-pinned driver from the
repository root. It checks the remote worker's memory floor before reading any
input, verifies the exact runner and component sources, owns an exclusive output
lock, and removes a partial output tree after any failed stage:

```bash
nice -n 10 python3 audio_cleaning/scripts/run_queryable_audio_packaging.py \
  --segments output/unified_queryable_contract_v6.parquet \
  --segments-sha256 <published-segment-sha256> \
  --quality-ledger output/audio_quality_contract.jsonl \
  --quality-ledger-sha256 <quality-ledger-sha256> \
  --source-root /remote/source/audio \
  --source-pins audio_cleaning/sources/queryable_audio_packaging_runner_source_pins_v1.json \
  --source-pins-sha256 abb10cd03d421198d3b58de346876c1df525a6278562d1718ca5cc8b3b146e25 \
  --output-root staging/queryable_audio_packaging_v1
```

The output root must not already exist. A complete run emits `source_map/`,
`staged_package/`, `object_ledger/`, the independent object and packaging-chain
audits, and a final `summary.json` that rehashes every artifact and executable
source. This remains zero-hour packaging evidence. Listening review and a v4
aggregate counting receipt are still required. The individual stages below
define and expose the same chain for audit and diagnosis.

First derive the stager source map from the published final rows and the pinned
`tts_final_quality_v1` contract ledger. The metadata-only builder requires one
quality-pass row for every final segment ID, reconciles sample rate and channel
count, requires canonical absolute resolved paths beneath `--source-root`, and
copies the ledger's verified encoded-object SHA-256 and byte count:

```bash
nice -n 10 python3 build_queryable_audio_source_map.py \
  --segments output/unified_queryable_contract_v6.parquet \
  --segments-sha256 <published-segment-sha256> \
  --quality-ledger output/audio_quality_contract.jsonl \
  --quality-ledger-sha256 <quality-ledger-sha256> \
  --source-root /remote/source/audio \
  --output-source-map staging/final_audio_source_map.jsonl \
  --output-summary staging/final_audio_source_map.summary.json
```

Source-map construction reads no audio and counts zero hours. Production-scale
construction still belongs on the remote data volume because its SQLite index
may cover millions of quality rows. The generated JSONL contains exactly one
row per final reference and these four fields:

- `audio_resolved_ref`: the unique final-row reference from the published
  segment index.
- `source_path`: a canonical safe relative path beneath `--source-root`.
- `source_sha256`: the lowercase SHA-256 established by prior source-object
  evidence.
- `size_bytes`: the expected nonnegative encoded-object size as a JSON integer.

The source map must cover final references exactly and may not include non-final
references. Shared source paths require identical hash and size claims.

Then stage final encoded objects on the remote worker. The stager rejects
symlinks and unsupported audio suffixes, streams and hashes each source without
decoding it, and publishes one content-addressed package only after every source
and input pin passes:

```bash
nice -n 10 python3 stage_queryable_audio_objects.py \
  --segments output/unified_queryable_contract_v6.parquet \
  --segments-sha256 <published-segment-sha256> \
  --source-map staging/final_audio_source_map.jsonl \
  --source-map-sha256 <source-map-sha256> \
  --source-root /remote/source/audio \
  --output-package staging/accepted_audio_package
```

The package contains `audio/`, `final_audio_object_map.jsonl`, and
`summary.json`. Staging is copy-only packaging evidence and counts zero hours.
Do not run production staging on the orchestration Mac.

Build the accepted-object ledger from that dedicated staged package. The
hash-pinned object map has exactly one four-field mapping per final reference:

- `audio_resolved_ref`: the unique final-row reference from the published
  segment index.
- `object_path`: a canonical safe relative path beneath `--audio-root`.
- `object_sha256`: the lowercase SHA-256 expected from prior source-object
  evidence.
- `size_bytes`: the expected nonnegative encoded-object size as a JSON integer.

Every final reference must occur once, non-final references are prohibited, and
the audio root must contain exactly the mapped regular files. Multiple final
references may map to one shared object only when their expected hash and size
claims agree. The builder uses a disk-backed SQLite index, streams Parquet
batches and JSONL, verifies each unique object against the prior claims, rejects
symlinks and changed inputs, and publishes immutable ledger and summary outputs.
Run full construction only on the checked remote worker:

```bash
nice -n 10 python3 build_queryable_audio_object_ledger.py \
  --segments output/unified_queryable_contract_v6.parquet \
  --segments-sha256 <published-segment-sha256> \
  --object-map staging/accepted_audio_package/final_audio_object_map.jsonl \
  --object-map-sha256 <object-map-sha256> \
  --audio-root staging/accepted_audio_package/audio \
  --output-ledger output/accepted_audio_objects.jsonl \
  --output-summary output/accepted_audio_objects.summary.json
```

Construction is packaging evidence and counts zero hours. Final packages also
require the independent accepted-object ledger audit:

```bash
nice -n 10 python3 audit_queryable_audio_objects.py \
  --segments output/unified_queryable_contract_v6.parquet \
  --segments-sha256 <published-segment-sha256> \
  --object-ledger output/accepted_audio_objects.jsonl \
  --object-ledger-sha256 <object-ledger-sha256> \
  --audio-root staging/accepted_audio_package/audio \
  --output output/audio_object_audit.json
```

Each JSONL ledger row must contain `audio_resolved_ref`, `retrieval_id`,
`audio_fingerprint`, `object_path`, `object_sha256`, `size_bytes`, `sample_rate`,
and `channels`. SHA-256 values must use canonical lowercase hexadecimal;
`size_bytes`, `sample_rate`, and `channels` must be exact JSON integers, not
booleans or floating-point values. The audit hashes every unique object, rejects
missing and orphan references, rejects unledgered files, and reconciles row
metadata. Shared container objects are allowed when all ledger claims for that
object agree.

Cross-bind the full packaging lineage after the object audit. This auditor is
metadata-only: it rehashes every manifest, summary, report, and producer source,
but relies on the passed object audit for the already-completed payload hashes:

```bash
nice -n 10 python3 audit_queryable_audio_packaging_chain.py \
  --segments output/unified_queryable_contract_v6.parquet \
  --segments-sha256 <published-segment-sha256> \
  --quality-ledger output/audio_quality_contract.jsonl \
  --quality-ledger-sha256 <quality-ledger-sha256> \
  --source-map-summary staging/final_audio_source_map.summary.json \
  --source-map-summary-sha256 <source-map-summary-sha256> \
  --source-map staging/final_audio_source_map.jsonl \
  --source-map-sha256 <source-map-sha256> \
  --stager-summary staging/accepted_audio_package/summary.json \
  --stager-summary-sha256 <stager-summary-sha256> \
  --object-map staging/accepted_audio_package/final_audio_object_map.jsonl \
  --object-map-sha256 <object-map-sha256> \
  --object-ledger-summary output/accepted_audio_objects.summary.json \
  --object-ledger-summary-sha256 <object-ledger-summary-sha256> \
  --object-ledger output/accepted_audio_objects.jsonl \
  --object-ledger-sha256 <object-ledger-sha256> \
  --object-audit output/audio_object_audit.json \
  --object-audit-sha256 <object-audit-sha256> \
  --source-map-builder-source audio_cleaning/scripts/build_queryable_audio_source_map.py \
  --source-map-builder-source-sha256 <source-map-builder-source-sha256> \
  --stager-source audio_cleaning/scripts/stage_queryable_audio_objects.py \
  --stager-source-sha256 <stager-source-sha256> \
  --object-ledger-builder-source audio_cleaning/scripts/build_queryable_audio_object_ledger.py \
  --object-ledger-builder-source-sha256 <object-ledger-builder-source-sha256> \
  --object-auditor-source audio_cleaning/scripts/audit_queryable_audio_objects.py \
  --object-auditor-source-sha256 <object-auditor-source-sha256> \
  --output output/audio_packaging_chain_audit.json
```

The report requires exact path and hash continuity from the final segment index
and quality ledger through the source map, staged object map, immutable object
ledger, and full-hash object audit. It also reconciles row, unique-object, and
encoded-byte totals across all stages. This is zero-hour provenance evidence;
the v4 aggregate receipt must consume this exact report before any production
hours may be counted.

Build the full listening workload from the completed packaging summary. The
roster is a hash-pinned JSON object containing only stable pseudonymous IDs and
active flags:

```json
{
  "version": "queryable_listening_reviewer_roster_v1",
  "reviewers": [
    {"reviewer_id": "reviewer-01", "active": true},
    {"reviewer_id": "reviewer-02", "active": true}
  ]
}
```

Run assignment construction on the checked remote worker:

```bash
nice -n 10 python3 audio_cleaning/scripts/build_queryable_listening_assignments.py \
  --packaging-summary staging/queryable_audio_packaging_v1/summary.json \
  --packaging-summary-sha256 <sha256> \
  --reviewer-roster input/queryable_listening_reviewer_roster_v1.json \
  --reviewer-roster-sha256 <sha256> \
  --review-protocol audio_cleaning/sources/queryable_listening_review_protocol_v1.json \
  --review-protocol-sha256 <sha256> \
  --source-pins audio_cleaning/sources/queryable_listening_assignment_builder_source_pins_v1.json \
  --source-pins-sha256 5b773a79874347965fc43a7588f6b383603c8c22297a04252d57ff346b10ef57 \
  --minimum-passes 2 \
  --output-root output/queryable_listening_assignments_v1
```

The builder rehashes the complete packaging summary evidence, indexes the
accepted-object ledger and final segment index on disk, and assigns a distinct
active reviewer for every required pass using deterministic hash ranking. It
copies and decodes no audio. The immutable output contains `assignments.jsonl`,
one converter-compatible source TSV per reviewer under `reviewer_sheets/`, and
a source-bound summary. Assignment construction remains zero-hour operational
evidence; only completed reviews passing the listening audit can count.

Build one source-bound local review UI per assigned reviewer on the checked
remote worker, where the staged absolute audio paths resolve:

```bash
nice -n 10 python3 audio_cleaning/scripts/build_queryable_listening_review_ui.py \
  --assignment-summary output/queryable_listening_assignments_v1/summary.json \
  --assignment-summary-sha256 <sha256> \
  --reviewer-id reviewer-01 \
  --source-pins audio_cleaning/sources/queryable_listening_review_ui_builder_source_pins_v1.json \
  --source-pins-sha256 7a8ca57aeb5e27b90f9e63c74d947595251315e63efe8c14025023b84be9ee75 \
  --maximum-rows-per-shard 500 \
  --maximum-audio-hours-per-shard 1 \
  --output-root output/queryable_listening_review_uis_v1/reviewer-01
```

The builder rehashes the complete assignment evidence chain, selected reviewer
sheet, protocol, and three-source executable registry. It copies and decodes no
audio. It greedily preserves global review order while creating bounded
`review-00001.html`, `review-00002.html`, ... tools. Each shard locks labels
until the whole clip finishes at normal speed, revokes confirmation and its
timestamp after seeking or rate changes, and blocks export until all three
decisions are final. The matching downloads are named
`<reviewer_id>.part-00001.jsonl`, `<reviewer_id>.part-00002.jsonl`, ...; every
row carries the global review index, assigned reviewer ID, and its own
timezone-aware decision time. Construction and browser state remain zero-hour
operational evidence.

After building one directory for every assigned reviewer, seal the exact
assignment-bound handoff set:

```bash
nice -n 10 python3 audio_cleaning/scripts/build_queryable_listening_review_ui_registry.py \
  --assignment-summary output/queryable_listening_assignments_v1/summary.json \
  --assignment-summary-sha256 <sha256> \
  --review-ui-root output/queryable_listening_review_uis_v1 \
  --source-pins audio_cleaning/sources/queryable_listening_review_ui_registry_builder_source_pins_v1.json \
  --source-pins-sha256 553c74dc2587cb11ffc162bce8b15778d2b5489384c69acd216385b9bdf9efa1 \
  --maximum-assigned-audio-hours 20 \
  --output-root output/queryable_listening_review_ui_registry_v2
```

The registry builder derives the required nonempty reviewer set from the fully
rehash-verified assignment, rejects missing or extra reviewer directories and
files, validates every UI summary, shard boundary, assigned-hour claim, HTML
hash, and expected export filename, and publishes one deterministic
`review_ui_registry.json` transactionally. Empty reviewer sheets require no UI
directory. Registry v2 records the approved playback-hour ceiling and exact
assigned workload and fails closed when the workload exceeds that ceiling. Use
`20` only for the first approved pilot; every later stage requires its own
approved limit. The registry and its SHA-256 are the immutable review-pack
identity used for staffing handoff; they count zero corpus hours and do not
attest that review occurred.

Independently audit the completed registry immediately before any authorized
review release:

```bash
nice -n 10 python3 audio_cleaning/scripts/audit_queryable_listening_review_handoff.py \
  --assignment-summary output/queryable_listening_assignments_v1/summary.json \
  --assignment-summary-sha256 <sha256> \
  --review-ui-registry-summary output/queryable_listening_review_ui_registry_v2/summary.json \
  --review-ui-registry-summary-sha256 <sha256> \
  --expected-maximum-assigned-audio-hours 20 \
  --source-pins audio_cleaning/sources/queryable_listening_review_handoff_auditor_source_pins_v1.json \
  --source-pins-sha256 d41281b5b78137b0385cd5c531cd6e7c69c8025a6e93f092ad8136c57935eefa \
  --output output/queryable_listening_review_handoff_audit.json
```

The independent auditor does not call registry-builder validation code. It
rehashes the assignment ledger and nested evidence, parses every reviewer sheet,
cross-binds protocol and source identities, verifies registry and UI summaries,
reconciles contiguous shard ranges and aggregate workload, checks exact directory
coverage, rehashes every HTML shard again at close, and atomically publishes a
zero-hour report. A passing report establishes integrity and cap compliance only;
owner approval is still required before releasing audio or access.

Audit any subset of returned shard exports on the checked remote worker without
weakening the full-coverage seal:

```bash
nice -n 10 python3 audio_cleaning/scripts/audit_queryable_listening_review_progress.py \
  --assignment-summary output/queryable_listening_assignments_v1/summary.json \
  --assignment-summary-sha256 <sha256> \
  --review-handoff-audit output/queryable_listening_review_handoff_audit.json \
  --review-handoff-audit-sha256 <sha256> \
  --export-root input/completed_queryable_review_exports \
  --source-pins audio_cleaning/sources/queryable_listening_review_progress_auditor_source_pins_v1.json \
  --source-pins-sha256 82a09be405a153e9719e4f9e1f86295153cca22d3cb24125b545efe7e1bb2c54 \
  --output output/queryable_listening_review_progress.json
```

The progress auditor accepts an empty directory or any subset of the exact
handoff-registered shard files, including out-of-order returns. It independently
rehashes the passing handoff audit and its UI registry, builds a disk-backed
index of every hash-pinned reviewer sheet, and requires each submitted
filename, row count, and review-index interval to match the registered shard.
It then validates every row's assignment, reviewer, playback, labels, and
timezone-aware timestamp and reports completed assigned-audio hours per
reviewer. Recombined, renamed, overlapping, or unregistered shards fail closed.
Completed assigned-audio hours measure human workload only; the report always
has zero counted and final-accepted hours.

Compare each new immutable progress report with the preceding report on the
checked remote worker:

```bash
nice -n 10 python3 audio_cleaning/scripts/audit_queryable_listening_review_progress_continuity.py \
  --before-progress output/progress/queryable_listening_review_progress_0001.json \
  --before-progress-sha256 <sha256> \
  --after-progress output/progress/queryable_listening_review_progress_0002.json \
  --after-progress-sha256 <sha256> \
  --source-pins audio_cleaning/sources/queryable_listening_review_progress_continuity_auditor_source_pins_v1.json \
  --source-pins-sha256 9ee11c893f05baecc68913d189ec1c8b3e8446bcc2c0054c117c181b1422e8e7 \
  --output output/progress/queryable_listening_review_progress_continuity_0001_0002.json
```

The continuity auditor requires chronological reports under one unchanged
assignment, handoff, UI registry, and executable-source identity. Previously
submitted shard records and bytes must remain present and identical; global and
per-reviewer rows, assigned-audio workload, part sets, completion, and sealer
readiness may only advance. A no-progress interval is valid. The continuity
report is transactional and always counts zero corpus hours.

Keep immutable progress and continuity files in one otherwise empty history
directory using contiguous names: `progress-000001.json`,
`continuity-000001-000002.json`, `progress-000002.json`, and so on. Pin every
file by building the manifest on the checked remote worker:

```bash
nice -n 10 python3 audio_cleaning/scripts/build_queryable_listening_review_progress_chain_manifest.py \
  --history-root output/progress/history \
  --source-pins audio_cleaning/sources/queryable_listening_review_progress_chain_manifest_builder_source_pins_v1.json \
  --source-pins-sha256 5ba0b2a628d6db24e57f80d6394af26f6c9aeeda88a236cea090623d71ad63a1 \
  --output-root output/progress/chain-manifest-build
```

The builder accepts exactly the contiguous progress files and adjacent
continuity filenames, fully validates every report and receipt against its
nine-source registry, cross-binds each predecessor and successor, and rehashes
all nested evidence before publishing `chain_manifest.json` and `summary.json`
as one immutable directory. The manifest bytes depend only on the registered
history, so rebuilding into another output root produces the same manifest.
The summary counts zero corpus hours.

Audit the complete registered history on the checked remote worker:

```bash
nice -n 10 python3 audio_cleaning/scripts/audit_queryable_listening_review_progress_chain.py \
  --history-root output/progress/history \
  --chain-manifest output/progress/chain-manifest-build/chain_manifest.json \
  --chain-manifest-sha256 <sha256> \
  --source-pins audio_cleaning/sources/queryable_listening_review_progress_chain_auditor_source_pins_v1.json \
  --source-pins-sha256 43cf5c2d65be6c75fe2392448c294d3f39b3588dca1538105c31a70d0dd0cf96 \
  --output output/progress/chain-audit.json
```

The chain auditor rejects numbering gaps, extra or fork files, wrong
predecessors, rewritten receipt claims, report rollback, changed source
identity, and output inside the history directory. It independently replays
every adjacent monotonic comparison and atomically reports the latest sealer
readiness while keeping all corpus-hour counters at zero.

For routine week-scale operation, run the four steps above through one locked
cycle on the checked remote worker. Create the history directory before the
first cycle and choose a new output root for every sequence:

```bash
mkdir -p output/progress/history
nice -n 10 python3 audio_cleaning/scripts/run_queryable_listening_review_progress_cycle.py \
  --assignment-summary output/review_assignments/summary.json \
  --assignment-summary-sha256 <sha256> \
  --review-handoff-audit output/review_handoff_audit.json \
  --review-handoff-audit-sha256 <sha256> \
  --export-root input/partial_queryable_review_exports \
  --history-root output/progress/history \
  --progress-source-pins audio_cleaning/sources/queryable_listening_review_progress_auditor_source_pins_v1.json \
  --progress-source-pins-sha256 82a09be405a153e9719e4f9e1f86295153cca22d3cb24125b545efe7e1bb2c54 \
  --continuity-source-pins audio_cleaning/sources/queryable_listening_review_progress_continuity_auditor_source_pins_v1.json \
  --continuity-source-pins-sha256 9ee11c893f05baecc68913d189ec1c8b3e8446bcc2c0054c117c181b1422e8e7 \
  --manifest-builder-source-pins audio_cleaning/sources/queryable_listening_review_progress_chain_manifest_builder_source_pins_v1.json \
  --manifest-builder-source-pins-sha256 5ba0b2a628d6db24e57f80d6394af26f6c9aeeda88a236cea090623d71ad63a1 \
  --chain-auditor-source-pins audio_cleaning/sources/queryable_listening_review_progress_chain_auditor_source_pins_v1.json \
  --chain-auditor-source-pins-sha256 43cf5c2d65be6c75fe2392448c294d3f39b3588dca1538105c31a70d0dd0cf96 \
  --runner-source-pins audio_cleaning/sources/queryable_listening_review_progress_cycle_runner_source_pins_v1.json \
  --runner-source-pins-sha256 d24942322bcc51192ac30da0fbb6516637363b869970868903ac0fd2967e9758 \
  --output-root output/progress/cycle-000001
```

For a noninitial cycle, the runner first rebuilds and independently audits the
entire existing chain under a sibling lock. It then writes only the next
progress report and continuity link, rebuilds the manifest, runs the final
chain audit, rehashes prior history, and writes `cycle_summary.json` last. A
caught failure removes only artifacts owned by that cycle and restores the
prior history shape. Treat an abandoned lock or an output directory without
the completion marker as an incident requiring inspection; do not delete it
blindly. Every cycle remains zero-hour evidence.

If a cycle lock remains or an output root lacks its completion marker, capture
a read-only classification on the same checked worker before considering any
operator action:

```bash
nice -n 10 python3 audio_cleaning/scripts/audit_queryable_listening_review_progress_cycle_recovery.py \
  --history-root output/progress/history \
  --cycle-output-root output/progress/cycle-000001 \
  --runner-source-pins audio_cleaning/sources/queryable_listening_review_progress_cycle_runner_source_pins_v1.json \
  --runner-source-pins-sha256 d24942322bcc51192ac30da0fbb6516637363b869970868903ac0fd2967e9758 \
  --source-pins audio_cleaning/sources/queryable_listening_review_progress_cycle_recovery_auditor_source_pins_v1.json \
  --source-pins-sha256 043c2914f46ea12ed64d0d74a59d2354b9d97735272b99858b51a9ab3a043dd6 \
  --output output/progress/cycle-000001.recovery-audit.json
```

The recovery auditor inventories and rehashes the history, lock, and cycle
output without changing them. Same-host live PIDs remain active; dead owners,
orphan outputs, terminal progress reports without continuity, invalid markers,
legacy locks, and cross-host ownership receive separate fail-closed states.
Every report sets both automatic recovery and automatic deletion to false.
Preserve the report. Before planning a state change, build a draft decision
whose state and paths are derived from the hash-pinned recovery audit:

```bash
nice -n 10 python3 audio_cleaning/scripts/build_queryable_listening_review_progress_cycle_recovery_decision.py \
  --decision-id recovery-decision-cycle-000001-stale-lock \
  --recovery-audit /srv/nepali/output/progress/cycle-000001.recovery-audit.json \
  --recovery-audit-sha256 <sha256> \
  --source-pins audio_cleaning/sources/queryable_listening_review_progress_cycle_recovery_decision_builder_source_pins_v1.json \
  --source-pins-sha256 fa1671bf249bf5ec6238a6253c91ff14f7f82249460ec066c20f3b82ecf5c0ba \
  --output output/progress/cycle-000001.recovery-decision.json
```

For a `stale_lock_incomplete_cycle` report, the builder emits this complete
draft shape:

```json
{
  "version": "queryable_listening_review_progress_cycle_recovery_decision_v1",
  "decision_id": "recovery-decision-cycle-000001-stale-lock",
  "created_at": "2026-07-22T15:00:00+00:00",
  "recovery_audit": {
    "path": "/srv/nepali/output/progress/cycle-000001.recovery-audit.json",
    "sha256": "<sha256>"
  },
  "recovery_state": "stale_lock_incomplete_cycle",
  "decision_class": "request_manual_recovery_plan",
  "decision_status": "draft_not_approved",
  "owner_role": "review_operations_owner",
  "review": null,
  "scope": {
    "history_root": "/srv/nepali/output/progress/history",
    "cycle_output_root": "/srv/nepali/output/progress/cycle-000001",
    "cycle_lock": "/srv/nepali/output/progress/.history.progress-cycle.lock"
  },
  "required_preconditions": [
    "explicit_execution_authorization_in_separate_record",
    "fresh_recovery_audit_immediately_before_action",
    "incident_evidence_preserved"
  ],
  "prohibited_actions": [
    "automatic_deletion",
    "automatic_recovery",
    "unlogged_mutation"
  ],
  "mutation_authorized": false,
  "automatic_recovery_authorized": false,
  "automatic_deletion_authorized": false,
  "counted_hours": 0.0,
  "final_accepted_hours": 0.0
}
```

Audit it on the same checked worker while the assessed paths are unchanged:

```bash
nice -n 10 python3 audio_cleaning/scripts/audit_queryable_listening_review_progress_cycle_recovery_decision.py \
  --decision output/progress/cycle-000001.recovery-decision.json \
  --recovery-audit /srv/nepali/output/progress/cycle-000001.recovery-audit.json \
  --recovery-audit-sha256 <sha256> \
  --source-pins audio_cleaning/sources/queryable_listening_review_progress_cycle_recovery_decision_auditor_source_pins_v1.json \
  --source-pins-sha256 87834ecb08ba37e9e37cf47d8edc3ea98963243f031bbfddbdb4fd2ffdf5f5d1 \
  --output output/progress/cycle-000001.recovery-decision.audit.json
```

The decision auditor verifies the complete source-pin chain, independently
re-inspects the history, lock, and cycle output, recomputes the recovery state,
and rejects a re-signed report whose classification no longer matches the
assessed paths. Both draft and reviewed decisions authorize no mutation,
automatic recovery, or deletion. A `request_manual_recovery_plan` result still
requires separate execution authorization and a fresh recovery audit; this
repository intentionally provides no cleanup executor.

After reviewers complete their assigned HTML tools, export one JSONL file for
each reviewer who received at least one assignment. Every export row carries
`assignment_id`, `id`, `review_index`, `reviewer_id`, `reviewed_at`,
`full_playback_confirmed`, `label_audio_clean`, `label_text_match`, and
`label_single_speaker`; labels are exactly `pass` or `fail`, playback
confirmation is exactly the JSON boolean `true`, timestamps include an explicit
timezone, and `notes` is optional. Place every completed shard in one otherwise
empty directory under its exact contiguous
`<reviewer_id>.part-<five-digit-index>.jsonl` name, then seal registry v2:

```bash
nice -n 10 python3 audio_cleaning/scripts/build_queryable_listening_review_export_registry.py \
  --assignment-summary output/queryable_listening_assignments_v1/summary.json \
  --assignment-summary-sha256 <sha256> \
  --review-handoff-audit output/queryable_listening_review_handoff_audit.json \
  --review-handoff-audit-sha256 <sha256> \
  --export-root input/completed_queryable_review_exports \
  --source-pins audio_cleaning/sources/queryable_listening_review_export_registry_builder_source_pins_v1.json \
  --source-pins-sha256 fe03882b1da443a75f105f30affc639fe5d5711fab6e1568d38a5ef1d4e095f5 \
  --output-root output/queryable_listening_review_export_registry_v2
```

Sealer v3 rehashes the complete assignment evidence chain and the passing
handoff audit, reopens its registry-v2 evidence, and requires exactly the
registered reviewer part filenames, ranges, and per-part row counts with no
extras or recombination. It streams every sheet and ordered part sequence in
lockstep, validates every row-level identity, timestamp, playback attestation,
and decision, and writes one canonical merged
`review_exports/<reviewer_id>.jsonl` per reviewer. It rehashes every source part
and handoff artifact again before publishing the merged exports, assembler-
compatible registry v2, and source-bound summary transactionally. It neither
reads nor copies audio and counts zero hours.

Assemble all completed exports on the checked remote worker:

```bash
nice -n 10 python3 audio_cleaning/scripts/assemble_queryable_listening_reviews.py \
  --assignment-summary output/queryable_listening_assignments_v1/summary.json \
  --assignment-summary-sha256 <sha256> \
  --export-registry output/queryable_listening_review_export_registry_v2/export_registry.json \
  --export-registry-sha256 <sha256> \
  --source-pins audio_cleaning/sources/queryable_listening_review_assembler_source_pins_v1.json \
  --source-pins-sha256 c3f657d9b0bfdabd66aaa17f66e6e95b441ec3c72118d3390012f83d4fec8bae \
  --output-root output/queryable_listening_reviews_v1
```

The assembler rehashes the assignment ledger, every reviewer sheet, every
nested builder input and source, and every registered export. It streams each
sheet and export in lockstep against a disk-backed assignment index, verifies
exact pass and protocol coverage, and binds each reviewed audio path,
transcript, duration, speaker, and source back to the assignment ledger. It
rejects missing, extra, duplicated, reordered, reassigned, or substituted
decisions and publishes one canonical `listening_reviews.jsonl`
transactionally. Reviewer identity and the timezone-aware decision time are
taken from and validated independently for every export row. It preserves both
passes and rejects and counts zero hours.
The output must still pass the independent listening audit below.

Listening decisions require a separate provenance-bearing JSONL ledger audit:

```bash
nice -n 10 python3 audit_queryable_listening_reviews.py \
  --segments output/unified_queryable_contract_v6.parquet \
  --segments-sha256 <published-segment-sha256> \
  --review-ledger output/queryable_listening_reviews_v1/listening_reviews.jsonl \
  --review-ledger-sha256 <review-ledger-sha256> \
  --review-protocol audio_cleaning/sources/queryable_listening_review_protocol_v1.json \
  --minimum-passes 1 \
  --output output/listening_review_audit.json
```

Each review carries a unique review ID, segment ID, pseudonymous reviewer ID,
timezone-aware timestamp, protocol version, explicit full-playback confirmation,
decision, and boolean labels for audio cleanliness, text match, and
single-speaker consistency. Final rows need the configured number of independent
passes, confirmed full playback for every review, all required and collected
optional labels true, and zero rejects. Raising `--minimum-passes` supports
stricter milestone protocols.

Use the source-pinned runner from the repository root to bind a completed
packaging run to the review ledger and emit both the listening audit and v4
receipt without manually transcribing nested package paths and hashes:

```bash
nice -n 10 python3 audio_cleaning/scripts/run_queryable_counting_receipt.py \
  --publisher-summary output/publisher_summary.json \
  --publisher-summary-sha256 <sha256> \
  --contract-audit output/contract_audit.json \
  --contract-audit-sha256 <sha256> \
  --speakers output/unified_speaker_index_contract_v6.parquet \
  --speakers-sha256 <sha256> \
  --packaging-summary staging/queryable_audio_packaging_v1/summary.json \
  --packaging-summary-sha256 <sha256> \
  --review-ledger output/listening_reviews.jsonl \
  --review-ledger-sha256 <sha256> \
  --review-protocol audio_cleaning/sources/queryable_listening_review_protocol_v1.json \
  --review-protocol-sha256 <sha256> \
  --source-pins audio_cleaning/sources/queryable_counting_receipt_runner_source_pins_v1.json \
  --source-pins-sha256 1aea3ca5dbb6faba0b5ded5a2063e5738dd2d8b357428efcc2ddc94ec4e7a25a \
  --output-root output/queryable_counting_receipt_v1
```

The runner checks the remote-worker memory floor before reading inputs,
rehashes every artifact and source named by the packaging summary, rejects
changed inputs and existing output or lock paths, and removes partial output on
failure. A complete output contains `listening_audit.json`,
`counting_receipt.json`, and a source-bound `summary.json`. It deliberately does
not refresh the authoritative checkpoint; that remains a separate independent
validation step.

Seal all gates with the v4 aggregate receipt. In addition to five reports and
two Parquet indexes, it directly rehashes the object ledger, review ledger,
every protocol artifact, the five supplied producer/auditor sources, and its own
source. It also rehashes every artifact and source named inside the packaging
report. Repeat both review-protocol options in aligned order when more than one
protocol is present:

```bash
python3 audit_queryable_counting_receipt.py \
  --publisher-summary output/publisher_summary.json --publisher-summary-sha256 <sha256> \
  --contract-audit output/contract_audit.json --contract-audit-sha256 <sha256> \
  --object-audit output/audio_object_audit.json --object-audit-sha256 <sha256> \
  --packaging-chain-audit output/audio_packaging_chain_audit.json --packaging-chain-audit-sha256 <sha256> \
  --listening-audit output/listening_review_audit.json --listening-audit-sha256 <sha256> \
  --segments output/unified_queryable_contract_v6.parquet --segments-sha256 <sha256> \
  --speakers output/unified_speaker_index_contract_v6.parquet --speakers-sha256 <sha256> \
  --object-ledger output/accepted_audio_objects.jsonl --object-ledger-sha256 <sha256> \
  --review-ledger output/listening_reviews.jsonl --review-ledger-sha256 <sha256> \
  --review-protocol audio_cleaning/sources/queryable_listening_review_protocol_v1.json \
  --review-protocol-sha256 <sha256> \
  --publisher-source audio_cleaning/scripts/publish_queryable_corpus.py --publisher-source-sha256 <sha256> \
  --contract-auditor-source audio_cleaning/scripts/audit_queryable_corpus_contract.py --contract-auditor-source-sha256 <sha256> \
  --object-auditor-source audio_cleaning/scripts/audit_queryable_audio_objects.py --object-auditor-source-sha256 <sha256> \
  --packaging-chain-auditor-source audio_cleaning/scripts/audit_queryable_audio_packaging_chain.py --packaging-chain-auditor-source-sha256 <sha256> \
  --listening-auditor-source audio_cleaning/scripts/audit_queryable_listening_reviews.py --listening-auditor-source-sha256 <sha256> \
  --output output/queryable_counting_receipt.json
```

The central checkpoint accepts only v4 receipts and independently rehashes and
reconciles the same bound artifacts, including the complete nested packaging
evidence set and authoritative local source paths. Historical v1 and v2 receipts
cannot authorize a new nonzero checkpoint.

Build a checkpoint candidate at a separate path before any authoritative
replacement. Receipt promotion requires exact pins for both the receipt and the
publisher summary it binds:

```bash
CHECKPOINT_OUTPUT=output/nepali_tts_checkpoint_candidate.json \
PUBLISHER_SUMMARY=output/publisher_summary.json \
PUBLISHER_SUMMARY_SHA256=<sha256> \
QUERYABLE_COUNTING_RECEIPT=output/queryable_counting_receipt_v1/counting_receipt.json \
QUERYABLE_COUNTING_RECEIPT_SHA256=<sha256> \
audio_cleaning/scripts/refresh_tts_program_checkpoint.sh
```

The refresh fails before construction when either path/hash pair is incomplete,
rehashes both inputs before and after full checkpoint validation, rejects
symlink outputs, and atomically replaces only `CHECKPOINT_OUTPUT`. Inspect the
candidate's scorecard, receipt summary, evidence count, and hash before a
separate explicitly authorized invocation targets the authoritative checkpoint.

The historical IndicVoices local UI export is not itself a review ledger: it
does not record reviewer identity, review time, protocol, or source hashes. A
completed export can be converted only with explicit provenance and exact input
hashes:

```bash
python3 convert_review_export_to_listening_ledger.py \
  --review-export indicvoices_review_labels.jsonl \
  --review-export-sha256 <export-sha256> \
  --source-review-sheet review_sheet.local_audio.tsv \
  --source-review-sheet-sha256 <sheet-sha256> \
  --reviewer-id <pseudonymous-reviewer-id> \
  --reviewed-at <timezone-aware-ISO-8601-timestamp> \
  --review-protocol-version nepali_clean_tts_listening_v1 \
  --review-protocol queryable_listening_review_protocol_v1.json \
  --review-protocol-sha256 <protocol-sha256> \
  --segment-prefix iv_ \
  --output listening_reviews.jsonl \
  --summary listening_reviews.import.json
```

The converter requires the export to contain every source-sheet row in source
order, requires `full_playback_confirmed` to be the JSON boolean `true`, rejects
duplicate IDs and any blank, `review`, or unknown label, verifies both hashes,
and writes artifacts immutably. If the UI export contains the TTS-suitability
field, that field is required for every row and participates in the pass/reject
decision. Conversion preserves human evidence but counts zero hours; all other
publication audits still apply.

The active protocol is
`audio_cleaning/sources/queryable_listening_review_protocol_v1.json`. The
converter verifies that its `version` matches the CLI value, and every ledger
row carries the protocol SHA-256. The independent ledger auditor hashes every
`--review-protocol` artifact and rejects missing, malformed, unknown, ambiguous,
or version-mismatched protocol references; a version label alone is not
provenance.

## Reproduction result

The no-change v3 reproduction used source policy v1 on 2026-07-15 and produced 791,762 rows,
1,773.804584 total hours, and zero final-accepted hours. All original segment
and speaker columns are value-identical and row-order-identical to pinned v6.
The staged candidate is:

`/Volumes/T9/asr_work/nepali_tts_3000h_20260715/publisher_repro_v3_20260715/`

Output SHA256 values:

- segments: `41e688c0753ced4a64c4837ed6386c4d56ce9083f2de3597eb373a7c0b31208c`
- speakers: `db61175bc5b0274950563c28d3271fc469a29ed365aa92ba132237a632c572a9`

This is a staged candidate, not a replacement for canonical v6.
