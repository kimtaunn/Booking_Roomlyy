#!/usr/bin/env bash
set -o errexit

pip install -r requirements.txt
python manage.py migrate --noinput --run-syncdb
python manage.py bootstrap_admin
python manage.py collectstatic --noinput
