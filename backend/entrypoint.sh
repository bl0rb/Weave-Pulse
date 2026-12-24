#!/bin/sh
set -e

db_target=$(python - <<'PY'
import sys

from sqlalchemy.engine import make_url

from app.core.config import settings

try:
    url = make_url(settings.database_url)
except Exception as e:
    print(f"WARN: could not parse PULSE_DATABASE_URL ({e}); skipping postgres wait.", file=sys.stderr)
    sys.exit(0)

if not url.host:
    print("WARN: PULSE_DATABASE_URL has no host (e.g. sqlite); skipping postgres wait.", file=sys.stderr)
    sys.exit(0)

print(f"{url.host} {url.port or 5432}")
PY
)

if [ -n "$db_target" ]; then
  db_host=$(echo "$db_target" | cut -d' ' -f1)
  db_port=$(echo "$db_target" | cut -d' ' -f2)
  trap 'exit 143' TERM INT
  echo "Waiting for postgres at $db_host:$db_port..."
  until python - "$db_host" "$db_port" <<'PY'
import sys, socket
host = sys.argv[1]
port = int(sys.argv[2])
try:
    s = socket.create_connection((host, port), timeout=2)
    s.close()
except Exception as e:
    print(f"Not ready: {e}", file=sys.stderr)
    sys.exit(1)
PY
  do
    sleep 1
  done
  trap - TERM INT
  echo "Postgres is ready."
fi

if [ "$#" -gt 0 ]; then
  exec "$@"
fi

if [ "${RUN_ALEMBIC_ON_STARTUP:-true}" = "true" ]; then
  python - <<'PY'
import sys

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from app.core.db import engine

script = ScriptDirectory.from_config(Config("alembic.ini"))
known = {revision.revision for revision in script.walk_revisions()}
with engine.connect() as connection:
    current = MigrationContext.configure(connection).get_current_heads()
for revision in current:
    if revision not in known:
        sys.exit(
            f"ERROR: database revision '{revision}' is unknown to this image; a newer version has migrated the "
            "database. Use the newer image, or back up the database and run "
            f"'alembic downgrade {script.get_current_head()}' with the newer image first, or set "
            "RUN_ALEMBIC_ON_STARTUP=false if this version works with the migrated schema."
        )
PY
  echo "Running alembic migrations..."
  alembic upgrade head
else
  echo "Skipping Alembic migrations at startup (RUN_ALEMBIC_ON_STARTUP=false)."
fi

echo "Starting server..."
exec uvicorn app.main:app --no-proxy-headers --host 0.0.0.0 --port 8000 --timeout-keep-alive 75
