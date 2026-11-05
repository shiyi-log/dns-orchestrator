#!/bin/sh
set -eu

python backend/manage.py migrate --noinput
exec "$@"
