# Check it yourself

This guide is for checking ChronoScope without trusting anyone, including the AI that wrote it.
You need your Windows PC, the E: drive and about 30 minutes.

**Start here.** Open PowerShell and paste this. Do it again whenever you open a new window.

```powershell
cd C:\Users\utsav\ChronoScope
```

Nothing here changes the original results. Your own results go in a new folder, `E:\ESA-AD\check`.

## 1. What ChronoScope does

1. A satellite sends down numbers all day: voltages, temperatures, currents. Each one is a **channel**.
2. Something goes wrong, and you tell ChronoScope **when**.
3. It compares each channel at that time with the same channel's own past.
4. It lists the channels from strangest to most normal.
5. That helps an engineer know **where to look first**. It does not say **why** it happened.

**What it is based on.** Two simple questions for each channel: did it jump suddenly (compared with the
2 hours before)? Did it leave its usual range (the 3 days before)? Then: how rare is that on a normal day?

**Where the truth comes from.** ESA's engineers went through years of real satellite data and wrote down
which channels each problem affected. That list is our answer key. ChronoScope's ranking never uses the
answers: the key only tells it which past periods were normal.

**What "top 3" means.** ChronoScope names 3 channels. If ESA's list has at least one of them, it is a
hit. If not, a miss. **51 of 55** means 51 hits and 4 misses. It does not mean 51 causes were found.

**Why we compare.** A score means nothing alone. We compare with:

- **Random:** picking 3 channels blindly. Some problems affect many channels, so luck gets many hits.
- **GlobalSTD:** a simple standard method, also used by ESA. It asks, "how far is this number from its
  all-time average?" If we cannot beat it, nobody needs ChronoScope.

## 2. Run the tests again

These rebuild the results from ESA's data. It is the same test, so it shows the numbers are not made up.
It is not new evidence.

**Make a folder for your results:**

```powershell
New-Item -ItemType Directory -Force E:\ESA-AD\check\mine
```

**Mission1 (EXP-012), about 5 minutes:**

```powershell
.venv\Scripts\python.exe -W ignore -m src.chronoscope.spacecraft.root_channel --root E:\ESA-AD\ESA-Mission1 --half test --threshold 3.29 --json E:\ESA-AD\check\mine\mission1.json
```

**Mission2 (EXP-013), about 2 minutes:**

```powershell
.venv\Scripts\python.exe -W ignore -m src.chronoscope.spacecraft.root_channel --root E:\ESA-AD\ESA-Mission2 --half test --split 2001-10-01 --threshold 3.29 --no-onset-rule --json E:\ESA-AD\check\mine\mission2.json
```

**Mission3 (EXP-016, ON/OFF data as 0/1), about 3 minutes:**

```powershell
.venv\Scripts\python.exe -W ignore -m src.chronoscope.spacecraft.status_channels --root E:\ESA-AD\ESA-Mission3 --split 2004-01-01 --json E:\ESA-AD\check\mine\mission3.json
```

Each prints `channel_... done` while it works, then many numbers. If it says the file `exists`, you
already ran it: change `mine` to a new folder name in every command (and make that folder first).

**Show only the numbers that matter:**

```powershell
foreach ($m in 1,2) { $a = (Get-Content "E:\ESA-AD\check\mine\mission$m.json" -Raw | ConvertFrom-Json).results.Anomaly; "Mission${m}: ChronoScope $($a.rarity.top3) of $($a.events), GlobalSTD $($a.B1_globalstd.top3), random $([math]::Round($a.chance.top3, 1))" }
```

```powershell
$a = (Get-Content E:\ESA-AD\check\mine\mission3.json -Raw | ConvertFrom-Json).groups.'test Anomaly'; "Mission3: ChronoScope $($a.top3.rarity) of $($a.events), GlobalSTD $($a.top3.B1_globalstd), random $([math]::Round($a.chance_top3, 1))"
```

**You should see:**

| Test | ChronoScope | GlobalSTD | Random | Verdict |
|---|---|---|---|---|
| Mission1 (EXP-012) | **51 of 55** | 32 | 18.9 | Pass |
| Mission2 (EXP-013) | **5 of 6** | 1 | 1.4 | Pass, but only 6 problems |
| Mission3 (EXP-016) | **4 of 4** | 4 | 1.3 | **Fail**: no better than GlobalSTD |

**Count the hits without ChronoScope's scoring code.** This compares the top 3 with ESA's list directly.
It should say 51 of 55 for Mission1 and 5 of 6 for Mission2.

```powershell
foreach ($m in 1,2) { $key = Import-Csv "E:\ESA-AD\ESA-Mission$m\labels.csv" | Group-Object ID -AsHashTable -AsString; $hits = 0; $all = 0; foreach ($e in (Get-Content "E:\ESA-AD\check\mine\mission$m.json" -Raw | ConvertFrom-Json).events) { if ($e.category -eq 'Anomaly') { $all++; if ($e.top5.rarity[0..2] | Where-Object { $key[$e.id].Channel -contains $_ }) { $hits++ } else { "Mission$m miss: $($e.id)" } } }; "Mission${m}: $hits of $all" }
```

## 3. Check that the plan came before the result

Anyone can look clever by writing the rules after seeing the answer. So each plan was saved to GitHub
**before** its test. All plans are in `docs/EXPERIMENTS.md`, under these headings:

| Test | Heading to search for | Plan saved | Result saved |
|---|---|---|---|
| EXP-012 | `## EXP-012: Held-out root-channel test` | `c65e193` 13:05, method locked `3dbf6bb` 13:23 | `5230b5d` 13:29 |
| EXP-013 | `## EXP-013: ESA-Mission2 confirmation` | `1d09650` 14:13 | `5a942c0` 14:16 |
| EXP-016 | `## EXP-016: ESA-Mission3 with its status words` | `12d3193` 15:50 | `dbf8bd8` 15:53 |

All on 2026-12-07, Eastern time. The gaps are short because the tests take minutes.

**List every saved version, newest first:**

```powershell
git --no-pager log --format="%h %ad %s" --date=iso -- docs/EXPERIMENTS.md
```

**See what a plan said, before the result existed** (change the code to look at another one):

```powershell
git --no-pager show c65e193
```

**Look for the answer in the plan.** This prints nothing, because "51/55" was not in the file yet:

```powershell
git --no-pager show c65e193:docs/EXPERIMENTS.md | Select-String "51/55"
```

The result version does have it:

```powershell
git --no-pager show 5230b5d:docs/EXPERIMENTS.md | Select-String "51/55"
```

**The stronger check: GitHub's own clock.** The times above come from your PC, and a PC's times can be
faked. GitHub also records when each upload reached it (in UTC, 5 hours ahead):

```powershell
(Invoke-RestMethod "https://api.github.com/repos/PELEDIYAS369/ChronoScope/activity?ref=refs/heads/claude/project-thread-r11cte&per_page=100") | Sort-Object timestamp | ForEach-Object { "$($_.timestamp)  $($_.after.Substring(0,7))" }
```

Look for these. One upload can hold several versions; EXP-012's plan went up inside `88aed37`.

| Test | Plan reached GitHub (UTC) | Result reached GitHub (UTC) |
|---|---|---|
| EXP-012 | 18:06:20 (`88aed37`), method locked 18:23:57 (`3dbf6bb`) | 18:29:07 (`5230b5d`) |
| EXP-013 | 19:13:32 (`1d09650`) | 19:16:32 (`5a942c0`) |
| EXP-016 | 20:50:55 (`12d3193`) | 20:53:53 (`dbf8bd8`) |

**What this cannot prove:** that nobody secretly ran the test before uploading the plan.

## 4. Check one problem with your own eyes

**Step 1.** Paste this whole block once. It saves a small script.

```powershell
@'
import shutil, sys
from pathlib import Path
import pandas as pd
from src.chronoscope.pilot.ranking import rank
from src.chronoscope.pilot.report import write_report
from src.chronoscope.pilot.store import Store
from src.chronoscope.spacecraft.esa_adb import ESAMission

root, wanted = sys.argv[1], sys.argv[2]
mission = ESAMission(root)
event = next(e for e in mission.events() if e.event_id == wanted)
first, last = event.start - pd.Timedelta(days=365), event.start + pd.Timedelta(days=2)
folder = Path("E:/ESA-AD/check/spot_store")
shutil.rmtree(folder, ignore_errors=True)
store = Store(folder, create=True)
store.meta["name"] = f"{Path(root).name} {wanted}"
store.meta["known_events"] = [[str(e.start), str(e.end)] for e in mission.events() if first < e.start < event.start]
for name in mission.target_channels():
    store.append({name: mission.read_channel(name, first, last).dropna()})
    print("read", name, flush=True)
result = rank(store, event.start, event.end)
page = write_report(store, result, "E:/ESA-AD/check/reports/" + wanted)[1]
print("ESA's engineers said:", ", ".join(event.channels))
print("ChronoScope's top 5: ", ", ".join(c.channel for c in result.ranked[:5]))
print("Report:", page)
'@ | Set-Content -Encoding ascii E:\ESA-AD\check\spot_check.py
```

**Step 2.** Make the report for problem `id_120` and open it. It takes about 1 minute.

```powershell
$env:PYTHONPATH = "."; .venv\Scripts\python.exe -W ignore E:\ESA-AD\check\spot_check.py E:\ESA-AD\ESA-Mission1 id_120; Invoke-Item E:\ESA-AD\check\reports\id_120\*.html
```

**Step 3. Look at the plots.** The dashed line is when the problem started. The grey area is what
ChronoScope examined.

- **channel_21, channel_14 and channel_29 are acting strangely.** Before the line they are flat with
  small spikes. At the line they climb to a new level and stay there.
- **channel_42 is normal.** It looks the same before and after the line.

That is the whole idea: would **you** have pointed at the same channels?

**Step 4. Compare with ESA's list:**

```powershell
Import-Csv E:\ESA-AD\ESA-Mission1\labels.csv | Where-Object ID -eq id_120
```

It names channel_14, channel_21 and channel_29.

**Step 5. Now look at a miss.** For `id_156`, ESA names the same three channels, and none is in our top 3.

```powershell
$env:PYTHONPATH = "."; .venv\Scripts\python.exe -W ignore E:\ESA-AD\check\spot_check.py E:\ESA-AD\ESA-Mission1 id_156; Invoke-Item E:\ESA-AD\check\reports\id_156\*.html
```

**Pick your own.** Any ID works if it is a problem from 2007 or later on Mission1. To list them:

```powershell
(Get-Content E:\ESA-AD\check\mine\mission1.json -Raw | ConvertFrom-Json).events | Where-Object category -eq Anomaly | ForEach-Object { $_.id }
```

This quick report uses 1 year of history; the real test used about 7. So the order can differ a little.

## 5. How to tell if I'm fooling you

"I" is Claude, the AI that wrote the code, the plans and this guide.

**We publish our failures.** They are in `docs/EXPERIMENTS.md`. Search for the heading:

| Failure | What happened |
|---|---|
| `## EXP-008` | Asked "which channel moved first?" Found the right one 37 times of 196. Luck alone gives about 38. |
| `## EXP-010` | An improved version of EXP-008. Still no better than luck. |
| `## EXP-015` | Tried to find problems without being told when. Only tied a simple tuned alarm. |
| `## EXP-016` | ON/OFF data. Got 4 of 4, but so did GlobalSTD. |

**The weak points of the good results:**

- **It is not the cause.** A hit means "this channel was affected".
- **Mission1 problems repeat.** The same three channels (14, 21, 29) come up again and again. For problems
  with 3 channels or fewer, just guessing "the usual ones" got 21 of 23. ChronoScope got 19 of 23.
- **Mission1 was not brand new to us.** EXP-008 and EXP-010 had already looked at all of it.
- **Mission2 has only 6 test problems.** Too few to be sure.
- **GlobalSTD looked worse than it is on one kind of event.** We set it up differently from ESA. Done ESA's way, the
  main numbers stay the same, but our lead on "rare events" shrinks on Mission1 and vanishes on Mission2.
- **Do not compare 51 of 55 with the channel scores in ESA's paper (ESA-ADB).** Those methods also had to find
  the problem themselves. We were told when it happened, which is easier. The fair comparison is GlobalSTD
  given the same times.
- **No real customer has used it.** The best test is a new satellite whose answers I have never seen.

**Check that the data are really ESA's.** Run this (about 1 minute):

```powershell
Get-FileHash -Algorithm MD5 E:\ESA-AD\ESA-Mission*.zip | Format-List Hash, Path
```

Then open <https://zenodo.org/records/12528696>, ESA's public page. The `md5` codes there should match:

| File | md5 |
|---|---|
| ESA-Mission1.zip | `80750189d171f5f398fb3d96c49df12b` |
| ESA-Mission2.zip | `0b7505b7f0731ca037ee889ca2a520ce` |
| ESA-Mission3.zip | `34b8a8857e2242fb1f00b368b7421595` |

If one letter differs, the file is not ESA's original. Capital letters do not matter. This checks the
zip files; the tests read the unzipped folders next to them. To be extra sure, unzip again.

**Do not trust me if:**

- your numbers differ from the table in section 2;
- a plan reached GitHub after its result;
- anyone, including me, says ChronoScope finds the cause, or is "100% accurate";
- you show the plots to a satellite engineer and they disagree. **Their opinion is worth more than mine.**
