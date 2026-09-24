# External Action Queue

`audio_cleaning/sources/nepali_tts_external_action_queue_v1.json` is the
machine-audited registry for work that cannot be completed by an unattended
agent: credential authorization, procurement outreach, legal review, budget
approval, contracting, and reviewer staffing.

The queue contains no credentials, personal data, contract contents, approvals,
or completed-action claims. Each row names an owner role, exact required action,
completion-evidence fields, dependencies, expected unlocks, and SHA-pinned local
evidence. Every row and the queue total count zero audio hours.

## Updating an action

Do not turn an open row into a completed claim in place. Preserve this v1 queue,
capture the actual external response or approval in an access-controlled evidence
store, create a new queue revision, and record only non-sensitive evidence IDs,
hashes, timestamps, and decision states in the repository. Credentials, identity
documents, signatures, personal data, and confidential commercial terms remain
outside the repository and checkpoints.

Completion evidence must be independently checked before any dependent machine
job starts. An authorization record does not prove retrieval; a sent RFI does not
prove rights; a contract does not prove delivery; staffing does not prove review;
and none of them count corpus hours.

## Completion evidence intake

For an action with no unresolved dependencies, prepare a non-sensitive
construction input outside the repository. Keep the actual response, approval,
contract, or staffing artifact in its access-controlled custody store. The input
contains only opaque IDs, timestamps, SHA-256 digests, custody references,
decision states, and an independent review attestation. Never include
credentials, signatures, personal data, confidential terms, or the custody
payload itself.

Generate one immutable packet containing templates for every open action:

```sh
python3 audio_cleaning/scripts/build_external_action_completion_input_packet.py \
  --packet-id external-action-completion-input-packet-001 \
  --queue audio_cleaning/sources/nepali_tts_external_action_queue_v1.json \
  --queue-sha256 91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5 \
  --repo-root . \
  --source-pins audio_cleaning/sources/external_action_completion_input_packet_builder_source_pins_v1.json \
  --source-pins-sha256 1e59f19c4eb130f20f50280864a3c969c2d975d494d2730ff67ad04b14daa835 \
  --output-root /secure/intake/external-action-completion-input-packet-001
```

The packet publishes `manifest.json` and eight hash-bound templates atomically.
Its inventory currently separates six evidence-intake-eligible actions from two
dependency-blocked contracts. Every packet and template completion, external
action, automatic closure, readiness, and audio-hour flag remains false or zero.
Use the per-action command below only when a separately refreshed template is
needed.

Generate the action-specific draft template on a checked worker:

```sh
python3 audio_cleaning/scripts/build_external_action_completion_input_template.py \
  --action-id authorize_omac_hf_for_rasa \
  --queue audio_cleaning/sources/nepali_tts_external_action_queue_v1.json \
  --queue-sha256 91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5 \
  --repo-root . \
  --source-pins audio_cleaning/sources/external_action_completion_input_template_builder_source_pins_v1.json \
  --source-pins-sha256 dd80155a778cbc10c27a194b482a68ece6bf54f4be5d5779fbe2a3adc20fb961 \
  --output /secure/intake/authorize_omac_hf_for_rasa.template.json
```

The template derives exact field order, value types, constraints, custody class,
review requirements, and dependency status for any open action. Every external
value is `null`; completion, action performance, automatic closure, and builder
readiness are all false. A dependency-blocked template documents the future
shape but must not be filled until an authoritative later queue removes every
prerequisite. After the real external action and independent review occur, fill
the `construction_input_skeleton` as the construction input below.

For `authorize_omac_hf_for_rasa`, the construction input is:

```json
{
  "version": "external_action_completion_evidence_construction_input_v1",
  "completion_id": "external-action-completion-authorize_omac_hf_for_rasa",
  "created_at": "2026-07-22T12:00:00+00:00",
  "queue": {
    "path": "/srv/nepali/audio_cleaning/sources/nepali_tts_external_action_queue_v1.json",
    "sha256": "91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5"
  },
  "action_id": "authorize_omac_hf_for_rasa",
  "completion_evidence": {
    "authorized_host_id": "omac-worker-01",
    "authorization_scope": "rasa_nepali_retrieval_only",
    "authorization_timestamp": "2026-07-22T10:00:00+00:00",
    "credential_handling_confirmation": true
  },
  "custody_artifacts": [
    {
      "artifact_id": "rasa-authorization-receipt-001",
      "custody_reference": "security-custody-001",
      "sha256": "<sha256>",
      "captured_at": "2026-07-22T10:00:00+00:00",
      "access_control_class": "restricted_security",
      "payload_in_repository": false
    }
  ],
  "independent_review": {
    "reviewed_at": "2026-07-22T13:00:00+00:00",
    "reviewer_role": "independent_assurance_owner",
    "review_reference": "rasa-authorization-review-001",
    "evidence_fields_verified": true,
    "artifact_hashes_verified": true,
    "sensitive_material_excluded_from_record": true
  },
  "counted_hours": 0.0,
  "final_accepted_hours": 0.0
}
```

To build several filled inputs as one immutable record packet, create a
hash-pinned construction manifest. Its actions must be unique, nonempty, and in
the exact order in which they appear in the bound queue:

```json
{
  "version": "external_action_completion_evidence_packet_construction_input_v1",
  "packet_id": "external-action-completion-evidence-packet-001",
  "queue": {
    "path": "/srv/nepali/audio_cleaning/sources/nepali_tts_external_action_queue_v1.json",
    "sha256": "91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5"
  },
  "construction_inputs": [
    {
      "action_id": "authorize_omac_hf_for_rasa",
      "path": "/secure/intake/rasa-authorization-completion.input.json",
      "sha256": "<sha256>"
    }
  ],
  "counted_hours": 0.0,
  "final_accepted_hours": 0.0
}
```

Build the packet on a checked worker:

```sh
python3 audio_cleaning/scripts/build_external_action_completion_evidence_packet.py \
  --construction-input /secure/intake/external-action-completion-evidence-packet-001.input.json \
  --construction-input-sha256 <sha256> \
  --queue audio_cleaning/sources/nepali_tts_external_action_queue_v1.json \
  --queue-sha256 91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5 \
  --repo-root . \
  --source-pins audio_cleaning/sources/external_action_completion_evidence_packet_builder_source_pins_v1.json \
  --source-pins-sha256 ff806951dab393341fa3be9c45f98b6bf33b9af79a29232ec6af42ea1e6bd84e \
  --output-root /secure/intake/external-action-completion-evidence-packet-001
```

The packet atomically publishes `manifest.json` and one derived completion
record per selected action under `records/`. It replays the standard completion
contract for every record, inventories every input and output by SHA-256, and
rejects dependent actions, altered inputs, extra files, and nonzero hours. Each
record must still pass the independent audit below. Packet construction does
not make the packet ready for queue revision, close an action, verify restricted
external facts, or count hours.

Audit every record in the published packet with one command:

```sh
python3 audio_cleaning/scripts/audit_external_action_completion_evidence_packet.py \
  --completion-packet-manifest /secure/intake/external-action-completion-evidence-packet-001/manifest.json \
  --completion-packet-manifest-sha256 <sha256> \
  --queue audio_cleaning/sources/nepali_tts_external_action_queue_v1.json \
  --queue-sha256 91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5 \
  --repo-root . \
  --completion-auditor-source-pins audio_cleaning/sources/external_action_completion_evidence_auditor_source_pins_v1.json \
  --completion-auditor-source-pins-sha256 09814811292a85c1449a5fe779618dc259702b3fea36bd9a975ad673e9defa4b \
  --source-pins audio_cleaning/sources/external_action_completion_evidence_packet_auditor_source_pins_v1.json \
  --source-pins-sha256 1a27357b473f997ac99946b0d77029f1f1a27782fb91ca28b5c472617ec3437e \
  --output-root /secure/intake/external-action-completion-evidence-audit-packet-001
```

The audit packet contains the existing standard per-action completion-audit
format, not a substitute contract. It stages every report with its eventual
absolute output path, publishes the directory atomically, and then replays each
published report through the queue-revision auditor. Any final-path or replay
failure removes the new audit packet before releasing its lock. A passing audit
packet is ready only to be referenced in a separately owner-authorized queue
revision. When copying its audit references into that authorization envelope,
sort the rows lexicographically by `action_id`; the packet inventory itself
preserves prior-queue order. No queue revision is authorized automatically.

To build only one completion record, use the per-action builder:

```sh
python3 audio_cleaning/scripts/build_external_action_completion_evidence.py \
  --construction-input /secure/intake/rasa-authorization-completion.input.json \
  --construction-input-sha256 <sha256> \
  --queue audio_cleaning/sources/nepali_tts_external_action_queue_v1.json \
  --queue-sha256 91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5 \
  --repo-root . \
  --source-pins audio_cleaning/sources/external_action_completion_evidence_builder_source_pins_v1.json \
  --source-pins-sha256 dce803905ec4afc2b79d9c0af7c2a801a121bbc7c56471eae8e640f1e6fa48b6 \
  --output /secure/intake/rasa-authorization-completion.json
```

The builder derives `owner_role`, `action_class`, and `prior_status` from the
pinned queue, validates the staged and detached candidates with the independent
completion contract, and never invents completion facts. Its output has the
exact record shape below.

For `authorize_omac_hf_for_rasa`, the exact record shape is:

```json
{
  "version": "external_action_completion_evidence_v1",
  "completion_id": "external-action-completion-authorize_omac_hf_for_rasa",
  "created_at": "2026-07-22T12:00:00+00:00",
  "queue": {
    "path": "/srv/nepali/audio_cleaning/sources/nepali_tts_external_action_queue_v1.json",
    "sha256": "91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5"
  },
  "action_id": "authorize_omac_hf_for_rasa",
  "owner_role": "infrastructure_security_owner",
  "action_class": "credential_authorization",
  "prior_status": "awaiting_explicit_authorization",
  "completion_evidence": {
    "authorized_host_id": "omac-worker-01",
    "authorization_scope": "rasa_nepali_retrieval_only",
    "authorization_timestamp": "2026-07-22T10:00:00+00:00",
    "credential_handling_confirmation": true
  },
  "custody_artifacts": [
    {
      "artifact_id": "rasa-authorization-receipt-001",
      "custody_reference": "security-custody-001",
      "sha256": "<sha256>",
      "captured_at": "2026-07-22T10:00:00+00:00",
      "access_control_class": "restricted_security",
      "payload_in_repository": false
    }
  ],
  "independent_review": {
    "reviewed_at": "2026-07-22T13:00:00+00:00",
    "reviewer_role": "independent_assurance_owner",
    "review_reference": "rasa-authorization-review-001",
    "evidence_fields_verified": true,
    "artifact_hashes_verified": true,
    "sensitive_material_excluded_from_record": true
  },
  "counted_hours": 0.0,
  "final_accepted_hours": 0.0
}
```

Audit the record on a checked worker:

```sh
python3 audio_cleaning/scripts/audit_external_action_completion_evidence.py \
  --completion-record /secure/intake/rasa-authorization-completion.json \
  --completion-record-sha256 <sha256> \
  --queue audio_cleaning/sources/nepali_tts_external_action_queue_v1.json \
  --queue-sha256 91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5 \
  --repo-root . \
  --source-pins audio_cleaning/sources/external_action_completion_evidence_auditor_source_pins_v1.json \
  --source-pins-sha256 09814811292a85c1449a5fe779618dc259702b3fea36bd9a975ad673e9defa4b \
  --output external_action_completion.audit.json
```

The current contract accepts the six dependency-free authorization,
procurement, legal, budget, and staffing actions. It rejects both contracting
actions until a later queue revision binds their completed prerequisites. A
passing completion-evidence audit means only that the non-sensitive package is
ready for an owner-controlled queue revision. It does not automatically close
the action, substantively verify external facts by machine, expose custody
payloads, start dependent work, or count corpus hours.

## Queue revision audit

Build a draft-only authorization template from a passing completion-evidence
audit packet on a checked worker:

```sh
python3 audio_cleaning/scripts/build_external_action_queue_revision_authorization_template.py \
  --audit-packet-manifest /secure/intake/external-action-completion-evidence-audit-packet-001/manifest.json \
  --audit-packet-manifest-sha256 <sha256> \
  --queue audio_cleaning/sources/nepali_tts_external_action_queue_v1.json \
  --queue-sha256 91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5 \
  --repo-root . \
  --source-pins audio_cleaning/sources/external_action_queue_revision_authorization_template_builder_source_pins_v1.json \
  --source-pins-sha256 d0d30c4c7738239973bf0b27eb0e1e5db040b3ae99366ce6d34c5687be1970eb \
  --output /secure/intake/external-action-queue-revision-001.authorization.template.json
```

The builder replays the complete audit packet, queue, queue evidence, and
source-pin chain, then derives the exact prior-queue reference and sorts the
completion-audit rows lexicographically by `action_id`. Its
`construction_authorization_skeleton` deliberately leaves `revision_id`,
`revision_created_at`, `authorized_at`, and `authorization_reference` null and
both owner decision booleans false. Extract that skeleton, fill only those six
listed owner fields from the actual program-operations-owner decision, and save
it as a separate authorization input. The draft template is not acceptable to
the revision builder, authorizes no queue replacement, closes no action, and
counts no hours.

After one or more completion-evidence audits pass, the program operations owner
prepares a non-sensitive construction-authorization envelope. The envelope fixes
the revision ID and timestamp, exact prior queue, sorted completion-audit set,
and owner authorization. It contains no `open_actions`; the builder derives the
exact remaining rows and removes only audited completed IDs from dependency
lists. The envelope shape is:

```json
{
  "version": "external_action_queue_revision_construction_authorization_v1",
  "revision_id": "external-action-queue-revision-001",
  "revision_created_at": "2026-07-22T14:00:00+00:00",
  "prior_queue": {
    "path": "/srv/nepali/audio_cleaning/sources/nepali_tts_external_action_queue_v1.json",
    "sha256": "91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5"
  },
  "completed_actions": [
    {
      "action_id": "authorize_omac_hf_for_rasa",
      "completion_audit": {
        "path": "/secure/intake/rasa-authorization-completion.audit.json",
        "sha256": "<sha256>"
      }
    }
  ],
  "owner_authorization": {
    "authorized_at": "2026-07-22T15:00:00+00:00",
    "owner_role": "program_operations_owner",
    "authorization_reference": "queue-revision-approval-001",
    "queue_replacement_authorized": true,
    "sensitive_payload_reviewed_absent": true
  },
  "automatic_replacement_authorized": false,
  "counted_hours": 0.0,
  "final_accepted_hours": 0.0
}
```

Build the revision on a checked worker:

```sh
python3 audio_cleaning/scripts/build_external_action_queue_revision.py \
  --authorization /secure/intake/external-action-queue-revision-001.authorization.json \
  --authorization-sha256 <sha256> \
  --prior-queue audio_cleaning/sources/nepali_tts_external_action_queue_v1.json \
  --prior-queue-sha256 91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5 \
  --repo-root . \
  --source-pins audio_cleaning/sources/external_action_queue_revision_builder_source_pins_v1.json \
  --source-pins-sha256 7d1af383509aa31c903b5be426fd0e32d4505498975e64600e0eefcad8a680e2 \
  --output /secure/intake/external-action-queue-revision-001.json
```

The builder replays the full completion and source chain through the independent
revision auditor before publishing. It computes `open_actions` in prior-queue
order, preserves every field except satisfied dependency references, and emits
the revision below. It does not replace the queue or close an action.

The exact revision shape is:

```json
{
  "version": "external_action_queue_revision_v1",
  "revision_id": "external-action-queue-revision-001",
  "created_at": "2026-07-22T14:00:00+00:00",
  "prior_queue": {
    "path": "/srv/nepali/audio_cleaning/sources/nepali_tts_external_action_queue_v1.json",
    "sha256": "91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5"
  },
  "completed_actions": [
    {
      "action_id": "authorize_omac_hf_for_rasa",
      "completion_audit": {
        "path": "/secure/intake/rasa-authorization-completion.audit.json",
        "sha256": "<sha256>"
      }
    }
  ],
  "open_actions": [
    "<exact remaining action objects with only audited dependency IDs removed>"
  ],
  "open_action_count": 7,
  "owner_authorization": {
    "authorized_at": "2026-07-22T15:00:00+00:00",
    "owner_role": "program_operations_owner",
    "authorization_reference": "queue-revision-approval-001",
    "queue_replacement_authorized": true,
    "sensitive_payload_reviewed_absent": true
  },
  "automatic_replacement_authorized": false,
  "counted_hours": 0.0,
  "final_accepted_hours": 0.0
}
```

The placeholder in `open_actions` is explanatory only; builder output contains
the complete action objects and no placeholder or ellipsis. Independently audit
the revision on a checked worker:

```sh
python3 audio_cleaning/scripts/audit_external_action_queue_revision.py \
  --revision /secure/intake/external-action-queue-revision-001.json \
  --revision-sha256 <sha256> \
  --prior-queue audio_cleaning/sources/nepali_tts_external_action_queue_v1.json \
  --prior-queue-sha256 91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5 \
  --repo-root . \
  --source-pins audio_cleaning/sources/external_action_queue_revision_auditor_source_pins_v1.json \
  --source-pins-sha256 b57673f7676cc81dbf1e400d5eddf971cd5b19750e3d82a49ed71985c4480010 \
  --output external_action_queue_revision.audit.json
```

The revision auditor replays every completion package against the pinned prior
queue and source chain, verifies the exact completed/open partition, and checks
owner authorization and zero-hour accounting twice around atomic publication.
A passing report can be converted into an exact non-applying replacement packet:

```sh
python3 audio_cleaning/scripts/build_external_action_queue_replacement_candidate.py \
  --revision-audit /secure/intake/external-action-queue-revision-001.audit.json \
  --revision-audit-sha256 <sha256> \
  --revision /secure/intake/external-action-queue-revision-001.json \
  --revision-sha256 <sha256> \
  --prior-queue audio_cleaning/sources/nepali_tts_external_action_queue_v1.json \
  --prior-queue-sha256 91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5 \
  --repo-root . \
  --source-pins audio_cleaning/sources/external_action_queue_replacement_candidate_builder_source_pins_v1.json \
  --source-pins-sha256 82afb85e7bb608272a957c43ba0819fb8a1eccd4a248ecca2124e14b09692085 \
  --output-root /secure/intake/external-action-queue-replacement-candidate-001
```

The builder replays the passing revision audit and every underlying completion,
queue, evidence, and source pin; derives `replacement_queue.json`; and requires
the original queue auditor to accept that exact file before, during, and after
atomic packet publication. `manifest.json` pins the two-file inventory and the
owner authorization reference. The packet never writes the authoritative queue,
closes an action automatically, validates restricted payload contents, starts
dependent work, or counts corpus hours.

Independently audit the published replacement candidate:

```sh
python3 audio_cleaning/scripts/audit_external_action_queue_replacement_candidate.py \
  --candidate-manifest /secure/intake/external-action-queue-replacement-candidate-001/manifest.json \
  --candidate-manifest-sha256 <sha256> \
  --prior-queue audio_cleaning/sources/nepali_tts_external_action_queue_v1.json \
  --prior-queue-sha256 91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5 \
  --repo-root . \
  --source-pins audio_cleaning/sources/external_action_queue_replacement_candidate_auditor_source_pins_v1.json \
  --source-pins-sha256 e9a90df280ce13d500fe89195257e55e340eebb2b68a2d310da2e0207ad4e7c4 \
  --output /secure/intake/external-action-queue-replacement-candidate-001.audit.json
```

The auditor reopens the final packet and its five-source chain, replays the
owner-authorized revision audit and every completion record, and independently
audits the exact replacement queue again. A passing report makes only that
hash-pinned candidate ready for a controlled manual replacement. The replacement
must use the exact pinned candidate file and rerun
`audit_external_action_queue.py` against its final authoritative path. The audit
report does not mutate the queue, close actions, or count hours.

## Audit

Run:

```sh
python3 audio_cleaning/scripts/audit_external_action_queue.py \
  --queue audio_cleaning/sources/nepali_tts_external_action_queue_v1.json \
  --repo-root . \
  --output external_action_queue.audit.json
```

The auditor verifies the program-config pin, evidence paths and hashes, required
fields, allowed open states, unique IDs, dependency references, acyclic ordering,
zero-hour accounting, and absence of fields intended to carry secrets. A passing
audit means only that the unresolved-action registry is valid.
