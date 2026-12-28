#!/usr/bin/env bash
# Puts another version of ChronoScope under the systemd services: a backup of every store, the program, the units, a restart.
#   sudo NEW_COPY/deploy/systemd/update.sh              update to the version of the copy that this file is in
#   sudo NEW_COPY/deploy/systemd/update.sh OLD_COPY     go back to the version in another copy
# Settings, secrets, data and tokens stay as they are. If a step fails before the restart, the version that runs goes on running.
set -euo pipefail
copy=$(cd "${1:-$(dirname "$0")/../..}" && pwd)
app=/opt/chronoscope/bin stores=/var/lib/chronoscope backups=/var/backups/chronoscope
[ "$(id -u)" = 0 ] || { echo "Run it with sudo"; exit 1; }
[ -x $app/chronoscope ] || { echo "ChronoScope is not installed in /opt/chronoscope yet: docs/OPERATIONS.md"; exit 1; }
[ -f "$copy/pyproject.toml" ] || { echo "$copy is not a copy of ChronoScope"; exit 1; }
mapfile -t units < <(systemctl list-units --all --plain --no-legend 'chronoscope-watch@*' 'chronoscope-listen@*' | awk '$3 == "active" || $3 == "activating" {print $1}')

echo "1. Backup"
for yaml in /etc/chronoscope/*.yaml; do   # not every folder: a store that was moved away after damage has no mapping file
  store=$stores/$(basename "$yaml" .yaml)
  [ -e "$store/meta.json" ] || continue
  runuser -u chronoscope -- $app/chronoscope pilot backup --store "$store" --out $backups
done

echo "2. Install"
before=$($app/chronoscope --version)
$app/pip install -q --disable-pip-version-check "$copy[postgres,kafka,mqtt]"
$app/pip install -q --disable-pip-version-check --force-reinstall --no-deps "$copy"   # pip keeps a program with the same number
cp "$copy"/deploy/systemd/chronoscope-* /etc/systemd/system/
systemctl daemon-reload
echo "   $before -> $($app/chronoscope --version)"

echo "3. Restart"
[ ${#units[@]} = 0 ] || systemctl restart "${units[@]}"
bad=0
for u in ${units[@]+"${units[@]}"}; do
  case $u in chronoscope-watch@*) ;; *) continue ;; esac
  name=${u#chronoscope-watch@}; name=${name%.service}
  said="no answer"
  for _ in $(seq 60); do   # a round may take a while
    sleep 2
    started=$(systemctl show -p ActiveEnterTimestamp --value "$u")
    if said=$(runuser -u chronoscope -- $app/chronoscope pilot status --store "$stores/$name" --json 2>&1) \
      && [ "$(date -d "$(sed -n 's/^ "started": "\(.*\)".*/\1/p' <<<"$said")" +%s)" -ge $(($(date -d "$started" +%s) - 1)) ] \
      && grep -q '^ "round_ended": "' <<<"$said"; then echo "   $name: live mode runs"; continue 2; fi
  done
  bad=1; echo "   $name: live mode does not run well. See: journalctl -u $u"
done
[ $bad = 0 ] || { echo "To go back: sudo $0 FOLDER_OF_THE_OLD_COPY"; exit 1; }
