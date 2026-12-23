#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
[[ -f .env.public ]] || { echo 'Create private .env.public from .env.public.example'; exit 1; }
chmod 600 .env.public
# No existing local compose project is targeted.
dc=(docker compose --env-file .env.public -f compose.public.yaml)
# Validate privately without printing credentials.
python3 - <<'PY'
import re
from pathlib import Path
e={}
for line in Path('.env.public').read_text().splitlines():
 if line.strip() and not line.lstrip().startswith('#'):
  k, v = line.split('=',1);e[k]=v
for k in ('DB_PASSWORD','REDIS_PASSWORD','DEALBASKET_SECRET'):
 if not re.fullmatch(r'[0-9a-fA-F]{64,}',e.get(k,'')):raise SystemExit(f'{k} requires >=64 hex characters.')
if not re.fullmatch(r'[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+',e.get('DEALBASKET_DOMAIN','')):raise SystemExit('Set the real DNS hostname.')
if e.get('DEALBASKET_RELEASE_APPROVED')!='1':raise SystemExit('Explicit operator review required; do not approve until reviewed.')
for p in Path('public-policy').glob('*.html'):
 if 'REPLACE_' in p.read_text():raise SystemExit('Finalize and review the policy and deletion pages before exposure.')
PY
"${dc[@]}" config --quiet
"${dc[@]}" build api
docker run --rm --network none dealbasket-v20-public-api python tests/run_v17_suite.py
"${dc[@]}" up -d --wait db redis
if ! "${dc[@]}" exec -T db psql -U dealbasket -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='dealbasket'" | grep -qx 1; then
 echo 'No migrated database exists. Use restore-new-cloud-db.sh with the local backup FIRST.'
 exit 1
fi
# Never restore over a database, remove a volume, or unpause ordering.
"${dc[@]}" up -d --wait api proxy
echo 'Public candidate started with checkout paused. Verify exact HTTPS host, health, readiness and /api/v20/release externally.'
