"""
Whole computers that are restarted, lose their power, are updated and go back. Each is a virtual one, made for this and thrown away.

    python tests/live/computer/run.py linux|docker|windows --old v0.5.1 --new COMMIT [--cuts 4]

Needs QEMU with KVM (an Ubuntu machine of GitHub Actions has both ready to use) and about 25 GB of disk. A power cut ends the virtual
computer's process at once: what its system had not written yet is gone. A disk that loses its own cache as well is not part of it.
Nothing is typed inside after a restart; the services have to come back by themselves.
"""
import argparse, json, random, socket, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).parent
ZIP = "https://github.com/PELEDIYAS369/ChronoScope/archive/{}.zip"
TOKEN = "0123456789abcdef-test"
CONFIG = """name: MySat
source: {{type: csv, path: {csv}, layout: wide, time_column: t, timezone: UTC}}
channels: {{include: ["*"], limits: {{ch3: [0, 100]}}}}
notify:
  - {{type: webhook, name: desk, url: "http://127.0.0.1:9999/", send: [answers, limits]}}
"""
failed = []
lost_before = []  # empty reports whose mark the old version lost: nothing can write them again


def say(*x):
    print(time.strftime("%H:%M:%S"), *x, flush=True)


def result(ok, what, known=False):
    """``known``: a failure of the old version, which nobody can repair any more; said, but not counted."""
    say("PASS" if ok else "OLD" if known else "FAIL", what)
    if not ok and not known:
        failed.append(what)


class Computer:
    def __init__(self, work, disk, extra):
        self.work, self.disk, self.extra, self.p = work, disk, extra, None

    def power_on(self):
        self.p = subprocess.Popen(["qemu-system-x86_64", "-enable-kvm", "-cpu", "host", "-smp", "4", "-m", "7000", "-display", "none",
                                   "-serial", f"file:{self.work}/serial.log", *self.extra], stdout=open(self.work / "qemu.log", "a"), stderr=subprocess.STDOUT)
        self.on = time.time()

    def cut_power(self):
        if (monitor := self.work / "monitor").exists():  # a disk finishes the sector it is writing; a killed process may not
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(10)
                s.connect(str(monitor))
                s.recv(1000)
                s.sendall(b"stop\n")
                time.sleep(2)
        self.p.kill()
        self.p.wait()


class Linux:
    csv, store, py = "/srv/telemetry/hk.csv", "/var/lib/chronoscope/mysat", "/opt/chronoscope/bin/python"

    def __init__(self, work):
        img = work / "base.img"
        if not img.exists():
            sh("curl", "-sSfL", "-o", img, "https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img")
        sh("qemu-img", "create", "-q", "-f", "qcow2", "-b", img, "-F", "qcow2", work / "disk.qcow2", "20G")
        sh("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", work / "key")
        (work / "user-data").write_text("#cloud-config\nssh_authorized_keys: ['" + (work / "key.pub").read_text().strip() + "']\npackage_update: false\n")
        (work / "meta-data").write_text("instance-id: one\n")
        sh("cloud-localds", work / "seed.img", work / "user-data", work / "meta-data")
        self.key = work / "key"
        self.pc = Computer(work, work / "disk.qcow2", ["-drive", f"file={work}/disk.qcow2,if=virtio,cache=writeback", "-drive",
                                                       f"file={work}/seed.img,if=virtio,format=raw", "-nic", "user,model=virtio,hostfwd=tcp:127.0.0.1:2222-:22"])
        self.boot = None

    def do(self, text, check=True, timeout=900):
        r = subprocess.run(["ssh", "-q", "-i", self.key, "-p", "2222", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o",
                            "ConnectTimeout=5", "-o", "ServerAliveInterval=5", "ubuntu@127.0.0.1", "bash -s"], input="set -e\n{\n" + text + "\nexit\n}\n", capture_output=True, text=True, timeout=timeout)
        if check and r.returncode:
            raise RuntimeError(f"{text[:200]}\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
        return r.stdout

    def wait_up(self):
        for _ in range(120):
            b = self.do("cat /proc/sys/kernel/random/boot_id", check=False, timeout=30).strip()
            if b and b != self.boot:
                self.boot = b
                return
            time.sleep(1)
        raise RuntimeError("the virtual computer does not start")

    def put(self, text, to, mode="644"):
        self.do(f"sudo mkdir -p $(dirname {to}); sudo tee {to} >/dev/null <<'EOF_FILE'\n{text}\nEOF_FILE\nsudo chmod {mode} {to}")

    def prepare(self):
        self.do("cloud-init status --wait >/dev/null || true; sudo apt-get update -qq; sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv unzip >/dev/null")
        self.put((HERE / "feeder.py").read_text(), "/srv/feeder.py")
        self.put((HERE / "look.py").read_text(), "/srv/look.py")
        self.put("[Service]\nExecStart=/usr/bin/python3 /srv/feeder.py /srv/telemetry\nRestart=always\n[Install]\nWantedBy=multi-user.target", "/etc/systemd/system/feeder.service")
        self.do("sudo mkdir -p /srv/telemetry; sudo systemctl daemon-reload; sudo systemctl enable -q --now feeder")

    def copy(self, version):
        self.do(f"rm -rf ~/c-{version}; mkdir ~/c-{version}; cd ~/c-{version}; curl -sSfL -o c.zip {ZIP.format(ref(version))}; unzip -q c.zip; mv */ repo")
        return f"$HOME/c-{version}/repo"

    # docs/OPERATIONS.md, "Linux service (systemd)"
    def install(self, version):
        repo = self.copy(version)
        self.put(CONFIG.format(csv=self.csv), "/tmp/mysat.yaml")
        self.do(f"""cd {repo}
sudo useradd --system --home-dir /var/lib/chronoscope --shell /usr/sbin/nologin chronoscope
sudo python3 -m venv /opt/chronoscope
sudo /opt/chronoscope/bin/pip install -q "chronoscope[postgres,kafka,mqtt] @ {ZIP.format(ref(version))}"
sudo install -d -m 750 -o root -g chronoscope /etc/chronoscope
sudo install -d -m 750 -o chronoscope -g chronoscope /var/backups/chronoscope
sudo install -m 640 -o root -g chronoscope /tmp/mysat.yaml /etc/chronoscope/
printf 'CHRONOSCOPE_HOOK_TOKEN={TOKEN}\\nCHRONOSCOPE_INTERVAL=5\\n' > /tmp/env; sudo install -m 600 /tmp/env /etc/chronoscope/mysat.env
sudo cp deploy/systemd/chronoscope-* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable -q --now chronoscope-watch@mysat chronoscope-listen@mysat chronoscope-backup@mysat.timer""")

    def update(self, version):
        repo = self.copy(version)
        for copy in (repo, getattr(self, "newest", "")):  # going back: with the new copy's script, as the guide says
            if copy and self.do(f"ls {copy}/deploy/systemd/update.sh", check=False).strip():
                self.newest = copy
                say(self.do(f"sudo {copy}/deploy/systemd/update.sh {repo} 2>&1").strip())
                return
        self.do(f"""cd {repo}
sudo /opt/chronoscope/bin/pip install -q "chronoscope[postgres,kafka,mqtt] @ {ZIP.format(ref(version))}"
sudo cp deploy/systemd/chronoscope-* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl restart chronoscope-watch@mysat chronoscope-listen@mysat""")

    def pilot(self, args):
        return self.do(f"sudo -u chronoscope /opt/chronoscope/bin/chronoscope pilot {args}")

    def backup(self):
        self.do("sudo systemctl start chronoscope-backup@mysat")

    def restore(self):
        self.do(f"""sudo systemctl stop chronoscope-watch@mysat chronoscope-listen@mysat
sudo mv {self.store} {self.store}.broken-$(date +%s)
sudo -u chronoscope /opt/chronoscope/bin/chronoscope pilot restore $(sudo sh -c 'ls -t /var/backups/chronoscope/*.zip | head -1') --store {self.store}
sudo systemctl start chronoscope-watch@mysat chronoscope-listen@mysat""")

    def healthy(self):
        return self.do(f"curl -s -o /dev/null -w '%{{http_code}}' -m 10 -H 'Authorization: Bearer {TOKEN}' http://127.0.0.1:8787/health", check=False, timeout=60).strip() == "200"

    def look(self):
        return self.do(f"sudo {self.py} /srv/look.py {self.store} {self.csv}")

    def log(self):
        return self.do("sudo journalctl -u 'chronoscope-*' --no-pager -n 25 -o cat", check=False)

    def spike(self):
        self.do("sudo touch /srv/telemetry/spike")

    def restart(self):
        self.do("sudo systemctl reboot", check=False)


class Docker(Linux):
    csv, store = "$HOME/live/config/hk.csv", "$HOME/live/data/store"
    env = "cd ~/live/repo/deploy/docker; "

    def prepare(self):
        super().prepare()
        self.do("""sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker.io docker-compose-v2 docker-buildx >/dev/null; sudo usermod -aG docker ubuntu
mkdir -p ~/live/config ~/live/data ~/live/backups
sudo systemctl stop feeder; sudo sed -i 's#/srv/telemetry#/home/ubuntu/live/config#' /etc/systemd/system/feeder.service; sudo systemctl daemon-reload; sudo systemctl start feeder""")

    def _use(self, version):
        repo = self.copy(version)
        self.do(f"rm -rf ~/live/repo.old; [ ! -e ~/live/repo ] || mv ~/live/repo ~/live/repo.old; cp -r {repo} ~/live/repo; cd ~/live/repo/deploy/docker; "
                f"printf 'CHRONOSCOPE_HOOK_TOKEN={TOKEN}\\n' > secrets.env; chmod 600 secrets.env; "
                "printf \"SATELLITE=mysat\\nRUN_AS=$(id -u):$(id -g)\\nINTERVAL=5\\nCONFIG_DIR=$HOME/live/config\\nDATA_DIR=$HOME/live/data\\nBACKUP_DIR=$HOME/live/backups\\n\" > .env")

    def install(self, version):
        self.put(CONFIG.format(csv="/config/hk.csv"), "/home/ubuntu/live/config/mysat.yaml")
        self._use(version)
        self.do(self.env + "docker compose up -d --build 2>&1 | tail -3", timeout=1500)

    def update(self, version):
        self._use(version)
        self.do(self.env + "docker compose up -d --build 2>&1 | tail -3", timeout=1500)

    def pilot(self, args):
        return self.do(self.env + f"docker compose exec -T watch chronoscope pilot {args.replace(self.store, '/data/store')}")

    def backup(self):
        self.do(self.env + "docker compose run --rm -T backup")

    def restore(self):
        self.do(self.env + """docker compose stop
mv ~/live/data/store ~/live/data/store.broken-$(date +%s)
docker compose run --rm -T --no-deps -v "$HOME/live/backups:/backups:ro" watch pilot restore /backups/$(ls -t ~/live/backups | head -1) --store /data/store
docker compose up -d""")

    def look(self):
        return self.do(self.env + "docker compose run --rm -T --no-deps --entrypoint python -v /srv/look.py:/look.py:ro -w /app watch /look.py /data/store /config/hk.csv")

    def log(self):
        return self.do(self.env + "docker compose ps -a; docker compose logs --tail 15 watch listen", check=False)

    def spike(self):
        self.do("touch ~/live/config/spike")


def ref(version):
    return f"refs/tags/{version}" if version.startswith("v") else version


def sh(*a):
    subprocess.run([str(x) for x in a], check=True)


def seen(c):
    out = c.look()
    return json.loads(out.split("LOOK ", 1)[1].splitlines()[0])


def wait_healthy(c, seconds=300):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if c.healthy():
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(3)
    return False


def check(c, what, marks, before=None, known=False):
    """After ``what``: live mode runs by itself, and nothing is missing."""
    t = time.time()
    up = wait_healthy(c)
    took = time.time() - t
    time.sleep(30)
    s = seen(c)
    problems = []
    if not up or not c.healthy():
        problems.append("live mode does not run")
        say("log:\n" + c.log())
    if "error" in s:
        problems.append("store: " + s["error"])
    elif s["missing"] or s["channels_differ"]:
        problems.append(f"{s['missing']} samples missing")
    if gone := [m for m in marks if m not in s["marks"]]:
        problems.append(f"{len(gone)} of {len(marks)} marks lost")
    empty = [r for r in s["empty_reports"] if r not in lost_before]
    if empty:
        problems.append(f"empty reports {empty}")
    if without := [m for m in marks if m in s["marks"] and not any(m.replace("-", "").replace(":", "").replace(" ", "T") in r for r in s["reports"])]:
        problems.append(f"no report for {without}")
    for k in ("answers", "spikes", "people", "waiting") if before else ():
        a, b = before[k], s[k]
        if isinstance(b, str) or (len(b) < len(a) if isinstance(a, list) else b < a):
            problems.append(f"{k}: {a} before, {b} after")
    result(not problems, f"{what}: " + ("; ".join(problems) or f"runs by itself after {took:.0f} s, nothing missing"), known)
    say({k: v for k, v in s.items() if k not in ("marks", "reports")}, "marks", len(s["marks"]), "reports", len(s["reports"]))
    if not up or "error" in s:
        say("the backup is restored, so that the test can go on")
        c.restore()
        result(wait_healthy(c), "restore after " + what)
        s = seen(c)
        marks[:] = [m for m in marks if m in s["marks"]]
    else:
        marks[:] = s["marks"]
    return s


def cuts(c, n, name, marks, before, known=False):
    for i in range(n):
        c.spike()
        time.sleep(random.uniform(8, 20))
        marks.append(mark(c))
        time.sleep(random.uniform(1, 25))
        c.pc.cut_power()
        c.pc.power_on()
        c.wait_up()
        before = check(c, f"power cut {i + 1} with {name}", marks, before, known)
    return before


made = []


def mark(c):
    made.append(1)
    minutes = 60 + 7 * len(made)
    t = time.gmtime(time.time() - 60 * minutes)
    c.pilot(f"mark --store {c.store} --time {time.strftime('%Y-%m-%dT%H:%M:%SZ', t)}")
    return time.strftime("%Y-%m-%d %H:%M:%S", t)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("system", choices=["linux", "docker", "windows"])
    p.add_argument("--old", default="v0.5.1")
    p.add_argument("--new", required=True)
    p.add_argument("--cuts", type=int, default=5, help="power cuts with the new version")
    p.add_argument("--old-cuts", type=int, default=3, help="and with the old one, to see what it left")
    p.add_argument("--work", type=Path, default=Path("/mnt/computer"))
    a = p.parse_args()
    a.work.mkdir(parents=True, exist_ok=True)
    if a.system == "windows":
        from windows import Windows as System
    else:
        System = {"linux": Linux, "docker": Docker}[a.system]
    c, marks = System(a.work), []
    try:
        c.pc.power_on()
        c.wait_up()
        say("the virtual computer is up")
        c.prepare()
        c.install(a.old)
        result(wait_healthy(c), f"{a.old} installed by the guide")
        c.pilot(f"people --store {c.store} --add Asha")
        marks.append(mark(c))
        c.spike()
        time.sleep(25)
        s = check(c, "before anything happens", marks)
        c.backup()
        c.restart()
        c.wait_up()
        s = check(c, f"restart of the computer with {a.old}", marks, s)
        s = cuts(c, a.old_cuts, a.old, marks, s, known=True)
        c.backup()
        old = s.get("version")
        lost_before.extend(r for r in s["empty_reports"] if not any(m.replace("-", "").replace(":", "").replace(" ", "T") in r for m in marks))
        c.update(a.new)
        s = check(c, f"update to {a.new[:12]}", marks, s)
        result(s.get("version") != old, f"the new version runs: {s.get('version')}")
        c.restart()
        c.wait_up()
        s = check(c, "restart of the computer with the new version", marks, s)
        s = cuts(c, a.cuts, "the new version", marks, s)
        c.update(a.old)
        s = check(c, f"back to {a.old} with the same data", marks, s)
        result(s.get("version") == old, f"the old version runs: {s.get('version')}")
        kept = len(s["marks"])
        c.restore()
        result(wait_healthy(c), f"back to {a.old} with the backup from before the update")
        time.sleep(30)
        s = seen(c)
        result("error" not in s and not s["missing"], f"after that: {s.get('missing')} samples missing, {len(s['marks'])} of {kept} marks, people {s.get('people')}")
    finally:
        try:
            say("last log:\n" + c.log())
        except Exception as e:  # noqa: BLE001
            say("no log:", e)
        if c.pc.p:
            c.pc.p.kill()
    say(f"{len(failed)} failed" + "".join(f"\n  - {f}" for f in failed))
    return bool(failed)


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    sys.exit(main())
