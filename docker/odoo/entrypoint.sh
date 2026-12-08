#!/bin/bash
set -euo pipefail

: "${HOST:=${DB_PORT_5432_TCP_ADDR:=db}}"
: "${PORT:=${DB_PORT_5432_TCP_PORT:=5432}}"
: "${USER:=${DB_ENV_POSTGRES_USER:=${POSTGRES_USER:=odoo}}}"
: "${PASSWORD:=${DB_ENV_POSTGRES_PASSWORD:=${POSTGRES_PASSWORD:=odoo}}}"
export HOST PORT USER PASSWORD

if [ -z "${ODOO_MASTER_PASSWORD:-}" ]; then
    echo "ODOO_MASTER_PASSWORD is not set, check your .env file" >&2
    exit 1
fi

# The credentials go into a private copy of the config: the stock entrypoint passes
# the ones it does not find there as command line arguments, which ps shows to everyone.
RUNTIME_RC=/tmp/odoo.conf
cp /etc/odoo/odoo.conf "$RUNTIME_RC"
chmod 600 "$RUNTIME_RC"
{
    echo
    echo "admin_passwd = $ODOO_MASTER_PASSWORD"
    echo "db_host = $HOST"
    echo "db_port = $PORT"
    echo "db_user = $USER"
    echo "db_password = $PASSWORD"
} >> "$RUNTIME_RC"
export ODOO_RC="$RUNTIME_RC"

if [ $# -gt 0 ]; then
    exec /entrypoint.sh "$@"
fi

DB_NAME=odoo
ONE_OFF=(--no-http --workers=0 --max-cron-threads=0)

wait-for-psql.py --timeout=60

query() {
    LC_ALL=C.UTF-8 PGPASSWORD="$PASSWORD" psql -h "$HOST" -p "$PORT" -U "$USER" -d "$DB_NAME" \
        -tAc "$1" 2>/dev/null || true
}

module_state=$(query "SELECT state FROM ir_module_module WHERE name = 'tool_rental'")
if [ "$module_state" != "installed" ]; then
    echo "Installing tool_rental into database $DB_NAME"
    /entrypoint.sh odoo -d "$DB_NAME" -i tool_rental --load-language=uk_UA \
        --stop-after-init "${ONE_OFF[@]}"
fi

# Repeated until it has succeeded once, so an interrupted first start is finished on the next one.
# After that never again: what is changed later in Odoo itself must survive restarts.
# report.url is the trace of a bootstrap that ran before the marker existed.
bootstrap_done=$(query "SELECT count(*) FROM ir_config_parameter
    WHERE key IN ('tool_rental.bootstrap_done', 'report.url')")
if [ "${bootstrap_done:-0}" = "0" ]; then
    echo "Applying the initial settings to database $DB_NAME"
    /entrypoint.sh odoo shell -d "$DB_NAME" "${ONE_OFF[@]}" < /opt/tool_rental/bootstrap.py
fi

exec /entrypoint.sh odoo
