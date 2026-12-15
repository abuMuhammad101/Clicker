#!/bin/sh
# Container start: bring the database schema up to date, then serve.
# (Render's free plan has no separate pre-deploy step, so migrations run here.)
set -e
cd /app/backend
python manage.py migrate --noinput
exec gunicorn config.wsgi:application \
    --bind "0.0.0.0:${PORT:-8000}" \
    --workers "${WEB_CONCURRENCY:-2}" \
    --timeout 60 \
    --access-logfile -
