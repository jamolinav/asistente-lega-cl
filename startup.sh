#!/usr/bin/env bash
# Comando de arranque del App Service (Linux). Se configura con:
#   az webapp config set ... --startup-file "startup.sh"
set -e

# Migraciones + estáticos (la BD del VPS ya tiene el esquema → migrate es no-op salvo
# migraciones nuevas). Para multi-instancia, mueve 'migrate' a un paso de release.
python manage.py migrate --noinput
python manage.py collectstatic --noinput

# ASGI con uvicorn workers (chat async / long-poll). timeout alto para el long-poll.
exec gunicorn config.asgi:application \
  -k uvicorn.workers.UvicornWorker \
  --bind=0.0.0.0:8000 \
  --workers 2 \
  --timeout 600
