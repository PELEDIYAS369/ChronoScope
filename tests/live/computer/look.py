"""Inside the virtual computer, with ChronoScope's own Python: what the store holds, compared with the CSV file."""
import json, sys, time
from pathlib import Path

root, csv = Path(sys.argv[1]), Path(sys.argv[2])
out = {"at": time.strftime("%H:%M:%S")}


def lines(name):
    p = root / name
    good, bad = [], 0
    for x in p.read_text(encoding="utf-8", errors="replace").splitlines() if p.exists() else []:
        try:
            good.append(json.loads(x))
        except ValueError:
            bad += bool(x.strip())
    return good, bad


try:
    from src.chronoscope.version import describe
    from src.chronoscope.pilot.people import people
    from src.chronoscope.pilot.store import Store
    out["version"] = describe()
    out["people"] = [p.name for p in people(root)]
    store = Store(root)
    have = store.frame("ch0")
    have = dict(zip((have["timestamp"].astype("int64") // (10 ** 9 if str(have["timestamp"].dtype) == "datetime64[ns]" else 10 ** 6)).tolist(), have["value"].tolist()))
    import calendar
    want = {}
    for x in csv.read_text(errors="replace").splitlines()[1:]:
        f = x.split(",")
        if len(f) == 11:
            want[calendar.timegm(time.strptime(f[0], "%Y-%m-%dT%H:%M:%SZ"))] = float(f[1])
    old = {t: v for t, v in want.items() if t < time.time() - 25}
    out["samples"], out["missing"] = len(have), sum(have.get(t) != v for t, v in old.items())
    out["channels_differ"] = len({sum(c["rows"] for c in store.meta["chunks"][n]) for n in store.channels}) - 1
except Exception as e:  # noqa: BLE001
    out["error"] = f"{type(e).__name__}: {e}"[:300]
marks, bad = lines("anomalies.jsonl")
out["marks"] = sorted(m["start"][:19] for m in marks)
answers, bad2 = lines("answers.jsonl")
out["answers"], out["unreadable_lines"] = len(answers), bad + bad2
out["reports"] = sorted(p.name for p in (root / "reports").glob("*.html")) if (root / "reports").exists() else []
out["empty_reports"] = [p.name for p in (root / "reports").glob("*.html") if p.stat().st_size < 1000] if out["reports"] else []
p = root / "alerts.log"
out["spikes"] = sum("999" in x for x in p.read_text(errors="replace").splitlines()) if p.exists() else 0
try:
    out["waiting"] = len(json.loads((root / "notify_queue.json").read_text()))
except Exception as e:  # noqa: BLE001
    out["waiting"] = type(e).__name__
out["aside"] = [p.name for p in root.glob("*.bad-*")]
print("LOOK " + json.dumps(out))
