# docker build -t chronoscope .
# docker run --rm -v "$PWD:/data" chronoscope pilot check --store /data/mysat_store
# To keep it running: deploy/docker/compose.yaml and docs/OPERATIONS.md
FROM python:3.12-slim
COPY pyproject.toml README.md LICENSE /app/
COPY src /app/src
RUN pip install --no-cache-dir "/app[postgres,kafka,mqtt]" && useradd --create-home chrono
# Log lines appear in "docker logs" at once, also the last ones before a crash
ENV PYTHONUNBUFFERED=1
USER chrono
WORKDIR /data
ENTRYPOINT ["chronoscope"]
