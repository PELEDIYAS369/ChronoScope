# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
The web page of ``pilot listen``: one look at a satellite's store.

GET / is the page (it holds no data); GET /channels gives each channel's newest sample, how old it is, and
whether it is outside the mapping file's limits. The page reads /health, /answers, /channels and /fleet with
the token typed into it, so it shows only what those endpoints already allow. Nothing is loaded from another
site, so the page also works on a network without internet.
"""
from __future__ import annotations

import math
import threading
from pathlib import Path

import pandas as pd

from src.chronoscope.pilot.harmless import UNUSUAL, marks, recent
from src.chronoscope.pilot.sources import now
from src.chronoscope.pilot.store import Store

_lock = threading.Lock()
_last: dict[tuple[str, int, int], tuple] = {}  # (chunk file, rows, time) -> newest sample; a rewritten chunk gets a new key


def _number(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _newest(store: Store, chunk: dict, until: pd.Timestamp) -> tuple:
    """(time, number or None, text or None) of the chunk's last sample, not after ``until``."""
    key = (chunk["file"], chunk["rows"], until.value)
    with _lock:
        if key in _last:
            return _last[key]
    df = store._read([chunk["file"]])
    df = df[df["timestamp"] <= until]
    if df.empty:
        out = (None, None, None)
    else:
        row = df.sort_values("timestamp", kind="stable").iloc[-1]
        text = row.get("text")
        out = (pd.Timestamp(row["timestamp"]), _number(row.get("value")),
               None if text is None or pd.isna(text) else str(text))
    with _lock:
        if len(_last) > 20_000:
            _last.clear()
        _last[key] = out
    return out


def _iso(ns) -> str | None:
    return None if ns is None else pd.Timestamp(int(ns)).strftime("%Y-%m-%dT%H:%M:%SZ")


def channels_view(root) -> dict:
    """Each channel's newest sample and figures, read afresh, so a running 'pilot watch' shows up at once."""
    if not (Path(root) / "meta.json").exists():  # nothing ingested yet
        return {"store": Path(root).name, "newest_sample": None, "channels": []}
    store = Store(root)
    meta = store.meta
    out, latest = [], store.latest(now())
    for name in store.channels:
        cs = meta["chunks"].get(name, [])
        kind = store.kind(name)
        low, high = (_number(x) for x in (list(meta["limits"].get(name) or []) + [None, None])[:2])
        row = {"channel": name, "kind": kind, "unit": meta["units"].get(name, ""), "low": low, "high": high,
               "rows": sum(c["rows"] for c in cs), "first": _iso(cs[0]["first"]) if cs else None,
               "last": _iso(latest[name].value) if cs else None, "min": None, "max": None,
               "value": None, "text": None, "out_of_limits": False}
        mins = [_number(c.get("min")) for c in cs if _number(c.get("min")) is not None]
        maxs = [_number(c.get("max")) for c in cs if _number(c.get("max")) is not None]
        row["min"], row["max"] = (min(mins) if mins else None), (max(maxs) if maxs else None)
        if cs:
            _t, value, text = _newest(store, next(c for c in reversed(cs) if c["first"] <= latest[name].value), latest[name])
            row["value"], row["text"] = value, text
            if value is not None:
                row["out_of_limits"] = (low is not None and value < low) or (high is not None and value > high)
        out.append(row)
    newest = store.newest(now())
    return {"store": meta.get("name") or store.root.name, "newest_sample": _iso(newest.value) if newest else None,
            "channels": out}


MAX_POINTS = 600


def make_package(root, start, end, baseline_days: float = 365) -> tuple[str, bytes]:
    """A sealed incident package for start..end, as 'pilot package' writes it (STORE/packages); (name, zip)."""
    from src.chronoscope.pilot.incident import load_key, write_package
    from src.chronoscope.pilot.ranking import rank

    store = Store(root)
    got = write_package(store, rank(store, start, end, baseline_days=baseline_days), store.root / "packages",
                        secret=load_key(None), baseline_days=baseline_days)
    path = Path(got["path"])
    return path.name, path.read_bytes()
def alerts_view(root, limit: int = 100) -> dict:
    """The newest alerts that 'pilot watch' wrote to alerts.log, newest first, and which can be or are marked harmless."""
    done = marks(root)
    return {"alerts": [{"time": f"{t:%Y-%m-%dT%H:%M:%S}Z", "channel": c, "message": m, "unusual": m.startswith(UNUSUAL),
                        "harmless": m.startswith(UNUSUAL) and t in done.get(c, ())}
                       for t, c, m in reversed(recent(root)[-limit:])]}


def series_view(root, name: str, hours: float = 72) -> dict:
    """The channel's last ``hours`` before its newest sample: numbers thinned to the lowest and highest sample
    of each of MAX_POINTS/2 time slices (so spikes stay visible), or each change of state."""
    import numpy as np

    if not (0 < hours <= 24 * 366):
        raise ValueError("hours must be between 0 and 8784")
    store = Store(root)
    cs = store.meta["chunks"].get(name) if name in store.meta["channels"] else None
    if not cs:
        raise KeyError(name)
    end = store.latest(now())[name]
    kind, s = store.load(name, end - pd.Timedelta(hours=hours), end)
    s = s.dropna()
    t = s.index.asi8 // 1_000_000  # milliseconds, as the browser counts
    if kind == "numeric":
        v = s.to_numpy(dtype=float)
        if len(v) > MAX_POINTS:
            keep = set()
            for part in np.array_split(np.arange(len(v)), MAX_POINTS // 2):
                keep.update((part[np.argmin(v[part])], part[np.argmax(v[part])]))
            idx = sorted(keep)
            t, v = t[idx], v[idx]
        points = [[int(a), float(b)] for a, b in zip(t, v)]
    else:
        words = s.astype(str).to_numpy()
        change = np.r_[True, words[1:] != words[:-1]] if len(words) else np.array([], bool)
        points = [[int(a), str(b)] for a, b in zip(t[change], words[change])][-MAX_POINTS:]
    lim = (list(store.meta["limits"].get(name) or []) + [None, None])[:2]
    return {"channel": name, "kind": kind, "unit": store.meta["units"].get(name, ""), "hours": hours,
            "low": _number(lim[0]), "high": _number(lim[1]), "points": points}


PAGE_HTML = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>ChronoScope</title>
<style>
:root{--bg:#0b0f17;--panel:#121826;--line:#1f2a3d;--text:#dbe4f0;--dim:#8796ad;--ok:#2ecc8f;--warn:#f2b84b;--bad:#ff5d6c;--accent:#5aa9ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
header{display:flex;align-items:center;gap:16px;padding:14px 22px;border-bottom:1px solid var(--line);flex-wrap:wrap}
h1{font-size:17px;margin:0;letter-spacing:.04em}h1 span{color:var(--dim);font-weight:400}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.08em;color:var(--dim);margin:0 0 10px}
.badge{padding:3px 10px;border-radius:999px;font-size:12px;font-weight:600;background:#1c2536;color:var(--dim)}
.badge.ok{background:rgba(46,204,143,.15);color:var(--ok)}.badge.warn{background:rgba(242,184,75,.15);color:var(--warn)}
.badge.bad{background:rgba(255,93,108,.15);color:var(--bad)}
.spacer{flex:1}.dim{color:var(--dim)}main{padding:18px 22px;display:grid;gap:18px;max-width:1400px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}
.panel{overflow-x:auto}.card,.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.card b{display:block;font-size:24px;margin-top:2px}.card small{color:var(--dim)}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--dim);font-weight:500;font-size:12px;cursor:pointer;user-select:none}td.num{font-variant-numeric:tabular-nums;white-space:nowrap}
tr.out td:first-child{border-left:3px solid var(--bad)}tr.stale td:first-child{border-left:3px solid var(--warn)}
tr.answer{cursor:pointer}tr.detail td{color:var(--dim);background:#0f1420}
input{background:#0f1420;border:1px solid var(--line);color:var(--text);border-radius:6px;padding:6px 10px;font:inherit}
button.open{margin-top:8px;padding:5px 12px}button{background:var(--accent);border:0;color:#04101f;border-radius:6px;padding:7px 14px;font-weight:600;cursor:pointer}
#login{max-width:420px;margin:12vh auto}#login p{color:var(--dim)}.reasons{color:var(--warn);margin:6px 0 0;padding-left:18px}
.empty{color:var(--dim);padding:14px 0}
button.small{padding:3px 9px;font-size:12px;white-space:nowrap}tr.harmless td{color:var(--dim)}
button.ghost{background:transparent;border:1px solid var(--line);color:var(--text)}button.ghost.on{border-color:var(--accent);color:var(--accent)}
#channels tr[data-c]{cursor:pointer}#channels tr[data-c]:hover td{background:#161e2e}tr.sel td{background:#18233a}
#chart svg{width:100%;height:280px;display:block}#chart text{fill:var(--dim);font-size:11px}
.tip{position:absolute;pointer-events:none;background:#0f1420;border:1px solid var(--line);border-radius:6px;padding:4px 8px;font-size:12px}
#markForm{display:flex;gap:10px;align-items:center;flex-wrap:wrap}#markMsg{color:var(--dim)}.err{color:var(--bad)}
</style></head><body>
<div id="login" class="panel" hidden>
  <h2>ChronoScope</h2>
  <p>Type your own token, or the one this server was started with (CHRONOSCOPE_READ_TOKEN or CHRONOSCOPE_HOOK_TOKEN). It is kept only in this tab.</p>
  <p>Using the demo? Every start has a new token. Use the page that the newest start opened, or paste the address it printed here.</p>
  <form id="loginForm"><input id="token" type="password" autocomplete="off" style="width:100%" placeholder="token">
  <p id="loginErr" class="err"></p><button type="submit">Open</button></form>
</div>
<div id="app" hidden>
<header><h1>CHRONOSCOPE <span id="storeName"></span></h1><span id="watch" class="badge">…</span>
  <span class="dim" id="newest"></span><span class="spacer"></span><span class="dim" id="you"></span><span class="dim" id="updated"></span><button id="markBtn" class="ghost">Mark a problem</button></header>
<main>
  <ul id="reasons" class="reasons" hidden></ul>
  <section class="panel" id="markPanel" hidden><h2>Mark a problem</h2>
    <form id="markForm">When it began (your time) <input id="markTime" type="datetime-local" step="60">
      lasting <input id="markMin" type="number" min="1" max="1440" value="30" style="width:80px"> min
      <button type="submit">Ask for a report</button><span id="markMsg"></span></form>
    <p class="dim" style="margin:8px 0 0">The running 'pilot watch' writes the report once data up to the end has arrived, and an early one within minutes if a channel already stands out. A read-only token cannot mark.</p></section>
  <section class="cards">
    <div class="card"><small>Channels</small><b id="cChannels">–</b></div>
    <div class="card"><small>Outside limits now</small><b id="cOut">–</b></div>
    <div class="card"><small>Alerts in the last hour</small><b id="cAlerts">–</b></div>
    <div class="card"><small>Quiet for over a day</small><b id="cStale">–</b></div>
    <div class="card"><small>Reports written</small><b id="cAnswers">–</b></div>
  </section>
  <section class="panel"><h2>Latest reports</h2><div id="answers"></div></section>
  <section class="panel"><h2>Recent alerts <span style="text-transform:none;letter-spacing:0">(unvalidated)</span></h2><div id="alerts"></div></section>
  <section class="panel" id="chartPanel" hidden><div style="display:flex;gap:8px;align-items:center;margin-bottom:8px;flex-wrap:wrap">
    <h2 id="chartTitle" style="margin:0"></h2><span class="spacer"></span>
    <button class="ghost rng" data-h="0.25">15 min</button><button class="ghost rng" data-h="1">1 h</button>
    <button class="ghost rng" data-h="6">6 h</button><button class="ghost rng" data-h="24">24 h</button>
    <button class="ghost rng" data-h="72">3 days</button><button class="ghost rng" data-h="168">7 days</button>
    <button class="ghost" id="chartClose">Close</button></div>
    <div id="chart" style="position:relative"></div>
    <p class="dim" style="margin:6px 0 0;font-size:12px">Red bands: outside the limits. Dashed lines: report times. The last hours before the channel's newest sample.</p></section>
  <section class="panel"><div style="display:flex;gap:12px;align-items:center;margin-bottom:10px">
    <h2 style="margin:0">Channels</h2><span class="spacer"></span><input id="filter" placeholder="Filter channels"></div>
    <div id="channels"></div></section>
  <section class="panel" id="didPanel" hidden><h2>Who did what</h2><div id="did"></div></section>
  <section class="panel" id="fleetPanel" hidden><h2>Fleet</h2><div id="fleet"></div></section>
</main></div>
<script>
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function fromAddress() {  // from 'pilot demo': sign in, then drop the token from the address bar
  if (!location.hash.startsWith('#token=')) return false;
  sessionStorage.setItem('pilotToken', decodeURIComponent(location.hash.slice(7)));
  history.replaceState(null, '', location.pathname);
  return true;
}
fromAddress();
addEventListener('hashchange', () => { if (fromAddress()) { token = sessionStorage.getItem('pilotToken'); load(); } });
let chartName = null, chartHours = 72, answersList = [];
let token = sessionStorage.getItem('pilotToken') || '', chans = [], sortKey = 'attention', sortUp = true, openRow = null;

function ago(iso) {
  if (!iso) return '–';
  const s = Math.max(0, (Date.now() - Date.parse(iso)) / 1000);
  if (s < 120) return Math.round(s) + ' s ago';
  if (s < 7200) return Math.round(s / 60) + ' min ago';
  if (s < 172800) return Math.round(s / 3600) + ' h ago';
  return Math.round(s / 86400) + ' d ago';
}
const fmt = x => x == null ? '–' : (Math.abs(x) >= 1e5 || (x !== 0 && Math.abs(x) < 1e-3)) ? x.toExponential(3) : +x.toFixed(4);
const stale = c => c.last && Date.now() - Date.parse(c.last) > 86400000;

async function get(path) {
  const res = await fetch(path, { headers: { Authorization: 'Bearer ' + token } });
  if (res.status === 401) throw Object.assign(new Error('token'), { auth: true });
  return res;
}

function showLogin(msg) { $('app').hidden = true; $('login').hidden = false; $('loginErr').textContent = msg || ''; $('token').focus(); }

$('loginForm').onsubmit = e => {
  e.preventDefault(); token = $('token').value.trim().split('#token=').pop();  // the whole address works too
  sessionStorage.setItem('pilotToken', token); load();
};

function renderHealth(h) {
  const cls = { running: 'ok', late: 'warn', failing: 'bad', stopped: 'bad', never: '', unknown: 'warn' }[h.state] || '';
  const label = { running: 'Watch running', late: 'Watch late', failing: 'Watch failing', stopped: 'Watch stopped',
                  never: 'Watch never ran', unknown: 'Watch unknown' }[h.state] || h.state;
  $('watch').className = 'badge ' + cls; $('watch').textContent = label;
  const r = h.reasons || [];
  $('reasons').hidden = !r.length; $('reasons').innerHTML = r.map(x => '<li>' + esc(x) + '</li>').join('');
}

function renderAnswers(rows) {
  answersList = rows;
  $('cAnswers').textContent = rows.length;
  if (!rows.length) { $('answers').innerHTML = '<div class="empty">No reports yet. A report appears here when an alarm or "pilot mark" asks for one and "pilot watch" has the data.</div>'; return; }
  const list = rows.slice().reverse().slice(0, 20);
  $('answers').innerHTML = '<table><tr><th>Written</th><th>Problem time (UTC)</th><th>Look first</th><th>Summary</th></tr>' +
    list.map((a, i) => {
      const look = (a.top || []).filter(t => t.unusual).slice(0, 3).map(t => t.channel).join(', ') || 'no channel stood out';
      const det = (a.top || []).slice(0, 5).map(t => '<b>' + esc(t.channel) + '</b> score ' + esc(t.score) + (t.detail ? ': ' + esc(t.detail) : '')).join('<br>');
      return '<tr class="answer" data-i="' + i + '"><td class="num">' + ago(a.sent_at) + '</td><td class="num">' + esc((a.anomaly_start || '').replace('T', ' ').slice(0, 16)) +
        '</td><td>' + esc(look) + (a.status === 'early' ? ' <i>(early, may change)</i>' : '') + '</td><td>' + esc(a.summary) + '</td></tr>' +
        '<tr class="detail" data-d="' + i + '"' + (openRow === i ? '' : ' hidden') + '><td colspan="4">' + (det || 'No ranked channels.') +
        (a.caveat ? '<br><i>' + esc(a.caveat) + '</i>' : '') + (a.report ? '<br><button class="open" data-r="' + esc(a.report) + '">Open full report</button>' : '') +
        ' <button class="open ghost pkg" data-s="' + esc(a.anomaly_start) + '" data-e="' + esc(a.anomaly_end || '') + '">Download evidence package (zip)</button>' + '</td></tr>';
    }).join('') + '</table>';
  document.querySelectorAll('tr.answer').forEach(tr => tr.onclick = () => {
    const i = +tr.dataset.i, d = document.querySelector('tr[data-d="' + i + '"]');
    d.hidden = !d.hidden; openRow = d.hidden ? null : i;
  });
  document.querySelectorAll('button.pkg').forEach(b => b.onclick = async e => {
    e.stopPropagation(); const label = b.textContent; b.textContent = 'Preparing…'; b.disabled = true;
    try {
      const res = await fetch('/package', { method: 'POST', headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
        body: JSON.stringify({ time: b.dataset.s, end: b.dataset.e || null }) });
      if (res.status === 401) throw new Error('this token can only read');
      if (!res.ok) throw new Error(await res.text());
      const name = (res.headers.get('Content-Disposition') || '').split('filename="')[1]?.replace('"', '') || 'incident.zip';
      const a = document.createElement('a'); a.href = URL.createObjectURL(await res.blob()); a.download = name; a.click();
      b.textContent = 'Saved ' + name;
    } catch (err) { b.textContent = label; alert('The package could not be made: ' + (err.message || err)); }
    b.disabled = false;
  });
  document.querySelectorAll('button.open:not(.pkg)').forEach(b => b.onclick = async e => {
    e.stopPropagation();
    const tab = window.open('', '_blank');
    try {
      const res = await get('/reports/' + encodeURIComponent(b.dataset.r));
      if (!res.ok) throw new Error(await res.text());
      tab.location = URL.createObjectURL(new Blob([await res.text()], { type: 'text/html' }));
    } catch (err) { if (tab) tab.close(); alert('The report could not be opened: ' + (err.message || err)); }
  });
}

function renderAlerts(rows) {
  const hour = rows.filter(a => Date.now() - Date.parse(a.time) < 3600000).length;
  $('cAlerts').textContent = hour;
  if (!rows.length) { $('alerts').innerHTML = '<div class="empty">No alerts. "pilot watch" writes one when a new sample leaves its limits or everything seen before.</div>'; return; }
  const shown = [], groups = {};  // the same limit broken again and again is one row
  for (const a of rows) {
    const key = a.channel + a.message.replace(/^\S+/, ''), g = groups[key];
    if (!a.unusual && g && Date.parse(g.first) - Date.parse(a.time) < 3600000) { g.n++; g.first = a.time; continue; }
    shown.push(groups[key] = { ...a, n: 1, first: a.time });
  }
  const near = a => rows.filter(b => b.unusual && !b.harmless && Math.abs(Date.parse(a.time) - Date.parse(b.time)) <= 1800000).length;
  const act = (a, undo, all, text) => '<button class="small ghost harm" data-t="' + esc(a.time) + '"' + (all ? '' : ' data-c="' + esc(a.channel) + '"') + (undo ? ' data-u="1"' : '') + '>' + text + '</button>';
  $('alerts').innerHTML = '<table><tr><th>When</th><th>Channel</th><th>What</th><th></th></tr>' + shown.slice(0, 15).map(a =>
    '<tr data-a="' + esc(a.channel) + '"' + (a.harmless ? ' class="harmless"' : '') + ' style="cursor:pointer"><td class="num">' + ago(a.time) + '</td><td>' + esc(a.channel) + '</td><td>' + esc(a.message) + (a.n > 1 ? ' <span class="dim">(' + a.n + ' times, first ' + ago(a.first) + ')</span>' : '') + '</td><td>' +
      (!a.unusual ? '' : a.harmless ? 'Harmless ' + act(a, true, false, 'Undo') : act(a, false, false, 'Harmless') + (near(a) > 1 ? ' ' + act(a, false, true, 'All ' + near(a) + ' at this time') : '')) + '</td></tr>').join('') +
    '</table><p id="harmMsg" class="dim" style="margin:8px 0 0;font-size:12px">Harmless: what the channel did then counts as normal for it, so the same level stays quiet. A real fault at that level stays quiet too.</p>' + (shown.length > 15 ? '<div class="empty">' + rows.length + ' recent alerts; the newest are shown. All are in alerts.log.</div>' : '');
  document.querySelectorAll('button.harm').forEach(b => b.onclick = async e => {
    e.stopPropagation(); b.disabled = true;
    try {
      const res = await fetch('/harmless', { method: 'POST', headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
        body: JSON.stringify({ time: b.dataset.t, channel: b.dataset.c ?? null, undo: !!b.dataset.u }) });
      if (res.status === 401) throw new Error('this token can only read');
      if (!res.ok) throw new Error(await res.text());
      const al = await get('/alerts'); renderAlerts((await al.json()).alerts);
    } catch (err) { b.disabled = false; $('harmMsg').textContent = 'Not saved: ' + (err.message || err); $('harmMsg').className = 'err'; }
  });
  document.querySelectorAll('#alerts tr[data-a]').forEach(tr => tr.onclick = () => openChart(tr.dataset.a));
}

function attention(c) { return c.out_of_limits ? 0 : stale(c) ? 1 : 2; }

function renderChannels() {
  const q = $('filter').value.trim().toLowerCase();
  let rows = chans.filter(c => !q || c.channel.toLowerCase().includes(q));
  const key = { attention: c => [attention(c), c.channel], channel: c => [c.channel], last: c => [c.last || ''],
                rows: c => [c.rows] }[sortKey];
  rows.sort((a, b) => { const x = key(a), y = key(b); for (let i = 0; i < x.length; i++) { if (x[i] < y[i]) return sortUp ? -1 : 1; if (x[i] > y[i]) return sortUp ? 1 : -1; } return 0; });
  if (!chans.length) { $('channels').innerHTML = '<div class="empty">The store has no channels yet. Run "pilot ingest" or "pilot watch".</div>'; return; }
  const shown = rows.slice(0, 500);
  $('channels').innerHTML = '<table><tr><th data-k="channel">Channel</th><th>Now</th><th data-k="last">Last sample</th><th>Range seen</th><th>Limits</th><th data-k="rows">Samples</th></tr>' +
    shown.map(c => {
      const now = c.value != null ? fmt(c.value) + (c.unit ? ' ' + esc(c.unit) : '') : esc(c.text ?? '–');
      const lim = c.low == null && c.high == null ? '<span class="dim">none</span>' : fmt(c.low) + ' to ' + fmt(c.high);
      const cls = c.out_of_limits ? 'out' : stale(c) ? 'stale' : '';
      return '<tr data-c="' + esc(c.channel) + '" class="' + cls + (c.channel === chartName ? ' sel' : '') + '"><td>' + esc(c.channel) + (c.out_of_limits ? ' <span class="badge bad">outside limits</span>' : '') +
        '</td><td class="num">' + now + '</td><td class="num">' + ago(c.last) + '</td><td class="num">' +
        (c.kind === 'numeric' ? fmt(c.min) + ' to ' + fmt(c.max) : '<span class="dim">states</span>') +
        '</td><td class="num">' + lim + '</td><td class="num">' + c.rows.toLocaleString() + '</td></tr>';
    }).join('') + '</table>' + (rows.length > shown.length ? '<div class="empty">Showing 500 of ' + rows.length + '. Filter to find others.</div>' : '');
  document.querySelectorAll('#channels tr[data-c]').forEach(tr => tr.onclick = () => openChart(tr.dataset.c));
  document.querySelectorAll('#channels th[data-k]').forEach(th => th.onclick = () => {
    sortUp = sortKey === th.dataset.k ? !sortUp : true; sortKey = th.dataset.k; renderChannels();
  });
}

function renderFleet(rows) {
  $('fleetPanel').hidden = false;
  $('fleet').innerHTML = '<table><tr><th>Satellite</th><th>Stands out</th><th>Unusual channels</th><th>Top</th><th>Last data</th></tr>' +
    rows.map(r => '<tr><td>' + esc(r.satellite) + '</td><td>' + (r.stands_out ? '<span class="badge warn">yes</span>' : 'no') +
      '</td><td class="num">' + esc(r.unusual) + '</td><td>' + esc(r.top) + (r.error ? ' <span class="err">' + esc(r.error) + '</span>' : '') +
      '</td><td class="num">' + ago(r.last_data) + '</td></tr>').join('') + '</table>';
}

function renderDid(d) {
  $('you').textContent = 'signed in: ' + d.you;
  $('didPanel').hidden = !d.activity.length;
  $('did').innerHTML = '<table><tr><th>When</th><th>Who</th><th>What</th></tr>' + d.activity.slice(0, 15).map(a => '<tr><td class="num">' + ago(a.at) +
    '</td><td>' + esc(a.who) + '</td><td>' + esc(a.did) + ': ' + esc(a.about) + '</td></tr>').join('') + '</table>';
}

async function load() {
  if (!token) return showLogin();
  try {
    const [h, a, c] = await Promise.all([get('/health'), get('/answers'), get('/channels')]);
    $('login').hidden = true; $('app').hidden = false;
    renderHealth(await h.json());
    renderAnswers(a.ok ? (await a.json()).answers : []);
    if (c.ok) {
      const d = await c.json(); chans = d.channels;
      $('storeName').textContent = d.store; $('newest').textContent = d.newest_sample ? 'newest sample ' + ago(d.newest_sample) : 'no samples yet';
      $('cChannels').textContent = chans.length; $('cOut').textContent = chans.filter(x => x.out_of_limits).length;
      $('cStale').textContent = chans.filter(stale).length; renderChannels();
    } else { $('channels').innerHTML = '<div class="err">' + esc((await c.json()).detail || 'channels could not be read') + '</div>'; }
    const al = await get('/alerts');
    if (al.ok) renderAlerts((await al.json()).alerts);
    const w = await get('/activity');
    if (w.ok) renderDid(await w.json());
    const f = await get('/fleet?format=table');
    if (f.ok) renderFleet(await f.json());
    $('updated').textContent = 'updated ' + new Date().toLocaleTimeString();
  } catch (e) {
    if (e.auth) { sessionStorage.removeItem('pilotToken'); token = ''; return showLogin('That token was not accepted.'); }
    $('updated').textContent = 'cannot reach the server; retrying';
  }
}
async function openChart(name, quiet) {
  chartName = name; $('chartPanel').hidden = false; $('chartTitle').textContent = name;
  document.querySelectorAll('.rng').forEach(b => b.classList.toggle('on', +b.dataset.h === chartHours));
  document.querySelectorAll('#channels tr[data-c]').forEach(tr => tr.classList.toggle('sel', tr.dataset.c === name));
  if (!quiet) $('chartPanel').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  try {
    const res = await get('/series/' + encodeURIComponent(name) + '?hours=' + chartHours);
    const d = await res.json();
    if (!res.ok) throw new Error(d.detail);
    if (chartName === name) drawChart(d);
  } catch (e) { if (!e.auth) $('chart').innerHTML = '<div class="err">' + esc(e.message) + '</div>'; else throw e; }
}

function drawChart(d) {
  const box = $('chart'), W = Math.max(box.clientWidth, 300), H = 280, L = 64, R = 12, T = 12, B = 26;
  const pts = d.points;
  if (!pts.length) { box.innerHTML = '<div class="empty">No samples in this span.</div>'; return; }
  const t0 = pts[0][0], t1 = Math.max(pts[pts.length - 1][0], t0 + 1);
  const X = t => L + (t - t0) / (t1 - t0) * (W - L - R);
  let svg = '';
  const marks = answersList.map(a => [Date.parse(a.anomaly_start), Date.parse(a.anomaly_end || a.anomaly_start)])
    .filter(m => m[1] >= t0 && m[0] <= t1);
  if (d.kind === 'numeric') {
    const vs = pts.map(p => p[1]).concat([d.low, d.high].filter(x => x != null));
    let lo = Math.min(...vs), hi = Math.max(...vs); if (hi === lo) { hi += 1; lo -= 1; }
    const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
    const Y = v => T + (hi - v) / (hi - lo) * (H - T - B);
    if (d.high != null) svg += '<rect x="' + L + '" y="' + T + '" width="' + (W - L - R) + '" height="' + Math.max(0, Y(d.high) - T) + '" fill="rgba(255,93,108,.10)"/>';
    if (d.low != null) svg += '<rect x="' + L + '" y="' + Y(d.low) + '" width="' + (W - L - R) + '" height="' + Math.max(0, H - B - Y(d.low)) + '" fill="rgba(255,93,108,.10)"/>';
    for (let i = 0; i <= 4; i++) { const v = lo + (hi - lo) * i / 4, y = Y(v);
      svg += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + y + '" y2="' + y + '" stroke="#1f2a3d"/><text x="' + (L - 6) + '" y="' + (y + 4) + '" text-anchor="end">' + fmt(v) + '</text>'; }
    marks.forEach(m => { svg += '<rect x="' + X(m[0]) + '" y="' + T + '" width="' + Math.max(2, X(m[1]) - X(m[0])) + '" height="' + (H - T - B) + '" fill="rgba(90,169,255,.12)" stroke="#5aa9ff" stroke-dasharray="4 3"/>'; });
    const path = pts.map((p, i) => (i ? 'L' : 'M') + X(p[0]).toFixed(1) + ' ' + Y(p[1]).toFixed(1)).join('');
    svg += '<path d="' + path + '" fill="none" stroke="#5aa9ff" stroke-width="1.6"/>';
    pts.forEach(p => { if ((d.low != null && p[1] < d.low) || (d.high != null && p[1] > d.high))
      svg += '<circle cx="' + X(p[0]).toFixed(1) + '" cy="' + Y(p[1]).toFixed(1) + '" r="2.5" fill="#ff5d6c"/>'; });
    box.dataset.mode = 'num'; box._Y = Y;
  } else {
    const states = [...new Set(pts.map(p => p[1]))].slice(0, 12), Y = s => T + (states.indexOf(s) + 0.5) * (H - T - B) / states.length;
    states.forEach(st => { svg += '<text x="' + (L - 6) + '" y="' + (Y(st) + 4) + '" text-anchor="end">' + esc(st.slice(0, 9)) + '</text>'; });
    marks.forEach(m => { svg += '<rect x="' + X(m[0]) + '" y="' + T + '" width="' + Math.max(2, X(m[1]) - X(m[0])) + '" height="' + (H - T - B) + '" fill="rgba(90,169,255,.12)" stroke="#5aa9ff" stroke-dasharray="4 3"/>'; });
    let path = ''; pts.forEach((p, i) => { const y = Y(p[1]); path += (i ? 'H' + X(p[0]).toFixed(1) + 'V' : 'M' + X(p[0]).toFixed(1) + ' ') + y.toFixed(1); });
    svg += '<path d="' + path + 'H' + (W - R) + '" fill="none" stroke="#5aa9ff" stroke-width="1.6"/>';
  }
  const tl = t => new Date(t).toISOString().slice(5, 16).replace('T', ' ');
  svg += '<text x="' + L + '" y="' + (H - 6) + '">' + tl(t0) + ' UTC</text><text x="' + (W - R) + '" y="' + (H - 6) + '" text-anchor="end">' + tl(t1) + ' UTC</text>';
  svg += '<line id="cross" y1="' + T + '" y2="' + (H - B) + '" stroke="#8796ad" stroke-dasharray="2 3" visibility="hidden"/>';
  box.innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '">' + svg + '</svg><div class="tip" hidden></div>';
  const tip = box.querySelector('.tip'), cross = box.querySelector('#cross'), el = box.querySelector('svg');
  el.onmousemove = e => {
    const r = el.getBoundingClientRect(), x = (e.clientX - r.left) * W / r.width, t = t0 + (x - L) / (W - L - R) * (t1 - t0);
    let best = pts[0]; for (const p of pts) if (Math.abs(p[0] - t) < Math.abs(best[0] - t)) best = p;
    const bx = X(best[0]); cross.setAttribute('x1', bx); cross.setAttribute('x2', bx); cross.setAttribute('visibility', 'visible');
    tip.hidden = false; tip.textContent = tl(best[0]) + ' UTC   ' + (typeof best[1] === 'number' ? fmt(best[1]) + (d.unit ? ' ' + d.unit : '') : best[1]);
    tip.style.left = Math.min(e.clientX - r.left + 12, r.width - 190) + 'px'; tip.style.top = '8px';
  };
  el.onmouseleave = () => { tip.hidden = true; cross.setAttribute('visibility', 'hidden'); };
}

document.querySelectorAll('.rng').forEach(b => b.onclick = () => { chartHours = +b.dataset.h; openChart(chartName, true); });
$('chartClose').onclick = () => { chartName = null; $('chartPanel').hidden = true; renderChannels(); };

$('markBtn').onclick = () => {
  const p = $('markPanel'); p.hidden = !p.hidden;
  if (!p.hidden) { const d = new Date(Date.now() - 30 * 60000 - new Date().getTimezoneOffset() * 60000);
    $('markTime').value = d.toISOString().slice(0, 16); $('markMsg').textContent = ''; }
};
$('markForm').onsubmit = async e => {
  e.preventDefault();
  const start = new Date($('markTime').value), mins = +$('markMin').value || 30;
  if (isNaN(start)) { $('markMsg').textContent = 'Pick a time first.'; return; }
  const body = JSON.stringify({ time: start.toISOString(), end: new Date(start.getTime() + mins * 60000).toISOString() });
  try {
    const res = await fetch('/alarm', { method: 'POST', headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body });
    const d = await res.json().catch(() => ({}));
    $('markMsg').textContent = res.status === 401 ? 'Not marked: this token can only read.'
      : !res.ok ? 'Not marked: ' + (d.detail || res.status)
      : d.already_marked ? 'That time was already marked; its report is on the way or above.'
      : 'Marked. The report appears under Latest reports once the data has arrived.';
  } catch (err) { $('markMsg').textContent = 'Cannot reach the server.'; }
};

$('filter').oninput = renderChannels;
load(); setInterval(() => load().then(() => { if (chartName) openChart(chartName, true); }), 10000);
</script></body></html>
"""
