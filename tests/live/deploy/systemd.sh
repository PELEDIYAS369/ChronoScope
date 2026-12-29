#!/usr/bin/env bash
# deploy/systemd on a real systemd, following docs/OPERATIONS.md: start, survive a kill, back up, restore, go on.
# Changes the computer (user, /opt, /etc, units): for throwaway machines only.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../../.." && pwd); s=/var/lib/chronoscope/demosat
trap 'c=$?; [ $c = 0 ] || sudo journalctl -u "chronoscope-*" --no-pager | tail -60; exit $c' EXIT
until_ok() { for _ in $(seq 60); do if "$@" >/dev/null 2>&1; then return 0; fi; sleep 2; done; echo "never succeeded: $*"; return 1; }
cs() { sudo -u chronoscope /opt/chronoscope/bin/chronoscope pilot "$@"; }
page() { curl -fsS -H "Authorization: Bearer 0123456789abcdef-test" "http://127.0.0.1:18787/health"; }

sudo useradd --system --home-dir /var/lib/chronoscope --shell /usr/sbin/nologin chronoscope
sudo python3 -m venv /opt/chronoscope
sudo /opt/chronoscope/bin/pip install -q "$repo"
sudo install -d -m 750 -o root -g chronoscope /etc/chronoscope
sudo install -d -m 750 -o chronoscope -g chronoscope /var/backups/chronoscope
sudo install -m 640 -o root -g chronoscope "$repo"/examples/pilot/demosat.{yaml,csv} /etc/chronoscope/
printf 'CHRONOSCOPE_HOOK_TOKEN=0123456789abcdef-test\nCHRONOSCOPE_PORT=18787\nCHRONOSCOPE_INTERVAL=5\n' | sudo tee /etc/chronoscope/demosat.env >/dev/null
sudo chmod 600 /etc/chronoscope/demosat.env
sudo cp "$repo"/deploy/systemd/chronoscope-* /etc/systemd/system/
# the daily backup half a day from now, so that it never comes in the middle of this test
sudo mkdir -p /etc/systemd/system/chronoscope-backup@demosat.timer.d
printf '[Timer]\nOnCalendar=\nOnCalendar=*-*-* %s:00\n' "$(date -d '+12 hours' +%H:%M)" | sudo tee /etc/systemd/system/chronoscope-backup@demosat.timer.d/later.conf >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now chronoscope-watch@demosat chronoscope-listen@demosat chronoscope-backup@demosat.timer
until_ok page; echo "web page: watch is running"
until_ok sh -c 'sudo journalctl -u chronoscope-listen@demosat --no-pager | grep -q "told when live mode stops"'; echo "the web page reads the mapping file"

sudo systemctl kill -s KILL chronoscope-watch@demosat
until_ok sh -c '[ "$(systemctl show -p NRestarts --value chronoscope-watch@demosat)" -ge 1 ]'
until_ok page; echo "started again after a kill"

sudo systemctl start chronoscope-backup@demosat
before=$(cs check --store $s | sed -n 1p)
sudo systemctl stop chronoscope-watch@demosat chronoscope-listen@demosat
if cs status --store $s; then echo "status should say stopped"; exit 1; fi
sudo mv $s $s.lost
cs restore "$(sudo sh -c 'ls /var/backups/chronoscope/*.zip')" --store $s
sudo systemctl start chronoscope-watch@demosat chronoscope-listen@demosat
until_ok page
[ "$(cs check --store $s | sed -n 1p)" = "$before" ]
echo "restored and running: $before"

sudo "$repo/deploy/systemd/update.sh"
until_ok page
[ "$(sudo sh -c 'ls /var/backups/chronoscope/*.zip' | wc -l)" = 2 ]
[ "$(cs check --store $s | sed -n 1p)" = "$before" ]
echo "updated after a backup, same data"

t=/etc/chronoscope/tls; sudo install -d -m 750 -o root -g chronoscope $t
sudo openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=localhost -addext subjectAltName=DNS:localhost \
  -keyout $t/server.key -out $t/server.pem 2>/dev/null
sudo chown root:chronoscope $t/server.pem $t/server.key; sudo chmod 640 $t/server.pem $t/server.key
printf 'CHRONOSCOPE_TLS_CERT=%s/server.pem\nCHRONOSCOPE_TLS_KEY=%s/server.key\nCHRONOSCOPE_HOST=0.0.0.0\n' $t $t | sudo tee -a /etc/chronoscope/demosat.env >/dev/null
sudo systemctl restart chronoscope-listen@demosat
until_ok sudo curl -fsS --cacert $t/server.pem -H "Authorization: Bearer 0123456789abcdef-test" https://localhost:18787/health
if page 2>/dev/null; then echo "http should not answer"; exit 1; fi
echo "web page over https"
