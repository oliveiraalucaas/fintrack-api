#!/bin/sh
set -e

# Aplica as migrações pendentes antes de subir a API.
alembic upgrade head

exec "$@"
