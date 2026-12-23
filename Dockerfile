FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements*.txt /app/backend/
RUN pip install --no-cache-dir -r /app/backend/requirements-enterprise.txt
COPY backend/app /app/backend/app
COPY backend/tests /app/backend/tests
COPY web/public /app/web/public
RUN mkdir -p /app/backend/data && useradd --uid 10001 --create-home dealbasket && chown -R dealbasket:dealbasket /app
USER dealbasket
WORKDIR /app/backend
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/backend
EXPOSE 8011
HEALTHCHECK --interval=20s --timeout=5s --start-period=30s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8011/api/ready', timeout=4)"
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8011","--workers","1","--no-access-log"]
