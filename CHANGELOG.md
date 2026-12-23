# Changes

Numbered releases, newest first. `chronoscope --version` says which one you have. How the results were tested, with
the failures, is in [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md).

Before 1.0, a new middle number (0.2 to 0.3) may change commands, settings or the store; the entry says so under
"Before you update". A new last number (0.2.0 to 0.2.1) only repairs.

## 0.2.0 (2026-12-23)

The first numbered release. Every copy before it called itself 0.1.0.

**What it does.** Give it the time something went wrong, and it ranks the telemetry channels that behaved most unusually
compared with their own history, with the evidence for each.

- **Reads** CSV and Parquet files, InfluxDB 1.8, 2.7 and 3 Core, PostgreSQL and TimescaleDB, Yamcs, Kafka, MQTT, SatNOGS
  frames, and raw CCSDS packets with an XTCE file. It only reads. Encrypted connections can use your organisation's own
  certificates.
- **Tries a mapping file first** without storing anything (`pilot try`), and checks the data's quality (`pilot check`).
- **Reports** on one anomaly (`pilot report`), with your own notes on similar past events, and a sealed evidence package
  that others can check without ChronoScope (`pilot package`).
- **Live mode** (`pilot watch`): imports as data arrive, and writes a report when someone marks a problem or your own
  alarm in Grafana or Yamcs does. When a channel already stands out it sends a first answer within minutes. Answers go
  to Slack, e-mail, a webhook, Grafana or Yamcs.
- **Web page** (`pilot listen`), a view of several satellites (`pilot fleet`), a Grafana dashboard and an Open MCT plugin.
- **A fair test on your own past anomalies**, without sharing data (`pilot blind`, `pilot score`), and a count of how
  often the live alert would have gone off (`pilot rehearse`).
- **Runs day and night** on Linux, Windows or Docker, with backup and restore while it runs
  ([docs/OPERATIONS.md](docs/OPERATIONS.md)). It also installs on computers without a network.

**What it does not do**

- It does not find the cause of a new kind of anomaly.
- Its live alerts are not validated: most of their tests failed. Keep your own alarms.
- No satellite team has used it on its own data yet. The ranking was tested on public data: ESA missions, a test plant,
  a ship engine.
- Nothing is deleted from a store automatically, and stores and backups are not encrypted.
- Everyone with access to the web page shares one full token or one read-only token; there are no accounts per person.
- Windows, Linux and macOS are tested on every change. There is no ready always-on setup for macOS.

**Before you update from an older copy**

- Back up first (or copy the store folder, if your copy has no `pilot backup`). Stores made before 0.2.0 are read as they
  are and converted when first written; an older copy may then not be able to read them.
- Installing 0.2.0 replaces the old copy. Before 0.2.0, running the install line again could keep the old copy without a word.

**Licence.** Free for noncommercial use; a company may try it for up to 31 days and then needs a licence
([LICENSE](LICENSE)).
