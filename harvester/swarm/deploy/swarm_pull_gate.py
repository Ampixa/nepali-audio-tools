#!/usr/bin/env python3
"""Forced command for the operator's pull key (authorized_keys: command="...swarm_pull_gate.py",restrict).
Allows only what pull_submissions.py needs; everything else is refused and logged."""
import os
import re
import sys
import time

SWARM = "/home/ubuntu/swarm"
INCOMING = f"{SWARM}/submissions/incoming"
NAME = r"[a-z0-9][a-z0-9_-]{1,30}"
TAG = r"d\d{6}(?:\d{4})?[a-z]?"
ALLOWED = [
    re.compile(rf"^cd {INCOMING} 2>/dev/null && ls -d \*/\*/COMPLETE\.json 2>/dev/null; true$"),
    re.compile(rf"^rsync --server --sender(?: -[-.A-Za-z0-9=,]+)+ \. {INCOMING}/{NAME}/{TAG}/$"),
    re.compile(rf"^cd {SWARM} && python3 coordinator\.py --db swarm\.db pulled {NAME} {TAG}$"),
]
cmd = os.environ.get("SSH_ORIGINAL_COMMAND", "")
ok = ".." not in cmd and any(p.match(cmd) for p in ALLOWED)
with open(f"{SWARM}/pull_gate.log", "a") as fh:
    fh.write(f"{time.strftime('%F %T')} {'ALLOW' if ok else 'DENY '} {cmd[:300]}\n")
if not ok:
    sys.exit("refused: this key may only pull swarm submissions")
os.execv("/bin/sh", ["sh", "-c", cmd])
