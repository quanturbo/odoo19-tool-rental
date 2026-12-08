#!/bin/bash
set -euo pipefail

DB="tool_rental_test_$(date +%s)"

drop_test_db() {
    LC_ALL=C.UTF-8 PGPASSWORD="$PASSWORD" dropdb -h "$HOST" -p "$PORT" -U "$USER" --if-exists "$DB" \
        || echo "Could not drop test database $DB" >&2
}
trap drop_test_db EXIT

# The main config pins dbfilter to the production database, which would hide
# the throwaway database from the HTTP tests.
set +e
/entrypoint.sh odoo -d "$DB" --db-filter="^$DB\$" \
    -i tool_rental --test-enable --test-tags /tool_rental \
    --stop-after-init --workers=0 --max-cron-threads=0 \
    --data-dir=/tmp/odoo-test --log-level=test
rc=$?
set -e

if [ "$rc" -eq 0 ]; then
    echo "tool_rental tests passed"
else
    echo "tool_rental tests failed (exit code $rc)" >&2
fi
exit "$rc"
