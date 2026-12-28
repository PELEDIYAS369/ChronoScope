"""
Power cuts while live mode works: Linux, as root, on throwaway file systems in a file.

    python tests/live/deploy/power_cut.py --exe .venv/bin/chronoscope --cuts 24 --fs ext4 --jobs 4

Each cut: a real `pilot watch` reads a CSV file that grows on another disk; at a random moment the file system is shut down
without writing what is still in memory (the FS_IOC_SHUTDOWN call that file system developers use for this), and mounted
again. Then live mode is started once more, and the store must hold every sample, mark and report. With --kafka the samples come
from a Kafka topic, which does not send again what ChronoScope said it has stored.
"""
import argparse, collections, fcntl, json, os, random, shutil, signal, struct, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SHUTDOWN = 0x8004587D  # _IOR('X', 125, __u32)
START = 1_767_225_600  # 2026-01-01
CHANNELS = 12
CONFIG = """name: Cut
source: {{type: csv, path: {csv}, layout: wide, time_column: t, timezone: UTC}}
channels: {{include: ["*"]}}
"""


KAFKA = """name: Cut
source: {{type: kafka, servers: ["{server}"], topics: [{topic}], group: {topic}, format: json, idle_seconds: 3}}
channels: {{include: ["*"]}}
"""


class Feed:
    """Where the samples come from, on a computer that keeps its power: a growing CSV file or a Kafka topic."""

    def __init__(self, w, kafka):
        self.csv, self.kafka, self.topic, self.rows = w / "t.csv", kafka, w.name.replace("_", "-"), 0
        if kafka:
            from kafka import KafkaProducer
            self.out = KafkaProducer(bootstrap_servers=kafka)
        else:
            self.csv.write_text("t," + ",".join(f"ch{c}" for c in range(CHANNELS)) + "\n")

    def config(self):
        return KAFKA.format(server=self.kafka, topic=self.topic) if self.kafka else CONFIG.format(csv=self.csv)

    def more(self, n):
        lines = [line(i) for i in range(self.rows, self.rows + n)]
        self.rows += n
        if self.kafka:
            for x in lines:
                t, *v = x.strip().split(",")
                self.out.send(self.topic, json.dumps({"time": t, **{f"ch{c}": float(y) for c, y in enumerate(v)}}).encode())
            self.out.flush()
        else:
            with open(self.csv, "a") as fh:
                fh.write("".join(lines))


def line(i):
    r = random.Random(i)
    when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(START + 60 * i))
    return when + "," + ",".join(f"{20 + c + r.random():.3f}" for c in range(CHANNELS)) + "\n"


def sh(*a, **k):
    return subprocess.run([str(x) for x in a], capture_output=True, text=True, **k)


def one(n, a):
    rnd = random.Random(a.seed + n)
    w = Path(tempfile.mkdtemp(prefix=f"cut{n}-"))
    img, mnt, cfg, feed = w / "disk", w / "m", w / "c.yaml", Feed(w, a.kafka)
    mnt.mkdir()
    cfg.write_text(feed.config())
    with open(img, "wb") as fh:
        fh.truncate(400_000_000)
    subprocess.run([f"mkfs.{a.fs}", "-q", img], check=True, capture_output=True)
    subprocess.run(["mount", "-o", "loop", img, mnt], check=True)
    out = {"n": n, "problems": []}
    say = out["problems"].append
    log = open(w / "watch.log", "w")
    try:
        feed.more(9000)  # about six days
        store = mnt / "store"
        got = sh(a.exe, "pilot", "ingest", "--store", store, "--config", cfg)
        assert got.returncode == 0, got.stderr
        sh("sync", "-f", mnt)
        p = subprocess.Popen([a.exe, "pilot", "watch", "--store", store, "--config", cfg, "--interval", "0.5"], stdout=log, stderr=log)
        end, marks = time.time() + rnd.uniform(5, a.longest), []
        while time.time() < end:
            feed.more(rnd.randint(1, 5))
            if rnd.random() < 0.1 and feed.rows > 9030:
                t = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(START + 60 * (feed.rows - 45 - rnd.randint(0, 1500))))
                if t not in marks and sh(a.exe, "pilot", "mark", "--store", store, "--time", t).returncode == 0:
                    marks.append(t)
            time.sleep(rnd.uniform(0, 0.5))
        fd = os.open(mnt, os.O_RDONLY)
        fcntl.ioctl(fd, SHUTDOWN, struct.pack("I", 2))  # 2: nothing more is written, not even the journal
        os.close(fd)
        p.kill(); p.wait()
        subprocess.run(["umount", mnt], check=True)
        subprocess.run(["mount", "-o", "loop", img, mnt], check=True)
        out["empty"] = sum(f.is_file() and f.stat().st_size == 0 and f.name != "writer.lock" and f.suffix != ".tmp" for f in store.rglob("*"))
        if a.keep:
            shutil.copytree(store, Path(a.keep) / f"{n}")
        r = sh(a.exe, "pilot", "watch", "--store", store, "--config", cfg, "--interval", "0.1", "--cycles", "18" if a.kafka else "3")
        log.write("--- after the cut\n" + r.stdout + r.stderr)
        st = sh(a.exe, "pilot", "status", "--store", store)
        note = json.loads((store / "watch.json").read_text())
        if r.returncode or note["problems_in_a_row"]:
            say("live mode does not come back: " + str((note.get("last_problem") or {}).get("message") or r.stderr[-200:]).replace(str(w), ""))
        check = sh(Path(a.exe).parent / "python", "-c", READ, store)
        if check.returncode:
            say("the store cannot be read: " + check.stderr.strip().splitlines()[-1][:160].replace(str(w), ""))
        else:
            have = json.loads(check.stdout)
            if any(v != feed.rows for v in have.values()):
                say(f"samples: {min(have.values())} of {feed.rows}")
        kept = {json.loads(x)["start"][:19].replace(" ", "T") + "Z" for x in (store / "anomalies.jsonl").read_text(errors="replace").splitlines()
                if x.startswith("{")} if marks and (store / "anomalies.jsonl").exists() else set()
        if lost := set(marks) - kept:
            say(f"{len(lost)} of {len(marks)} marks lost")
        for m in kept:
            name = "anomaly_" + m[:-1].replace("-", "").replace(":", "") + ".html"
            f = store / "reports" / name
            if not f.exists() or f.stat().st_size < 1000 or not f.read_text(errors="replace").rstrip().endswith("</html>"):
                say("a report is missing or empty"); break
        out["marks"] = len(marks)
        out["aside"] = [f.name for f in store.glob("*.bad-*")]
    except Exception as e:  # noqa: BLE001
        say(f"check itself: {type(e).__name__}: {e}")
    finally:
        if "p" in locals() and p.poll() is None:
            p.kill(); p.wait()
        log.close()
        if a.logs:
            shutil.copy(w / "watch.log", Path(a.logs) / f"{n}.log")
        subprocess.run(["umount", "-l", mnt])
        shutil.rmtree(w, ignore_errors=True)
    print(json.dumps(out), flush=True)
    return out


READ = """
import sys, json
from src.chronoscope.pilot.store import Store
s = Store(sys.argv[1])
print(json.dumps({c: len(s.frame(c)) for c in s.channels}))
"""

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--exe", default=shutil.which("chronoscope"))
    p.add_argument("--cuts", type=int, default=12)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--fs", default="ext4")
    p.add_argument("--longest", type=float, default=30)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--kafka", help="HOST:PORT of a Kafka server to read from instead of a CSV file")
    p.add_argument("--logs")
    p.add_argument("--keep")
    a = p.parse_args()
    a.exe = str(Path(a.exe).absolute())
    with ThreadPoolExecutor(a.jobs) as pool:
        got = list(pool.map(lambda n: one(n, a), range(a.cuts)))
    bad = [g for g in got if g["problems"]]
    print(f"{len(got) - len(bad)} of {len(got)} power cuts survived ({a.fs})")
    for k, v in collections.Counter(x[:60] for g in got for x in g["problems"]).most_common():
        print(f"  {v} x {k}")
    sys.exit(bool(bad))
