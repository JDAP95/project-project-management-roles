FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && groupadd -g 10001 app && useradd -u 10001 -g app -m app
COPY --chown=app:app . .
RUN mkdir -p /data /app/staticfiles && chown app:app /data /app/staticfiles
USER app
RUN DJANGO_SECRET_KEY=build-only-not-a-runtime-secret DJANGO_DEBUG=True python manage.py tailwind build && DJANGO_SECRET_KEY=build-only-not-a-runtime-secret DJANGO_DEBUG=True python manage.py collectstatic --noinput
EXPOSE 8000
CMD ["gunicorn", "base.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "2", "--access-logfile", "-", "--error-logfile", "-"]
