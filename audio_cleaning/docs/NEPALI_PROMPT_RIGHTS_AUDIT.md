# Nepali Prompt Rights Audit

Audit date: 2026-07-15.

## Decision

No discovered public text source is currently approved as recording prompts.
Commissioned original or owned text remains the primary route, but it stays
`permission_required` until an executed authoring and rights-assignment contract
exists and the resulting rows pass the commissioned prompt manifest.

Do not treat an official website as public-domain permission. The [WIPO Lex
record for Nepal's Copyright Act](https://www.wipo.int/wipolex/en/legislation/details/7230)
identifies the version as amended through 24 November 2006. In the preserved
English Act, Section 40 says that the Government of Nepal owns copyright in
works it prepares and may rent, sell, or authorize that right. Government legal
text is therefore `permission_required` unless a written authorization or a
more specific statutory classification applies.

Section 4 separately excludes thoughts, religion, news, methods, concepts,
principles, court judgments, administrative decisions, folktales, folksongs,
proverbs, and general data from copyright protection. That narrow exclusion is
not a blanket prompt license: each item still needs classification, source-term,
privacy, cultural, suitability, and provenance review. The queue keeps court
and administrative decisions and traditional expressions at
`unknown_do_not_train`.

## Evidence

| Artifact | SHA-256 |
| --- | --- |
| WIPO Lex page snapshot | `3688e9d1ae0a991a70d06113533ae285546b43ea00460933673e2cab7f8a1d4c` |
| English Act PDF | `df0a7054baf9dea5780be5cdc25c5f6f30cfab75e87c0b8f3ed6aecc65faad9f` |
| `pdftotext -layout` extraction | `8915ce3dc2290621d378c4da49fb9da223a5b114d8bee102ffed7f90dfcc070a` |

The machine-readable decisions are in
`audio_cleaning/sources/nepali_prompt_source_queue_v1.json`. Validate them with
`audit_nepali_prompt_source_queue.py` against the preserved evidence directory.
This is a conservative corpus-program decision, not legal advice. Prompt-source
opportunity, prompt estimates, and recording assignments count zero audio hours.
