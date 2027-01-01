FROM python:3.12-slim

WORKDIR /workspace
COPY requirements.txt /workspace/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY . /workspace

ENV PYTHONUNBUFFERED=1
EXPOSE 8000

CMD ["sh", "-c", "python manage.py migrate --noinput && python scripts/seed.py && python manage.py runserver 0.0.0.0:8000"]
