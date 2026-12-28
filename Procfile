release: python -m flask --app app db upgrade
web: gunicorn --worker-class gthread --workers 1 --threads 100 app:app