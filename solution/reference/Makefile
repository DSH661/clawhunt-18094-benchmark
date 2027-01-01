PY ?= python

migrate:
	$(PY) manage.py migrate --noinput

seed:
	$(PY) scripts/seed.py

test:
	$(PY) manage.py test tests.legacy -v 1

run:
	$(PY) manage.py runserver 0.0.0.0:8000
