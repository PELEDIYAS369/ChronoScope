# Pilot runbook

For whoever runs a pilot: from a team's first file to the report. The commands are explained in
[PILOT_QUICKSTART.md](PILOT_QUICKSTART.md).

## The rules

- **Where:** each team gets its own folder outside this repository, e.g. `E:\ChronoScope-pilots\mysat\`, with
  `data\` (what they sent), `store\`, `reports\` and `notes.txt`. Never in git, and not in a cloud-synced folder
  (OneDrive, Google Drive).
- **How long:** delete the folder 90 days after the last report, or sooner if the team asks. Backups too.
- **Who sees it:** only you. Ask the team before anyone else sees it, and that includes pasting it into an AI chat.
- **Which data:** telemetry only. No passwords, keys or command authority. Ask the team to check whether export
  rules (ITAR, EAR or their own country's) allow sending it. If they are unsure, do not take the data.
- **Publishing:** no name, number or chart from a pilot without the team's written yes.
- **Licence:** a university, public research lab or government team may run it free (PolyForm Noncommercial 1.0.0). A
  company may try it for up to 31 days (PolyForm Free Trial 1.0.0), then needs a written licence from you. Have a
  lawyer check that licence before any paid pilot.

## 1. Agree (one email)

Ask for:

1. Telemetry as CSV or Parquet: months if possible, at least 5 days before the first anomaly.
2. The time zone, units, and which channels are states (ON/OFF, modes).
3. Start and end times of past anomalies. **Not yet which channels were affected** (step 4 says why).
4. Optional: the command log.

Tell them: what they get (ranked channels, not the cause), the 90 days, and that a bad result is possible.

## 2. Receive

```powershell
mkdir E:\ChronoScope-pilots\mysat\data
```

Save their files in `data\`. In `notes.txt` write: date received, who sent them, what they allow, and the delete-by
date. Put that date in your calendar; nothing deletes the data for you.

Do not open programs or macros they send. Only data files are needed.

## 3. Import and check

Copy `examples/pilot/demosat.yaml` to `E:\ChronoScope-pilots\mysat\mysat.yaml` and change it. List **all** the
anomaly times under `known_events`, so that they do not count as normal.

```powershell
chronoscope pilot ingest --store E:\ChronoScope-pilots\mysat\store --config E:\ChronoScope-pilots\mysat\mysat.yaml
```

```powershell
chronoscope pilot check --store E:\ChronoScope-pilots\mysat\store
```

Look for: wrong dates, sparse channels, missing channels, states read as numbers. Fix the mapping file, delete
`store\` and import again. **Do all of this before step 4**: changing it after seeing the ranking spoils the test.

## 4. Score past anomalies blind

Blind means that nobody here knows the right channels until our answer has been sent.

1. **Fix the rules first.** Make `events.csv` with the anomalies that count: all of them, unless one has less than 5
   days of data before it. One line each, no channels:

   ```
   id,start,end
   wheel stop,2026-03-01T12:00:00Z,2026-03-01T14:00:00Z
   ```

2. **Rank them all, once:**

   ```powershell
   chronoscope pilot blind --store E:\ChronoScope-pilots\mysat\store --events E:\ChronoScope-pilots\mysat\events.csv --out E:\ChronoScope-pilots\mysat\blind
   ```

   It prints a seal (a long code). Email the seal and the list to the team, with "top 3 channels, one run, default
   settings". That fixes the answers before anyone names a channel.
3. **Only then ask:** "Which channels were really affected in each?" Send them `blind\form.csv` to fill in. Channels they
   do not know stay empty.
4. **Score:**

   ```powershell
   chronoscope pilot score --answers E:\ChronoScope-pilots\mysat\blind\answers.json
   ```

   A hit is at least one affected channel in the top 3. The result is set against luck and a plain z-score. Anomalies
   that could not be ranked count as misses. Send the team `blind\result.html` and `answers.json`, so that they can
   compare the seal.
5. **Report it whatever it is.** No second run with other settings. With fewer than about 10 anomalies, the result
   says itself that the sample is too small to prove anything.

A team that will not send data can do all of this on its own computer with [FIRST_TRY.md](FIRST_TRY.md), with one person running
the test and another filling in the form. For a report on a single anomaly, use `pilot report`.

If the team already told you the channels, the result is not blind. Say so.

## 5. Send the report

Read it first: does the top channel make sense, do the limits show, are the units right? Then send the `.html` by the
channel the team chose, with this:

> Here is the report for [time]. The first three channels behaved most unusually compared with their own history.
> It shows what was affected, not the cause. Was it useful? What did we get wrong?

Write their answer in `notes.txt`. Whether they would have looked there anyway is the most useful thing to learn.

## 6. Finish

- Thank them, and ask two things: may we quote the result, and what would make them pay for it?
- On the delete-by date, check the folder's name, delete it, empty the Recycle Bin and tell the team.

## If something goes wrong

| Problem | Do this |
|---|---|
| "not enough normal history" | ask for older data; under about 5 days it cannot work |
| Nothing is flagged | say so; a ranking without flags is weak |
| Data went to the wrong person, or a laptop was lost | tell the team the same day |
| They ask for automatic alarms | not validated (EXP-015 failed); their own alarms can start a report instead |
