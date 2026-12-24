# ChronoScope threat model

**Scope:** the pilot kit (`chronoscope pilot ...`) as an operator would run it inside their own network,
including an air-gapped one. The research API server (`uvicorn src.chronoscope.api.app:app`) is covered
briefly at the end. **Date:** 2026-12-24. **Status:** written by the developer, who also checked the code against it on that day; no outside review yet.

This is a description of how the software is built and what it does and does not protect against. It is
not a certification or an audit.

## What ChronoScope holds and touches

| Asset | Where | Why it matters |
|---|---|---|
| Telemetry copies | The store folder (Parquet files + `meta.json`) | Mission data; may be sensitive or classified by the operator |
| Reports | `STORE/reports/*.html`, `.json`, `.md` | Summaries of anomalies |
| Credentials for the team's servers | Environment variables only; the mapping file names them | Read access to the ground segment |
| Alarm webhook token | `CHRONOSCOPE_HOOK_TOKEN` | Lets Grafana mark an anomaly |
| Audit log key | `CHRONOSCOPE_AUDIT_KEY` | Makes the research platform's audit log tamper-evident |

## How data flows

```
team's servers (InfluxDB, Yamcs, PostgreSQL/TimescaleDB, Kafka, MQTT)  --read-only-->  pilot ingest/watch
packet files + XTCE file, CSV/Parquet files                            --read------->  pilot ingest
Grafana alert webhook, POST /alarm  --bearer token-->  pilot listen (127.0.0.1:8787 by default)
                                                        |
                                                  store folder  -->  reports (local files)
                                                        |
                     notify targets (Slack, e-mail, webhook, Grafana, Yamcs), GET /answers
```

With a `notify` list (DEC-029), each answer (satellite name, anomaly time, top channel names, one-line
details, summary, report file name) is sent to the targets the operator names: Slack, e-mail (with the HTML
report attached), a webhook, Grafana, Yamcs. Nothing else is sent anywhere. There is no telemetry, update
check or licence server. The optional
space-weather step reads a Kp file the operator provides.

## Threats and what is done about each

| # | Threat | What ChronoScope does | What is left to the operator |
|---|---|---|---|
| 1 | ChronoScope changes or deletes ground-segment data | Every reader only reads. PostgreSQL sessions are set read-only (an INSERT was refused in EXP-020). Kafka uses its own consumer group; MQTT only subscribes. | Give it a read-only account anyway. |
| 2 | Credentials leak | Secrets come from environment variables named in the mapping file; never written to disk or printed. A password or token over an unencrypted link to another computer is refused. HTTP redirects are not followed (a redirect could carry a token elsewhere). | Protect the environment where it runs. |
| 3 | A hostile or broken XTCE file | Parsed with entity expansion and network access off (no XXE); unit test checks a file:// entity is not read. Unsupported constructs are refused, not guessed. | Use XTCE files from your own team. |
| 4 | Hostile or malformed packets/messages | Packet lengths are checked against the file; cut or garbage data stops that file with a count. JSON that does not parse is skipped and counted. MQTT buffer is capped (2,000,000 messages). | — |
| 5 | SQL injection through the mapping file | Table/column names must match `[A-Za-z_][A-Za-z0-9_$]*` and are quoted; values are bound parameters. | The mapping file is trusted configuration; keep it writable only by operators. |
| 6 | Script injection in reports (telemetry names/values) | All text placed in HTML reports is escaped. Reports load nothing from the internet, and each carries a content policy that lets no script run, should a name ever get past the escaping. In Slack and Grafana messages, names are shown as text, so they cannot become links or call everyone. A line break in a name cannot add a line to `alerts.log` or stop an e-mail. | A channel name that begins with `=` is written unchanged to `channels.csv`, to be copied from; a spreadsheet may take it for a formula. |
| 7 | Someone marks fake anomalies, or reads answers, through the listener | `pilot listen` binds to 127.0.0.1 unless told otherwise, needs a bearer token of 16+ characters (constant-time compare), limits bodies to 1 MB, refuses alarms older than 30 days. Each person can have their own token, full or read-only, stored as a SHA-256 hash and taken back alone (`pilot people`); `activity.jsonl` notes who did what, but whoever can write to the store can change it. | Give people their own tokens and keep the shared one for systems. If it must listen beyond this computer, give it a certificate (`--tls-cert`, `--tls-key`; TLS 1.2 or newer) or put an https proxy in front; without either it only warns. |
| 8 | Tampered install files | Offline bundle has SHA256SUMS over every file; install uses only those wheels (`pip --no-index`). | Get the SHA256SUMS file's own hash from the sender by a second channel. The bundle is **not signed** yet. |
| 9 | Vulnerable or copyleft dependencies | Each bundle carries a CycloneDX SBOM, a pip-audit report and a licence report made from a test install of that bundle. CI fails on GPL/AGPL packages in the default install. | Re-run pip-audit against newer advisories over time. |
| 10 | Store folder or a backup of it read by others | Plain files with the operating system's permissions; **not encrypted** by ChronoScope. | Put the store on an encrypted disk with access limited to operators. |
| 11 | Wrong conclusions from the tool | Reports say what was and was not validated; ranking points to channels, not causes; live alerts are labelled unvalidated (DEC-020, DEC-024). | Treat results as "where to look first". |
| 12 | Answers sent to the wrong place, or forged answers | Targets come only from the mapping file. Secret-bearing targets (Slack URL, webhook secret, tokens, SMTP password) need https/TLS except to this computer; no redirects followed. Webhooks can be HMAC-signed with a timestamp so the receiver can reject forgeries and replays. | Keep the mapping file writable only by operators; check signatures on the receiving side. |
| 13 | Dashboard token stolen from a browser or a Grafana data source | Dashboards can use a separate read-only token (`CHRONOSCOPE_READ_TOKEN`): it reads answers and the fleet view but cannot mark alarms. Grafana keeps it in encrypted `secureJsonData`, filled from the environment. Browser access from another address is off unless `--allow-origin` names it exactly (no wildcard); CORS is not a login, the token is still checked. `GET /fleet` drops store folder paths. | Give Open MCT and Grafana only the read-only token; serve the listener over HTTPS (`--tls-cert`, or a reverse proxy) when browsers on other computers use it. |
| 14 | Someone with a token overloads the computer or fills its disk | Bodies are limited to 1 MB. Evidence packages, which write files, need a full token, are made one at a time, and are refused when the disk is nearly full. | Take a token back if it is misused (`pilot people --remove`). |

## Known gaps

- Failed sign-ins are not counted or slowed down. Personal tokens are 256 random bits, so guessing one is hopeless; make the shared ones random too.
- The build checks on GitHub name the actions they use by version, not by an exact copy.
- No code signing of the bundle or the Docker image.
- The store and reports are not encrypted at rest.
- Tokens for the web page are full or read-only, nothing finer. On the computer itself, anyone who can run the command or read the folder sees everything.
- The research API server's `/dashboard`, `/map` and `/globe` pages and data endpoints are **not** behind the
  API key; run it only on a trusted network (names from outside are shown there as text), or not at all in operations. The pilot kit does not need it.
- TLS and SASL logins to PostgreSQL, Kafka and MQTT are tested on real servers with throwaway certificates, not on a team's own.
- No penetration test or outside review.

## Research API server (not needed for pilots)

Protected endpoints need `X-API-Key` matching `CHRONOSCOPE_API_KEYS` (constant-time compare; no keys set
means they refuse all requests). Cross-origin browser access is off unless `CHRONOSCOPE_CORS_ORIGINS` is set.
The audit log is a SHA-256 hash chain, HMAC-signed when `CHRONOSCOPE_AUDIT_KEY` is set.
