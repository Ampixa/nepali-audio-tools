# Claude TTS Program Driver

`run_claude_tts_program.py` runs bounded, stateless Claude Code cycles against
the 10,000-hour Nepali TTS goal. It is an execution supervisor, not an
acceptance shortcut. Corpus totals still come only from the existing queryable
publisher and counting-receipt chain.

## Why cycles are independent

A single multi-day chat is not a durable job controller. Every cycle starts
from repository artifacts and the prior structured report, captures fresh
local-controller and `omac` preflights, writes an immutable prompt and output
bundle, and exits. This keeps context growth and session corruption out of the
program state.

The driver stops after three consecutive cycles with no new retrieved,
machine-gated, human-reviewed, or final-accepted hours. Monitoring, transfer
observability, source claims, and documentation do not reset that counter.

## Local authenticated operation

Claude Code is currently authenticated on the orchestration Mac. Prepare and
inspect a cycle without invoking Claude:

```bash
python3 audio_cleaning/scripts/run_claude_tts_program.py --dry-run
```

Run one bounded cycle:

```bash
python3 audio_cleaning/scripts/run_claude_tts_program.py \
  --max-cycles 1 \
  --max-budget-usd 20 \
  --cycle-timeout-seconds 7200
```

The local process performs only agent orchestration and small repository checks.
The tool allowlist permits substantial commands only through `ssh omac`,
`ssh cdjk`, or `ssh ubuntu`. The prompt requires a worker-capacity check before
every substantial remote job. Claude starts in safe mode so user plugins, hooks,
MCP servers, and other profile customizations do not consume resources or widen
the tool boundary.

The driver fails closed before invoking Claude when available controller memory
falls below 20 percent or free swap falls below 2 GiB. These thresholds have no
unsafe override.

Driver state defaults to the shared catalog:

```text
../audio_cleaning/catalog/claude_tts_program_driver_v1/
```

Each run contains:

- `local_preflight.json`
- `remote_preflight.txt`
- `prompt.md`
- `run.json`
- `claude_output.json`
- `claude_stderr.log`
- `report.json` when structured validation passes

## Longer operation

Do not start the long loop until one real cycle has been inspected. Then run it
under a process supervisor on a host where Claude Code is directly authorized:

```bash
nohup python3 audio_cleaning/scripts/run_claude_tts_program.py \
  --max-cycles 168 \
  --sleep-seconds 900 \
  --max-budget-usd 20 \
  --cycle-timeout-seconds 7200 \
  > ../audio_cleaning/catalog/claude_tts_program_driver_v1/driver.log 2>&1 &
```

This Mac must remain orchestration-only. A more durable deployment is to install
Claude Code on `omac` or `cdjk` and authorize that host directly. Never copy
Claude OAuth files or other credentials between hosts.

## Permission boundary

The driver uses Claude Code `dontAsk` mode with an explicit tool allowlist.
Local shell access is limited to inspection, Git reads, syntax checks, and
targeted unit tests. Remote shell access is limited to the approved worker
aliases. The prompt additionally prohibits purchases, vendor contact, dataset
publication, Git pushes, PR creation, credential movement, and interference
with unrelated workloads.
