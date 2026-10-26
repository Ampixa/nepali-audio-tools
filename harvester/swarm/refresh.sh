#!/bin/sh
# One-time delivery-client refresh. Never registers, edits cron, or touches harvest data.
set -eu
DIR="${SWARM_DIR:-$HOME/ampixa-swarm}"
cd "$DIR" || exit 1
[ -f swarm.env ] && [ -f submit.py ] || {
    echo 'refresh: run against your existing installation (set SWARM_DIR if needed)' >&2
    exit 1
}
# Existing, user-owned configuration written by join.sh; never print its token.
. ./swarm.env
export SWARM_URL SWARM_TOKEN
"${PY:-python3}" - <<'PY'
import ast
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import urllib.request

# Pin the reviewed delivery fix: a changed endpoint must be reviewed before refreshing.
EXPECTED = '2ab509d2361b2671be5680cc3fc71a4c0af2156bc97c639a4f14b800e21ffe97'
url = os.environ['SWARM_URL'].rstrip('/')
token = os.environ['SWARM_TOKEN']
if not token:
    raise SystemExit('refresh: missing saved token; keep this installation and contact the operator')

def get(path, authenticated=False):
    headers = {'Authorization': 'Bearer ' + token} if authenticated else {}
    req = urllib.request.Request(url + path, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as response:
        data = response.read(1_000_001)
    if len(data) > 1_000_000:
        raise ValueError('response too large')
    return data

try:
    # Verify existing identity and the new API without creating or delivering anything.
    who = json.loads(get('/whoami', True))
    status = json.loads(get('/batch/d0000000000', True))
    if not who.get('name') or status.get('status') not in ('unknown', 'open', 'complete', 'pulled'):
        raise ValueError('coordinator does not expose the expected batch API')
    data = get('/submit.py')
    if hashlib.sha256(data).hexdigest() != EXPECTED:
        raise ValueError('served submit.py differs from the reviewed fix; contact the operator')
    ast.parse(data, filename='submit.py')
except Exception as exc:
    # Do not print request headers, token, or server response bodies.
    raise SystemExit('refresh: download/API validation failed (' + type(exc).__name__ + '); no files changed')

target = Path('submit.py')
if target.is_symlink():
    raise SystemExit('refresh: submit.py is a symlink; no files changed')
with open('.submit.lock', 'a') as lock:
    print('refresh: waiting for any active delivery to finish...', flush=True)
    fcntl.flock(lock, fcntl.LOCK_EX)
    if target.read_bytes() == data:
        print('refresh: already up to date; nothing changed')
    else:
        fd, tmp = tempfile.mkstemp(prefix='.submit-refresh-', dir='.')
        try:
            with os.fdopen(fd, 'wb') as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            os.chmod(tmp, stat.S_IMODE(target.stat().st_mode))
            os.replace(tmp, target)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        print('refresh: updated submit.py to the reviewed client (/batch confirmation + daily self-update)')
print('refresh: tokens, cron, downloads and pending batches preserved; next delivery uses the update')
PY
