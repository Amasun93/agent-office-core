FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AGENT_OFFICE_HOST=0.0.0.0 \
    AGENT_OFFICE_PORT=3100

WORKDIR /app

COPY . /app

RUN mkdir -p /app/data /app/custom_addons

EXPOSE 3100

VOLUME ["/app/data", "/app/custom_addons"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3100/api/health', timeout=3)" || exit 1

CMD ["python", "server.py", "--host", "0.0.0.0", "--port", "3100"]
