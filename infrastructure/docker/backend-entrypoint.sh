#!/bin/sh
set -e
if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
  echo "Applying database migrations..."
  alembic upgrade head
  python /app/scripts/create_superadmin.py --from-env
fi
exec "$@"
