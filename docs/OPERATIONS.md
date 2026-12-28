# Running ChronoScope day and night

For whoever keeps ChronoScope running for a team: start it so that it comes back by itself, watch it, back it up,
bring it back after a failure, upgrade it. First get a mapping file that passes `pilot try`
([PILOT_QUICKSTART.md](PILOT_QUICKSTART.md), steps 1 to 4).

> **Tested:** every change runs the three setups below on fresh machines (Linux for the first two, Windows Server for
> the third): start, restart after the process is killed, back up while it runs, lose the store, restore, go on. That
> uses invented data, not a team's own servers. Before a release, whole virtual computers are also restarted, lose their power, are updated and go
> back to the old version (DEC-072). There is no ready setup for macOS; the commands themselves are tested there.

One satellite = one mapping file, one store, one `pilot watch`. ChronoScope only reads from your ground system, so
stopping it never affects operations. Its alerts are not validated: keep your own alarms.

## Docker

From a copy of this repository:

```bash
cd deploy/docker
mkdir -p config data backups               # as the user it will run as, see RUN_AS
cp /path/to/mysat.yaml config/
cp secrets.env.example secrets.env && chmod 600 secrets.env     # then fill it in
echo "SATELLITE=mysat" > .env
echo "RUN_AS=$(id -u):$(id -g)" >> .env
docker compose up -d --build
docker compose ps                          # "healthy" after the first round
```

The web page is at `http://127.0.0.1:8787/`, for this computer only. For others, see
[Others on the network](#others-on-the-network).
More settings for `.env`: `INTERVAL` (seconds, 60), `KEEP_BACKUPS` (14), `CONFIG_DIR`, `DATA_DIR`, `BACKUP_DIR` (put
this one on another disk), `LISTEN_ON` (`127.0.0.1:8787`), `CERT_DIR` (`./certs`). Telemetry files that the mapping file reads must be under
`config/`, or added as another volume.

Nightly backup, in `crontab -e`:

```
30 2 * * * cd /path/to/deploy/docker && docker compose run --rm -T backup >> backup.log 2>&1
```

## Linux service (systemd)

```bash
sudo useradd --system --home-dir /var/lib/chronoscope --shell /usr/sbin/nologin chronoscope
sudo python3 -m venv /opt/chronoscope
sudo /opt/chronoscope/bin/pip install "chronoscope[postgres,kafka,mqtt] @ https://github.com/PELEDIYAS369/ChronoScope/archive/refs/tags/v0.5.2.zip"
sudo install -d -m 750 -o root -g chronoscope /etc/chronoscope
sudo install -d -m 750 -o chronoscope -g chronoscope /var/backups/chronoscope
sudo install -m 640 -o root -g chronoscope mysat.yaml /etc/chronoscope/
sudo install -m 600 deploy/docker/secrets.env.example /etc/chronoscope/mysat.env     # then fill it in
sudo cp deploy/systemd/chronoscope-* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now chronoscope-watch@mysat chronoscope-listen@mysat chronoscope-backup@mysat.timer
```

Install a numbered release, not `main`, so that a reinstall gives the same program. The store is
`/var/lib/chronoscope/mysat`, the log is `journalctl -u chronoscope-watch@mysat`. `mysat.env` may also set
`CHRONOSCOPE_INTERVAL`, `CHRONOSCOPE_KEEP_BACKUPS` and, with several satellites, a `CHRONOSCOPE_PORT` for each.
The services can read files under `/home` only where the `chronoscope` user may.

## Windows

You need Python 3.11 or newer, installed **for all users**. In PowerShell opened as administrator, from a copy of this
repository (a numbered release):

```powershell
powershell -ExecutionPolicy Bypass -File deploy\windows\install.ps1 -Name mysat -Config C:\work\mysat.yaml
```

It installs ChronoScope into `C:\ProgramData\ChronoScope` and makes three scheduled tasks, in Task Scheduler under
`ChronoScope`: live mode and the web page start with Windows, without anyone signed in, and start again within about a
minute when they end; a backup runs every night at 02:30. At the end it says whether live mode runs, and where the web
page, its token and the log are.

- **Settings:** `-Interval`, `-Port` (another one for each satellite), `-Keep`, `-BackupAt`, `-BackupDir` (best on another
  disk). Give the same ones again when you update.
- **Passwords and tokens:** `C:\ProgramData\ChronoScope\config\mysat.env`. The mapping file is copied beside it, so change
  the copy, and use full paths in it. Only administrators can open the folder.
- **Your telemetry files:** the tasks run as LOCAL SERVICE, an account with few rights. It must be allowed to read them, and
  it cannot reach most network shares.
- **Stop and start:**

  ```powershell
  Get-ScheduledTask -TaskPath \ChronoScope\ -TaskName mysat-watch, mysat-listen | Disable-ScheduledTask | Stop-ScheduledTask
  Get-ScheduledTask -TaskPath \ChronoScope\ -TaskName mysat-watch, mysat-listen | Enable-ScheduledTask | Start-ScheduledTask
  ```

  Only stopping is not enough: a task that is not disabled starts again within a minute. Stopping ends the program at
  once, so `pilot status` then says late, not stopped. The store is built to survive that.
- **After two power cuts in a row** Windows can stop at "It looks like Windows didn't load correctly" and wait for somebody to press a button, and nothing
  runs until then. On a computer that nobody sits at, `bcdedit /set '{current}' bootstatuspolicy ignoreallfailures` in PowerShell as administrator makes it start
  anyway; `bcdedit /deletevalue '{current}' bootstatuspolicy` undoes it. Ask whoever looks after the computer first: Windows then no longer offers its repair by itself, and
  security software may report the command, since malware uses it too.
- **Remove:** `deploy\windows\uninstall.ps1 -Name mysat` removes the tasks and keeps the data.

## Watch the watcher

- `chronoscope pilot status --store STORE --max-data-age 3h` exits with 0 only when live mode runs and data are fresh;
  `GET /health?max_data_age=3h` (with a token) answers 200 or 503. Point your monitoring at one of them.
- `send: [problems]` on a `notify` target tells the team when the data cannot be read or stop arriving
  ([quickstart](PILOT_QUICKSTART.md)). The web page's service sends the same targets a message when live mode itself is down:
  a few minutes after it died, after an hour in one round or without finishing one, and an hour after somebody stopped it without starting
  it again. It also tells when less than 5% of the store's disk is free (or less than
  20 GB on a large disk), when the newest backup is over two days old, and when the web page's certificate expires within 14 days. It
  repeats each once a day and says when it is over. If the whole computer or its network is down, no message
  comes, so for a satellite that matters use the monitor above as well.
- All three setups restart a process that **ended**. One that hangs is not restarted: it shows as late, or as unhealthy
  in Docker, after an hour in one round.
- Watch the free disk space. The store grows for as long as it runs, unless `keep_data` in the mapping file says how long
  to keep samples ([settings](PILOT_QUICKSTART.md)). Make a backup before you switch it on: what it deletes does not come back.
- If you make backups another way, remove `--backups` and its folder from the web page's service, or it tells you every day that
  there are none.
- Why a backup failed: `systemctl --failed`, or the last lines of `backup.log`
  (Windows: `logs\mysat-backup.log`).

## Others on the network

The web page starts for this computer only, over http. Before anybody opens it from another computer, give it a certificate
for this computer's name from your organisation's authority, so that tokens and answers cross the network encrypted. Put these in
`secrets.env` (Docker) or `mysat.env` (Linux service, Windows) and restart the web page:

```
CHRONOSCOPE_TLS_CERT=/etc/chronoscope/tls/chronoscope.pem
CHRONOSCOPE_TLS_KEY=/etc/chronoscope/tls/chronoscope.key
CHRONOSCOPE_HOST=0.0.0.0
```

- **Certificate:** a PEM file, followed by any intermediate certificates. A key with a passphrase needs
  `CHRONOSCOPE_TLS_KEY_PASSWORD` too. The account that runs the web page must be able to read both files, and nobody else the key:
  `chown root:chronoscope` and `chmod 640` on Linux. On Windows, put them in `C:\ProgramData\ChronoScope\config`.
- **Docker:** put both files in `deploy/docker/certs/` (or set `CERT_DIR` in `.env`) and name them as `/certs/...`. Leave
  `CHRONOSCOPE_HOST` out and set `LISTEN_ON=0.0.0.0:8787` in `.env`. After a change run `docker compose up -d --force-recreate listen`.
- **Renewal:** replace both files. The running page takes them over within about a minute. If they cannot be used, it keeps the old
  certificate and says so in its log.
- **Then** open `https://NAME:8787/`, with the name in the certificate. Plain http no longer answers, also for your monitoring,
  Grafana and Open MCT. On this computer use `https://localhost:8787/` only if the certificate lists that name.
- Open the port in the computer's firewall, only for the networks that need it. An https proxy in front works as well.

## People come and go

Give each person their own token with `chronoscope pilot people --store STORE --add "NAME"`, and take it back with
`--remove "NAME"`; the running listener follows at once. Run it as the account that owns the store (`sudo -u chronoscope`
with systemd, `docker compose exec` with Docker). If someone who knew the secret in `CHRONOSCOPE_HOOK_TOKEN` leaves, change that too.

## Back up

```bash
chronoscope pilot backup --store STORE --out /other/disk/backups --keep 14
```

Live mode keeps running. The result is one zip per backup, which holds one consistent state of the store: samples,
marked anomalies, answers, alerts, and the reports and packages kept in the store. It is read back and checked
before older ones are deleted, and `--keep` deletes only backups of that same store folder. When there is no
room, nothing is made and nothing is deleted.

**Not in it:** the mapping file and the passwords (keep a copy of `config/` or `/etc/chronoscope`), reports
written elsewhere with `--out`, and the tokens of people: an old backup would let someone back in who was removed
since, so give new ones after a restore. **It is not encrypted**: it holds your telemetry, so protect the folder and delete
the backups when you delete the data. Copy backups to another computer; one on the same disk is lost with it.

## Restore

Stop live mode, move the broken store away (do not delete it yet), restore, start again:

```bash
sudo systemctl stop chronoscope-watch@mysat chronoscope-listen@mysat
sudo mv /var/lib/chronoscope/mysat /var/lib/chronoscope/mysat.broken
sudo -u chronoscope /opt/chronoscope/bin/chronoscope pilot restore /var/backups/chronoscope/mysat-TIME.zip --store /var/lib/chronoscope/mysat
sudo systemctl start chronoscope-watch@mysat chronoscope-listen@mysat
```

With Docker:

```bash
docker compose stop
mv data/store data/store.broken
docker compose run --rm --no-deps -v "$PWD/backups:/backups:ro" watch pilot restore /backups/store-TIME.zip --store /data/store
docker compose up -d
```

On Windows, as administrator: stop the tasks as above, then

```powershell
cd C:\ProgramData\ChronoScope
Move-Item stores\mysat stores\mysat.broken
app\Scripts\chronoscope.exe pilot restore backups\mysat-TIME.zip --store stores\mysat
```

and start them again.

`pilot restore` checks every file and never writes into a folder that is not empty. What arrived after the backup:

| Source | After a restore |
|---|---|
| Files, InfluxDB, PostgreSQL, Yamcs | Read again by the next round, if the source still has it |
| Kafka | Kafka remembers a later place than the restored store. Before starting, set the group back to the backup's time: `kafka-consumer-groups.sh --bootstrap-server HOST:9092 --group chronoscope --topic TOPIC --reset-offsets --to-datetime 2026-03-01T02:00:00.000 --execute`. Messages read twice do no harm |
| MQTT | Lost; the broker does not keep messages that were already delivered |

Marks and alerts made after the backup are gone; mark those times again. A message to Slack or e-mail that was
still waiting when the backup was made can be sent a second time.

**Practise it once** before you depend on it: restore into another folder and run `pilot check --store` on it.

## Upgrade

Read [CHANGELOG.md](../CHANGELOG.md) first: it says when something changes for you. Then get a copy of the new release beside the old one (keep the old copy) and run
one command from the new copy. Settings, passwords, data, tokens and open marks stay.

| Setup | Command |
|---|---|
| Linux service | `sudo deploy/systemd/update.sh` |
| Windows, as administrator | `powershell -ExecutionPolicy Bypass -File deploy\windows\install.ps1 -Name mysat` |
| Docker, in `deploy/docker` of your copy | `docker compose run --rm -T backup && git fetch --tags && git checkout vX.Y.Z && docker compose up -d --build` |

Each makes a backup, installs, starts again and, on Linux and Windows, says whether live mode runs. If the backup or the installation fails, the old version goes on. Live mode
is away for less than a minute or so, and reads what arrived meanwhile (MQTT excepted, see [Restore](#restore)).

**To go back**, use the old copy: `sudo NEW_COPY/deploy/systemd/update.sh OLD_COPY` on Linux, the old copy's `install.ps1` on Windows (from 0.5.1 or older, give `-Interval`, `-Port` and the
others again), `git checkout` of the old number and `docker compose up -d --build` with Docker. The data stay as they are. Only if the old version then says that the store "was written by a newer ChronoScope",
[restore](#restore) the backup that the update made.
