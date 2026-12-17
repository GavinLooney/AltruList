# Truly web service. NOT deployed anywhere yet; for staging/production after owner approval.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 ALTRULIST_ENV=production PORT=8765
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY scripts ./scripts
RUN pip install --no-cache-dir ".[ai]" && useradd -m truly && mkdir -p /data && chown truly /data
USER truly
# All persistent state (accounts, saved items, applications, caches, usage and audit logs) lives under
# /data/data/local: mount a persistent disk at /data. The container filesystem is otherwise disposable.
WORKDIR /data
# Secrets come from the host's secret manager as environment variables, never from the image.
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8765')+'/healthz')"
CMD ["sh", "-c", "python -m altrulist.web --host 0.0.0.0 --port ${PORT} --live --scheduler ${TRULY_EXTRA_ARGS}"]
