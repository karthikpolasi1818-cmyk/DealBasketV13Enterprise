#!/bin/sh
set -eu
# Runs solely in the unique disposable QA service.
pg_dump -U dealbasket -d dealbasket_qa -Fc -f /tmp/qa-backup.dump
pg_restore -l /tmp/qa-backup.dump >/dev/null
createdb -U dealbasket dealbasket_qa_restore
pg_restore --exit-on-error -U dealbasket -d dealbasket_qa_restore /tmp/qa-backup.dump
count="$(psql -U dealbasket -d dealbasket_qa_restore -Atc "SELECT count(*) FROM stores WHERE name='QA store'")"
test "$count" = 1
receipt="$(psql -U dealbasket -d dealbasket_qa_restore -Atc "SELECT count(*) FROM migration_receipts")"
test "$receipt" = 1
echo "PASS: disposable PostgreSQL backup and restore with migrated store and receipt"
