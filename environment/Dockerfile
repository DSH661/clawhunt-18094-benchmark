# Harbor environment image — reference only (not executed on the authoring host: no Docker).
# Authoring/verification host used native Python 3.12.12 (venv312) + PostgreSQL 16.10 instead.
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends postgresql-16 postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace
COPY task/initial/ /workspace/
RUN pip install --no-cache-dir -r requirements.txt

ENV PYTHONUTF8=1 \
    EMR_DB_HOST=db \
    EMR_DB_PORT=5432 \
    EMR_DB_USER=postgres \
    EMR_DB_PASSWORD="" \
    EMR_DB_NAME=emr_dev \
    EMR_DEBUG=0
EXPOSE 8000

# The database service (db) must be reachable before migrate/seed; see docker-compose.yml in task/initial.
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py runserver 0.0.0.0:8000 --noreload"]
