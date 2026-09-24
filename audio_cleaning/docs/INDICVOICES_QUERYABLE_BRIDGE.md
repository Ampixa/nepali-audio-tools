# IndicVoices-R Queryable Bridge

Audit date: 2026-07-15.

## Scope

This bridge identifies the IndicVoices-R rows that can be deterministically
joined from the strict local package to the frozen v6 corpus. It records
provenance and available package evidence; it does not promote any row to final
accepted TTS.

| Set | Rows | Hours | Treatment |
| --- | ---: | ---: | --- |
| IndicVoices-R rows in frozen v6 | 42,276 | 103.573483 | Baseline source set |
| Strict local package | 41,905 | 103.999369 | Audited package set |
| Exact package-to-v6 train bridge | 41,611 | 103.263663 | Provenance-mapped; acceptance gates open |
| Package test rows absent from v6 | 294 | 0.735706 | Excluded: retrieval revision was not recorded |
| v6 rows absent from strict package | 665 | 0.309820 | Excluded: no strict package evidence |

The 41,611 mapped rows have no duration, transcript, or speaker mismatches.
Package fields are complete for audio path, SHA-256, sample rate, channels,
speaker, gender, upstream SNR, and transcript.

## Authoritative provenance

- Hugging Face dataset revision:
  `5f4495c91d500742a58d1be2ab07d77f73c0acf8`
- Hugging Face parquet conversion revision:
  `695f80ebbc6d6f0d8c2ede5e58944420e5958784`
- Strict package manifest SHA-256:
  `f15fb79bd130391d6a8c5f57319623a357ffd5a5ad131cfbfac247ac5cffe56a`
- Historical train materialization: 139 of 139 shard names and byte sizes match
  the authoritative conversion tree, with no missing, extra, conflicting, or
  size-mismatched shards.
- Verified historical materialization window:
  `2026-06-13T22:09:37+05:45` through `2026-06-14T01:08:49+05:45`.

Use this source revision string in bridge enrichment records:

```text
hf_main:5f4495c91d500742a58d1be2ab07d77f73c0acf8;hf_parquet:695f80ebbc6d6f0d8c2ede5e58944420e5958784;package_sha256:f15fb79bd130391d6a8c5f57319623a357ffd5a5ad131cfbfac247ac5cffe56a
```

The train-shard proof does not cover the test split. The test rows remain out
of the bridge until a revision-pinned retrieval can be proved.

## Open gates

- Complete the 160 stratified and 160 QC-risk listening labels to measure pilot
  yield and failure modes. These sample labels do not confer `human_pass` on
  unsampled rows. Before final publication, every proposed final row must have
  its own provenance-bearing pass under the queryable listening-review
  contract.
- Persist a complete row-level basic quality ledger. The earlier basic audit
  retained full details only for risk rows.
- Produce real music and noise scores on a remote worker; do not invent default
  values.
- Record the final owner decision for the current conservative
  `research_only` rights classification.
- Publish through the contract-aware corpus publisher only after every required
  field and gate is satisfied.

Strict final accepted hours remain zero until these gates close. Bulk audio
scanning or inference must run on a capacity-checked remote host, never on the
local Mac.

## Review and audit artifacts

- Strict-random review UI:
  `/Users/cdjk/github/llm/learnin/audio_cleaning/catalog/k2_ai4bharat_indicvoices_r_strict_listening_review_pack_20260614/review.html`
- QC-risk review UI:
  `/Users/cdjk/github/llm/learnin/audio_cleaning/catalog/k2_ai4bharat_indicvoices_r_qc_risk_listening_pack_20260614/review.html`
- Exact overlap audit:
  `/Users/cdjk/github/llm/learnin/audio_cleaning/catalog/indicvoices_v6_overlap_20260715.json`
- Hugging Face provenance audit:
  `/Users/cdjk/github/llm/learnin/audio_cleaning/catalog/indicvoices_hf_provenance_20260715.json`
- Durable mirror:
  `/Volumes/T9/asr_work/nepali_tts_3000h_20260715/indicvoices_queryable_bridge_20260715/`
