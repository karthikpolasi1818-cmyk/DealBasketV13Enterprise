#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
[[ $# == 1 && -s "$1" ]] || { echo 'Usage: ./restore-new-cloud-db.sh /private/path/postgres.dump'; exit 1; }
dump="$(realpath "$1")"
dc=(docker compose --env-file .env.public -f compose.public.yaml)
"${dc[@]}" up -d --wait db redis
exists=$("${dc[@]}" exec -T db psql -U dealbasket -d postgres -Atc "SELECT count(*) FROM pg_database WHERE datname='dealbasket'")
[[ "$exists" == 0 ]] || { echo 'Database exists; refusing overwrite or merge.'; exit 1; }
read -rp 'Restore private snapshot to NEW cloud database (type RESTORE): ' ans
[[ "$ans" == RESTORE ]] || exit 1
"${dc[@]}" exec -T db createdb -U dealbasket -T template0 dealbasket
# Restore is transactionally all-or-nothing; no destructive flags.
"${dc[@]}" exec -T db pg_restore -U dealbasket -d dealbasket --no-owner --no-privileges --single-transaction --exit-on-error < "$dump"
"${dc[@]}" exec -T db psql -U dealbasket -d dealbasket -c "SELECT 'users' AS relation,count(*) FROM users UNION ALL SELECT 'orders',count(*) FROM orders UNION ALL SELECT 'listings',count(*) FROM listings;"
echo 'Compare counts against the frozen source at cutover. No traffic switched. Keep original database.'
