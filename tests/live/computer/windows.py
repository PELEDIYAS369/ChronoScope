"""The Windows part of run.py: Windows Server 2022, Microsoft's evaluation disk, set up without a person."""
import http.server, os, subprocess, threading, time
from functools import partial
from pathlib import Path

import winrm

from run import CONFIG, HERE, ZIP, Computer, ref, sh

DISK = "https://go.microsoft.com/fwlink/p/?linkid=2195166&clcid=0x409&culture=en-us&country=us"
PASSWORD = "Throw-Away-2027!"
UNATTEND = f"""<?xml version="1.0" encoding="utf-8"?>
<unattend xmlns="urn:schemas-microsoft-com:unattend" xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State">
 <settings pass="oobeSystem">
  <component name="Microsoft-Windows-International-Core" processorArchitecture="amd64" publicKeyToken="31bf3856ad364e35" language="neutral" versionScope="nonSxS">
   <InputLocale>en-US</InputLocale><SystemLocale>en-US</SystemLocale><UILanguage>en-US</UILanguage><UserLocale>en-US</UserLocale>
  </component>
  <component name="Microsoft-Windows-Shell-Setup" processorArchitecture="amd64" publicKeyToken="31bf3856ad364e35" language="neutral" versionScope="nonSxS">
   <OOBE><HideEULAPage>true</HideEULAPage><ProtectYourPC>3</ProtectYourPC></OOBE>
   <UserAccounts><AdministratorPassword><Value>{PASSWORD}</Value><PlainText>true</PlainText></AdministratorPassword></UserAccounts>
   <TimeZone>UTC</TimeZone>
  </component>
 </settings>
</unattend>
"""
COMPLETE = r"""@echo off
netsh advfirewall set allprofiles state off
call winrm quickconfig -q -force
call winrm set winrm/config/service @{AllowUnencrypted="true"}
call winrm set winrm/config/service/auth @{Basic="true"}
sc config WinRM start= auto
sc config wuauserv start= disabled
"""


class Windows:
    csv, store = r"C:\telemetry\hk.csv", r"C:\ProgramData\ChronoScope\stores\mysat"
    root = r"C:\ProgramData\ChronoScope"

    def __init__(self, work):
        vhd, raw, m = work / "w.vhd", work / "w.raw", work / "m"
        sh("curl", "-sSfL", "-o", vhd, DISK)
        sh("qemu-img", "convert", "-O", "raw", vhd, raw)
        vhd.unlink()
        m.mkdir()
        loop = subprocess.run(["sudo", "losetup", "-fP", "--show", raw], check=True, capture_output=True, text=True).stdout.strip()
        parts = [f"{loop}p{i}" for i in range(1, 5) if os.path.exists(f"{loop}p{i}")]
        sh("sudo", "mount", "-t", "ntfs-3g", max(parts, key=lambda p: int(subprocess.run(["sudo", "blockdev", "--getsize64", p], capture_output=True, text=True).stdout)), m)
        for name, text in (("Windows/Panther/unattend.xml", UNATTEND), ("Windows/Setup/Scripts/SetupComplete.cmd", COMPLETE)):
            sh("sudo", "mkdir", "-p", (m / name).parent)
            subprocess.run(["sudo", "tee", m / name], input=text.replace("\n", "\r\n").encode(), stdout=subprocess.DEVNULL, check=True)
        sh("sudo", "umount", m)
        sh("sudo", "losetup", "-d", loop)
        self.shared = work / "shared"
        self.shared.mkdir()
        quiet = type("H", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
        threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", 8000), partial(quiet, directory=str(self.shared))).serve_forever, daemon=True).start()
        self.pc = Computer(work, raw, ["-M", "pc", "-rtc", "base=utc", "-drive", f"file={raw},if=ide,format=raw,cache=writeback",
                                       "-nic", "user,model=e1000,hostfwd=tcp:127.0.0.1:5985-:5985", "-monitor", f"unix:{work}/monitor,server,nowait"])
        self.boot, self.n = None, 0

    def do(self, text, check=True, timeout=900, patience=70):
        self.n += 1
        (self.shared / f"{self.n}.ps1").write_text("$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'\n" + text + "\n", encoding="utf-8-sig")
        s = winrm.Session("http://127.0.0.1:5985/wsman", auth=("Administrator", PASSWORD), transport="basic", read_timeout_sec=patience, operation_timeout_sec=patience - 10)
        try:
            r = s.run_cmd(f"curl.exe -s -o C:\\{self.n}.ps1 http://10.0.2.2:8000/{self.n}.ps1 && powershell -NoProfile -ExecutionPolicy Bypass -File C:\\{self.n}.ps1")
        except Exception:
            if check:
                raise
            return ""
        out = r.std_out.decode(errors="replace")
        if check and r.status_code:
            raise RuntimeError(f"{text[:200]}\n{out[-1500:]}\n{r.std_err.decode(errors='replace')[-1500:]}")
        return out

    def wait_up(self):
        end, seen = time.time() + 900, 0
        while time.time() < end:
            b = self.do("(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.Ticks", check=False, patience=20).strip()
            if b and b != self.boot:
                self.boot = b
                return
            if self.boot and time.time() - self.pc.on > 120 * (seen + 1) and seen < 4:
                seen += 1
                self.screen()
            time.sleep(4)
        raise RuntimeError("the virtual computer does not start")

    def screen(self):
        """What a person would see on it now."""
        f = self.pc.work / "screen"
        print("asking for the screen", flush=True); subprocess.run(f"echo 'screendump {f}.ppm' | socat - unix-connect:{self.pc.work}/monitor >/dev/null; sleep 2; pnmscale 2 {f}.ppm | pnmtopng > {f}.png 2>/dev/null; "
                       f"echo SCREEN; tesseract {f}.png - 2>/dev/null | grep . | head -20", shell=True)

    def prepare(self):
        time.sleep(30)
        for name in ("feeder.py", "look.py"):
            (self.shared / name).write_text((HERE / name).read_text())
        self.do(r"""curl.exe -sSfL -o C:\python.exe https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe
$p = Start-Process C:\python.exe -ArgumentList '/quiet InstallAllUsers=1 PrependPath=1' -Wait -PassThru; "python setup ended with $($p.ExitCode)"
mkdir C:\telemetry | Out-Null
foreach ($f in 'feeder.py', 'look.py') { curl.exe -s -o C:\$f http://10.0.2.2:8000/$f }
$py = 'C:\Program Files\Python312\python.exe'
Register-ScheduledTask -TaskName feeder -User SYSTEM -RunLevel Highest -Action (New-ScheduledTaskAction -Execute $py -Argument 'C:\feeder.py C:\telemetry') `
  -Trigger (New-ScheduledTaskTrigger -AtStartup) -Settings (New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero)) | Out-Null
Start-ScheduledTask feeder
bcdedit /set '{current}' bootstatuspolicy ignoreallfailures   # docs/OPERATIONS.md: or Windows waits for a person after two power cuts""")

    def copy(self, version):
        self.do(rf"""if (-not (Test-Path C:\c-{version})) {{ curl.exe -sSfL -o C:\c.zip {ZIP.format(ref(version))}; Expand-Archive C:\c.zip C:\c-{version}; Move-Item C:\c-{version}\ChronoScope-* C:\c-{version}\repo }}""")

    # docs/OPERATIONS.md, "Windows"
    def _setup(self, version, more=""):
        self.copy(version)
        print(self.do(rf"""& powershell -NoProfile -ExecutionPolicy Bypass -File C:\c-{version}\repo\deploy\windows\install.ps1 -Name mysat -Python 'C:\Program Files\Python312\python.exe' {more} 2>&1 | Select-Object -Last 14 | Out-String""", check=False).strip(), flush=True)

    def install(self, version):
        (self.shared / "mysat.yaml").write_text(CONFIG.format(csv=self.csv))
        self.do(r"curl.exe -s -o C:\mysat.yaml http://10.0.2.2:8000/mysat.yaml")
        self._setup(version, r"-Interval 5 -Config C:\mysat.yaml")

    def update(self, version):
        self._setup(version, "-Interval 5" if version.startswith("v0.5.1") else "")

    def pilot(self, args):
        return self.do(rf"& {self.root}\app\Scripts\chronoscope.exe pilot {args}; if ($LASTEXITCODE) {{ throw 'failed' }}")

    def backup(self):
        self.do(r"""Start-ScheduledTask -TaskPath \ChronoScope\ -TaskName mysat-backup
do { Start-Sleep 2 } while ((Get-ScheduledTask -TaskPath \ChronoScope\ -TaskName mysat-backup).State -eq 'Running')
if ((Get-ScheduledTaskInfo -TaskPath \ChronoScope\ -TaskName mysat-backup).LastTaskResult) { throw 'the backup failed' }""")

    def restore(self):
        self.do(rf"""$t = Get-ScheduledTask -TaskPath \ChronoScope\ -TaskName mysat-watch, mysat-listen
$t | Disable-ScheduledTask | Out-Null; $t | Stop-ScheduledTask; Start-Sleep 5
cd {self.root}
Move-Item stores\mysat "stores\mysat.broken-$(Get-Date -Format HHmmss)"
app\Scripts\chronoscope.exe pilot restore (Get-ChildItem backups\*.zip | Sort-Object Name | Select-Object -Last 1).FullName --store stores\mysat
$t | Enable-ScheduledTask | Out-Null; $t | Start-ScheduledTask""")

    def healthy(self):
        return "yes" in self.do(rf"""$token = ((Get-Content {self.root}\config\mysat.env) -match '^CHRONOSCOPE_HOOK_TOKEN=')[0].Split('=')[1]
if ((Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8787/health -Headers @{{Authorization = "Bearer $token"}} -TimeoutSec 10).StatusCode -eq 200) {{ 'yes' }}""", check=False)

    def look(self):
        return self.do(rf"& {self.root}\app\Scripts\python.exe C:\look.py {self.store} {self.csv}")

    def log(self):
        return self.do(rf"Get-ChildItem {self.root}\logs\*.log | ForEach-Object {{ '--- ' + $_.Name; Get-Content $_ -Tail 12 }}; Get-ScheduledTask -TaskPath \ChronoScope\ | Get-ScheduledTaskInfo | Format-Table TaskName, LastRunTime, LastTaskResult | Out-String", check=False)

    def spike(self):
        self.do(r"New-Item C:\telemetry\spike -Force | Out-Null")

    def restart(self):
        self.do("shutdown /r /t 2", check=False)
