# Commissioned Prompt Assignment Plan

The 12,500-hour gross recording plan uses a hierarchical prompt pool rather
than requiring 12,500 unique hours of text:

| Prompt tier | Unique gross prompt hours | Assigned speakers | Gross recording hours |
| --- | ---: | ---: | ---: |
| Base | 25.00 | 385 | 9,625 |
| Core extension | 18.75 | 100 | 1,875 |
| Anchor extension | 50.00 | 20 | 1,000 |
| Total | 93.75 | - | 12,500 |

This exactly matches the commissioned cohort plan: standard speakers receive
25 gross hours, core speakers receive 43.75, and anchors receive 93.75. The
first 10-speaker pilot uses an immutable two-hour subset of the base tier for
20 gross hours. The later 400-hour pilot and every production lot remain
conditional on measured yield and gate stability.

All recordings sharing a prompt or `split_group_id` must remain in the same
train, dev, or test split. Benchmark speaker partitions must also be disjoint,
and split assignment happens before recording. Reusing a prompt across speakers
does not permit cross-split leakage.

The machine-readable plan is
`audio_cleaning/sources/nepali_tts_prompt_assignment_plan_v1.json`. Reconcile it
against the exact commissioned collection plan with:

```bash
python3 audio_cleaning/scripts/audit_commissioned_prompt_assignment_plan.py \
  --assignment-plan audio_cleaning/sources/nepali_tts_prompt_assignment_plan_v1.json \
  --collection-plan audio_cleaning/sources/nepali_tts_commissioned_collection_v1.json \
  --collection-plan-sha256 5c858835eb271aaa6d03ac41121f0180bd30539528c93ab34004bcc8ebb6a989 \
  --output prompt_assignment_plan.audit.json
```

The 93.75 prompt hours and 12,500 assigned speaker-hours are planning
quantities. They count zero candidate and final-accepted audio hours.
