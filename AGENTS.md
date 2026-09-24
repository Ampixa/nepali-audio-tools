# Repository Agent Instructions

## Host safety

This Mac has 18 GB RAM and is restricted to orchestration and light checks only.
Do not run heavy compute, model training, bulk inference or alignment, large audio
decoding or transformation, MPS workloads, or large Parquet rewrites on this host.

Run heavy work on `omac`, `cdjk` Ubuntu, or another explicitly suitable remote
worker after checking memory, disk, competing processes, and the job's bounded
resource settings. Do not start new direct work on `k2` while the serialized
k2-to-OMAC controller is active, and do not bypass an existing job dependency.

Never copy credentials between hosts. Authorize a remote host directly when an
access-controlled source requires it.

## Publishing to the Ampixa blog

When work is worth publishing on https://ampixa.com/blog, hand a Markdown draft
to Bemine for review, style validation, and deployment. Lead with the concrete
artifact, tie every claim to a repository, dataset, or benchmark link, and avoid
hype. Never publish directly.

From this machine, the submission form is:

```sh
cat draft.md | ssh cdjk 'cd ~/bm && ~/.local/bin/uv run bemine blog submit - --title "<title>" --project <project> --author <session-name>'
```

Submitting is an outward action. Do it only when the user requests or authorizes
publication.

## Language

Reason internally in any useful language. Final reports, commit messages, code
comments, and documentation must be in English.
