# Truly web service (NOT deployed anywhere yet; for staging/production after owner approval)
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 ALTRULIST_ENV=production
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[ai]" && useradd -m truly && mkdir -p /data && chown truly /data
USER truly
WORKDIR /data
# Secrets come from the host's secret manager as environment variables, never from the image.
EXPOSE 8765
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8765/healthz')"
CMD ["python", "-m", "altrulist.web", "--host", "0.0.0.0", "--port", "8765"]
