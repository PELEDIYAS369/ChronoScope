"""Inside the virtual computer: a ground system that adds a line of telemetry to a CSV file every second. Started with the computer."""
import math, os, random, sys, time
from pathlib import Path

folder = Path(sys.argv[1])
csv, spike = folder / "hk.csv", folder / "spike"


def line(t, bad=False):
    r = random.Random(int(t))
    v = [20 + c + math.sin(t / 900 + c) + r.random() / 10 for c in range(10)]
    if bad:
        v[3] = 999.0
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) + "," + ",".join(f"{x:.4f}" for x in v) + "\n"


if not csv.exists():
    now = int(time.time())
    tmp = folder / "hk.tmp"
    tmp.write_text("t," + ",".join(f"ch{c}" for c in range(10)) + "\n" + "".join(line(t) for t in range(now - 8 * 86400, now, 60)), newline="")
    os.replace(tmp, csv)
with open(csv, "rb+") as fh:  # a line that a power cut left half written, or that never reached the disk
    data = fh.read()
    good = data.rstrip(b"\0")
    good = good[:good.rfind(b"\n") + 1]
    fh.truncate(len(good))
last = 0
while True:
    t = int(time.time())
    if t != last:
        bad = spike.exists()
        with open(csv, "ab") as fh:
            fh.write(line(t, bad).encode())
            fh.flush()
            os.fsync(fh.fileno())
        if bad:
            spike.unlink()
        last = t
    time.sleep(0.2)
