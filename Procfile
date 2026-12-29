release: python manage.py migrate --noinput
web: sh -c 'python manage.py collectstatic --noinput && exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers 3 --timeout 60'
worker: python manage.py run_spot_worker
cron: python manage.py prune_spot_history
