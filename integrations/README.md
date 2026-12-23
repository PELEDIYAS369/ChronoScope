# Dashboards: ChronoScope's answers in Grafana and Open MCT

Both read from a running `chronoscope pilot listen` (docs/PILOT_QUICKSTART.md, section 5):

- `GET /answers?format=table`: one row per report written by `pilot watch`, newest first.
- `GET /fleet?format=table`: one row per satellite from the latest `pilot fleet` (start the listener with
  `--fleet path/to/fleet.json`, and keep it fresh with `pilot fleet --every 300 --out ...`).

Use the **read-only token** for dashboards: set `CHRONOSCOPE_READ_TOKEN` (16+ characters, different from
`CHRONOSCOPE_HOOK_TOKEN`) where the listener runs. It can read; it cannot mark alarms.

## Grafana (`grafana/`)

Needs Grafana 12 (or 11.6.11+) and the Infinity data source plugin (`yesoreyeram-infinity-datasource`, by
Grafana Labs), tested with Grafana 12.3.0 and Infinity 4.1.9 (EXP-023). Air-gapped: download the plugin zip
from the plugin's GitHub releases on a connected computer and unzip it into Grafana's plugins folder.

1. Copy `grafana/provisioning/datasources/chronoscope.yaml` to Grafana's `provisioning/datasources/`, and
   `grafana/provisioning/dashboards/chronoscope.yaml` to `provisioning/dashboards/`.
2. Put `grafana/dashboards/chronoscope.json` in `/var/lib/grafana/dashboards/chronoscope/` (or change the
   path in the dashboards provider file). You can also import the JSON by hand.
3. Start Grafana with `CHRONOSCOPE_URL` (e.g. `https://chronoscope.ops.local:8787`, with [a certificate](../docs/OPERATIONS.md#others-on-the-network)) and
   `CHRONOSCOPE_READ_TOKEN` set to the read-only token. The file holds no secret.

The dashboard "ChronoScope: affected channels" has the latest answers, the fleet table (satellites that stand
out are orange) and ChronoScope's annotations (tag `chronoscope`, from the `grafana` notify target).

## Open MCT (`openmct/`)

`chronoscope-plugin.js` adds a ChronoScope folder with two views, "ChronoScope answers" and "ChronoScope
fleet", refreshed every 30 seconds. Tested in Open MCT 4.3.1 (EXP-023).

```js
openmct.install(ChronoScopePlugin({url: 'https://chronoscope.ops.local:8787', token: 'READ-ONLY-TOKEN'}));
```

Start the listener with `--allow-origin https://<your Open MCT address>`, or the browser refuses the replies.
The token is visible to anyone who can load the Open MCT page, which is why it should be the read-only one.
`example.html` is a minimal page to try it.
