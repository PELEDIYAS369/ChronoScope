#!/usr/bin/env bash
# deploy/docker on a real Docker: start, survive a kill, back up while running, lose the store, restore, go on.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../../.." && pwd); w=$(mktemp -d)
[ ! -e "$repo/deploy/docker/secrets.env" ] || { echo "deploy/docker/secrets.env exists; not overwriting it"; exit 1; }
mkdir -p "$w"/{config,data,backups,certs}
cp "$repo"/examples/pilot/demosat.{yaml,csv} "$w/config/"
export SATELLITE=demosat CONFIG_DIR=$w/config DATA_DIR=$w/data BACKUP_DIR=$w/backups INTERVAL=5
export RUN_AS="$(id -u):$(id -g)" LISTEN_ON=127.0.0.1:18787
echo "CHRONOSCOPE_HOOK_TOKEN=0123456789abcdef-test" > "$repo/deploy/docker/secrets.env"
cd "$repo/deploy/docker"
trap 'c=$?; [ $c = 0 ] || docker compose logs --tail 40; docker compose down -t 20; rm -f secrets.env; exit $c' EXIT
until_ok() { for _ in $(seq 60); do if "$@" >/dev/null 2>&1; then return 0; fi; sleep 2; done; echo "never succeeded: $*"; return 1; }
page() { curl -fsS --noproxy '*' -H "Authorization: Bearer 0123456789abcdef-test" "http://127.0.0.1:18787/health"; }

docker compose up -d ${COMPOSE_BUILD---build}
until_ok page; echo "web page: watch is running"
until_ok sh -c "docker compose logs listen | grep -q 'told when live mode stops'"; echo "the web page reads the mapping file"
docker compose exec -T watch python -c "import pg8000, kafka, paho.mqtt.client"; echo "database and stream readers are in the image"

old=$(docker inspect -f '{{.State.StartedAt}}' "$(docker compose ps -q watch)")
docker compose exec -T watch python -c "import os, signal; os.kill(1, signal.SIGTERM)"
until_ok sh -c "[ \"\$(docker inspect -f '{{.State.StartedAt}}' \$(docker compose ps -q watch))\" != '$old' ]"
until_ok page; echo "started again after its process ended"

docker compose run --rm -T backup
# sed reads to the end; after head -1 closes the pipe, docker compose exec can end with 255
before=$(docker compose exec -T watch chronoscope pilot check --store /data/store | sed -n 1p)
docker compose stop -t 30
mv "$w/data/store" "$w/lost"
docker compose run --rm -T --no-deps -v "$w/backups:/backups:ro" watch pilot restore "/backups/$(ls "$w/backups")" --store /data/store
docker compose up -d
until_ok page
[ "$(docker compose exec -T watch chronoscope pilot check --store /data/store | sed -n 1p)" = "$before" ]
echo "restored and running: $before"

openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=localhost -addext subjectAltName=DNS:localhost \
  -keyout "$w/certs/server.key" -out "$w/certs/server.pem" 2>/dev/null
export CERT_DIR=$w/certs
printf 'CHRONOSCOPE_TLS_CERT=/certs/server.pem\nCHRONOSCOPE_TLS_KEY=/certs/server.key\n' >> secrets.env
docker compose up -d --force-recreate listen
until_ok curl -fsS --noproxy '*' --cacert "$w/certs/server.pem" -H "Authorization: Bearer 0123456789abcdef-test" https://localhost:18787/health
if page 2>/dev/null; then echo "http should not answer"; exit 1; fi
echo "web page over https"
