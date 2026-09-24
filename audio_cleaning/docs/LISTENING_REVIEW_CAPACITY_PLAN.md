# Listening Review Capacity Plan

The strict queryable review contract requires a provenance-bearing human pass
for every final row. At normal-speed full-clip playback, one pass over 10,000
accepted audio hours therefore requires at least 10,000 human playback-hours.
This is a mathematical lower bound: it excludes replay, rejected material,
breaks, adjudication, supervision, and any milestone that requires a second
independent pass.

| Reviewers | Minimum playback hours per reviewer |
| ---: | ---: |
| 25 | 400 |
| 50 | 200 |
| 100 | 100 |
| 200 | 50 |

These are capacity scenarios, not schedules or productivity claims. Actual
staffing must include reserve measured from the 20-hour and 400-hour pilots.

Reviewers require Nepali comprehension, stable pseudonymous IDs, private-audio
access controls, full normal-speed clip playback, timezone-aware per-review
provenance, and independent assignment when multiple passes are required.
Machine-prefilled human labels are forbidden. The pinned
`queryable_listening_review_protocol_v1.json` remains the decision protocol.

The machine-readable plan is
`audio_cleaning/sources/nepali_tts_listening_review_capacity_v1.json`. Audit it
against the exact program and protocol artifacts:

```bash
python3 audio_cleaning/scripts/audit_listening_review_capacity_plan.py \
  --plan audio_cleaning/sources/nepali_tts_listening_review_capacity_v1.json \
  --program-config audio_cleaning/sources/nepali_tts_10000h_program_v1.json \
  --listening-protocol audio_cleaning/sources/queryable_listening_review_protocol_v1.json \
  --output listening_review_capacity.audit.json
```

Reviewer workload and completed reviews count zero audio hours until every row
passes all final-acceptance gates.
