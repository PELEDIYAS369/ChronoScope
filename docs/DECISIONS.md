# ChronoScope — Decision Log

A record of significant architectural, technical, and strategic decisions and **why** we made them. Each entry includes alternatives considered and reasoning. This prevents us from re-litigating the same questions in future sessions.

Format: most recent decisions at the top.

---

## DEC-079: The live alert that makes itself stricter stays out of the product

**Date:** 2027-01-01
**Status:** Accepted with the merge of its pull request

**Decision:** `channels.unusual` keeps the rule of DEC-051. The alert of EXP-079 (the memory of EXP-078, which sets its own level every week) is research code only.

**Why:** on the Hubble Space Telescope, not used before, it kept to 0.82 wrong messages a month, where the same memory with a fixed level sent 2.95. But it found only 39 of 476 troubles (8%), and 5 of the 30 that are not about guide stars. At least 40% was the mark, both times.

**Rejected:** a lower mark because most of Hubble's troubles hardly show in the public readings. That was seen afterwards; the marks were fixed before.

**Consequences:** live alerts are still not validated. Kept for the next try: the alert watches its own wrong messages. To change: one level for all signals silences the good ones too, so every signal should get its own. The next test needs readings that run all day, and a check before the test that the troubles can show in them at all.

---

## DEC-078: The live alert that remembers earlier troubles stays out of the product, the memory is kept for the next try

**Date:** 2027-01-01
**Status:** Accepted with the merge of its pull request

**Decision:** `channels.unusual` keeps the rule of DEC-051. The alert of EXP-078 (status signals that changed in a noted trouble count more when they return) is research code only.

**Why:** on INTEGRAL, not used before, it found 112 of 156 troubles from the control team's reports (72%), the best alert before 21. But it sent 2.06 wrong messages a month, and one was the mark. Nearly half of the troubles are one that keeps returning; without it 45 of 88 were found (51%).

**Rejected:** a level that sets itself from the wrong messages, used afterwards and called a pass. It gives 97 found with 0.98 wrong a month on the same data, but it was chosen on the test itself, and without the commonest trouble it finds 33%.

**Consequences:** live alerts are still not validated. The next try keeps the memory, lets it set its own level, and needs a spacecraft, or years, not used yet. The memory helps only a team that notes its troubles, and only with troubles that return.

---

## DEC-077: The live alert with status signals stays out of the product, the status signals are kept for the next try

**Date:** 2026-12-30
**Status:** Accepted with the merge of its pull request

**Decision:** `channels.unusual` keeps the rule of DEC-051. The alert of EXP-077 (measured values as in EXP-075, and beside them status signals, where a single one is enough) is research code only.

**Why:** on RXTE, not used before, it found 17 of 44 troubles that the team had written down (39%) with 1.26 wrong messages a month. The marks were 40% and one a month. The same alert without status signals found 8, a simple limit 5.

**Rejected:** changing the allowance afterwards and calling it a pass. With less for the measured values the same test gives 16 to 18 found with 0.8 to 0.9 wrong a month, but that was chosen on the test itself.

**Consequences:** live alerts are still not validated. The next try starts from the status signals, not from the measured values, and needs a spacecraft that was not used yet.

---

## DEC-076: The live alert that learns from marks stays out of the product

**Date:** 2026-12-29
**Status:** Accepted with the merge of its pull request

**Decision:** `channels.unusual` keeps the rule of DEC-051. The learning of EXP-076 (level and channel weights from the team's marks, checked on the team's own past, every version kept) is research code only.

**Why:** on NICER, not used before, it found 15 of 69 troubles that the team had written down, the same alert without learning 14. The marks were 40% found and a clear lead over no learning. Only the lead over a simple limit was reached (6 found). In practice on five missions it had been 140 against 112 of 242.

**Rejected:** a more flexible learner. More than 100 variants were tried in practice and weights for single channels added 3 troubles of 242. With about nine troubles a year there is little to learn from.

**Consequences:** live alerts are still not validated. The level learned from wrong messages alone is worth keeping: it held them below one a month on a spacecraft it had never seen. The next try should add signs rather than learning, first of all status flags that almost never change.

---

## DEC-075: The live alert that counts jumps stays out of the product

**Date:** 2026-12-29
**Status:** Accepted with the merge of its pull request

**Decision:** `channels.unusual` keeps the rule of DEC-051. The rule of EXP-075 (far jumps of several channels, all channels together and weak signs, with a level that sets itself) is kept as research code only.

**Why:** on Suzaku, a satellite not used before, it found 21 of 76 troubles that the team had written down, with 0.70 wrong messages a month. The mark was 40% found. Today's alert found 29, with 4.79 wrong messages a month. The new rule was clearly better than a simple limit (10 found), so one of three marks was reached.

**Rejected:** a looser level that would have found 42% with 1.36 wrong messages a month. It was picked on the test and still misses the mark.

**Consequences:** live alerts are still not validated. The self-set level is the part worth keeping for the next try, because it held the number of wrong messages on a spacecraft it had never seen. Star tracker and pointing troubles left few traces in the readings used.

---

## DEC-074: The live alert for a whole spacecraft stays out of the product

**Date:** 2026-12-28
**Status:** Accepted with the merge of its pull request

**Decision:** `channels.unusual` keeps the rule of DEC-051. The rule of EXP-074 (a sum of weak signs with a stricter level, no repeated messages, and a sign for all channels moving together) is kept as research code only. Live alerts are developed and tested on spacecraft data only from here on.

**Why:** on two space telescopes not used before it found 8 of 35 troubles that the mission teams had written down, against 14 for today's alert and 11 for a simple limit. It sent fewer wrong messages than today's alert (1.0 instead of 4.4 a month), but missed all three marks set before.

**Rejected:** offering the simple limit instead. Its level of 30 standard deviations was picked on the test, and it finds 31%, below the mark of 40%.

**Consequences:** live alerts are still not validated. The next try should count how far several channels go at once, and be tested on TESS sectors that are not published yet.

---

## DEC-073: The learned live alert stays out of the product for now

**Date:** 2026-12-28
**Status:** Accepted with the merge of its pull request

**Decision:** `channels.unusual` keeps the rule of DEC-051. The new rule of EXP-073, a weighted sum of signs with weights learned from people's marks, is kept as research code only.

**Why:** on a river, in years not used before, it found 11.0% of 1,114 marked troubles against 4.2%, with 74% instead of 67% of the messages right. But it failed the comparison with a simple limit, which sent fewer wrong messages (0.43 instead of 0.64 per sensor and year), and at a weather station it was of no use: 2.3 wrong messages per sensor and year, most of them because it rained.

**Rejected:** using it with a threshold of 5, which would have passed. That was seen only after the test.

**Consequences:** live alerts are still not validated. The next test needs another place, with the threshold of 5 and a rule for channels that rest at one value fixed before.

---

## DEC-072: Restarts, power cuts and updates

**Date:** 2026-12-28
**Status:** Accepted with the merge of its pull request

**Context:** a computer that runs live mode for a month is restarted, loses its power and gets a newer version. Only the end of the process had been tested (DEC-054). `tests/live/computer/run.py` sets up version 0.5.1 by the guide on whole virtual computers (Linux service, Docker, Windows Server 2022), with telemetry
every second, and restarts them, cuts their power, updates and goes back. Nothing is done by hand after a restart. `tests/live/deploy/power_cut.py` cuts the power of a file system alone, many times in minutes.

**Found:** 0.5.1 came back by itself on all three. But nothing that it wrote was forced onto the disk, so the last seconds before a power cut were still in the computer's memory. Marked times and answers were lost, and reports were left empty for good, since a file that was there counted as written.
On Windows, one cut also damaged the file that lists the samples, and live mode did not run until a backup was restored. In all other cuts the samples were complete, because the source still had them and the file systems happened to write the store's files in a good order; nothing in ChronoScope made sure of it.

**Decision:**
- *On the disk before it counts:* a mark, an answer, a report or a message is written through to the disk. New sample files are on the disk before the list that names them, and that one before anything it replaced is deleted.
- *An empty report* is written again. If its mark was lost too, the log names the time, so that it can be marked again.
- *A damaged store* says which file it is and to restore the newest backup, instead of failing without a reason.
- *Updates take one command*, which makes a backup first: `deploy/systemd/update.sh` on Linux, `install.ps1` on Windows, which now also keeps the interval, port and backup settings given before. pip keeps a program that has the same number, so both force it.

**Checked:** the marks were made up to 25 seconds before the cut, the worst moment. "Before" is 0.5.1, and for some of the file system cuts the code just before this change, which writes in the same way.

| | before | this change |
|---|---|---|
| Whole computers, Linux and Docker: cuts that lost a mark | 8 of 20 | 0 of 20 |
| Whole computer, Windows: cuts that lost a mark | 9 of 12 | 0 of 18 |
| Whole computers: cuts that damaged the store | 1 of 32 | 0 of 38 |
| File system alone (ext4, xfs), files as the source: cuts that lost marks | 34 of 34 | 0 of 34 |
| File system alone (ext4), Kafka as the source: cuts that lost marks | 10 of 10 | 0 of 10 |
| Samples missing after a cut that left the store readable | 0 | 0 |

Update from 0.5.1 and going back, with the same data and with the backup: nothing missing. A live round takes as long as before (1,000 channels: 5.7 s against 5.5 s to store).

**Not shown:** a disk that loses its own cache or lies about writing, a real power plug, macOS, databases and MQTT as the source (Kafka was tried on the file system alone). The alerts of the round that a power cut ends can be missed: its samples may be stored before they are checked.
Windows itself stopped at its recovery screen after two power cuts in a row and waited for a person; the guide says how to change that. One virtual Windows no longer started at all after its second cut with this change ("A disk read error occurred"), before ChronoScope could run. The likely cause is the test, which ended the virtual machine in the middle of writing its own disk image. It now halts the machine first, and that did not happen again in 20 cuts.

---

## DEC-071: Live mode with bad data

**Date:** 2026-12-28
**Status:** Accepted with the merge of its pull request

**Context:** a team that leaves live mode running must be able to take silence for "nothing is wrong". DEC-070 left open that one sample dated in the future hides that the data have stopped. `scripts/live_stress_check.py` gives live mode 36 kinds of bad data and live problems (wrong dates, huge numbers, broken lines, late and repeated data, sensors that go away or appear), each as one growing file, as a file per round and with the unusual-change alerts. After them come a real change, a value outside the team's limits, a marked time and a silence. All that had to be told was told in 56 of 102 runs.

**Decision:**
- *Newest data:* samples dated more than a day after the computer's clock do not count, nor does a channel ahead of the clock while most are not. A store that lies mostly in the future (a simulated mission) is taken at its word. `pilot status` also goes by when samples last came in, which no wrong date can change.
- *Past range:* numbers of at least 1e15 and the usual markers of a missing reading (-9999 and the like) are left out if they are rare and far from everything else, and so are up to three samples a thousand ranges away. They raise an alert the first time. The same numbers of at least 1e15 before an event are left out of its ranking; everything else in the ranking stays as it is.
- *New samples more than a day apart* are measured each against what came before them.
- *CSV files:* at most 1% of the lines, or three, may be broken and are left out and counted. When the last four lines cannot be read, the logger writes in another way from now on, and that is a problem to be told, not lines to be dropped.
- *One bad thing at a time:* a file, a channel or a marked time that fails does not hold up the others, and is told.
- *A channel that is gone* is told to the `problems` targets when `expect_data` is set, after that time or twice its own longest gap, whichever is longer.

**Checked:** all 102 runs are right now. EIRSAT-1's ground test (255 channels, seven faults) and in-orbit data of Quetzal-1 (95 channels) were replayed round by round: all 13 answers are the same as after one import, also with bad lines mixed in. All 149 anomalies of ESA Missions 1 and 2 get the same answer as before (143 right). A live round takes as long as before (1,000 channels: 7.6 s against 7.4 s).

Live mode then ran for five hours with 100 channels, a new line every second and a round every 5 s, with and without bad lines (`scripts/live_soak.py`). It was killed and started again half-way. All 19 faults put in were alerted and named first in their reports, no good sample was lost, and the end of the data was told. Memory levels off, at about 660 MB without bad lines (the version before: the same) and 820 MB with 95 of them; a round stays near one second. The faults were large ones on made-up data, so this shows endurance, not that alerts are right.

**Not shown:** that the live alerts are right. They are still not validated. Databases, Kafka and MQTT were not part of this check.

---

## DEC-070: Files as teams publish them load at the first try

**Date:** 2026-12-28
**Status:** Accepted with the merge of its pull request

**Context:** the first command that a team would type (`pilot start` and the name of the file or folder) was tried on nine published files and folders of EIRSAT-1, Quetzal-1, Mars Express, OPS-SAT and Aalto-1 (its radiation monitor). 7 of 9 failed in version 0.5.1.

**Decision:**
- *Ask instead of stop.* This revises DEC-069 for a clock that only counts: at a terminal `pilot start` asks what it counts and when it was zero. In a script it still stops with one message. It never guesses.
- *Files of several kinds in one folder:* the largest kind is read and the others are named. DEC-069 stopped there.
- *Excel workbooks* are read with python-calamine (MIT, wheels for Windows, macOS and Linux), as a new default dependency.
- *A few samples dated more than a year away from all others* (at most 1% of a channel) are not used for a ranking, and are counted in `pilot check`. One line dated 1970 had made all 20 channels of a test unusual, and had passed as 40 years of history.
- *Files of two machines* with the same columns and times are refused, and so are workbooks where Excel turned only some times into dates.
- *CSV files are read in parts of 32 MB.* The stored samples are the same.

**Checked:** 3 of 3 rankings on Mars Express power data and both problems of a 1.2 GB compressor file are identical to 0.5.1. So are the seven of EIRSAT-1 and all 149 anomalies of ESA Missions 1 and 2 (143 right, as before). A workflow runs the first commands on real files under Windows, macOS and Linux (`scripts/first_try_check.py`).

**Not shown:** a better hit rate, or how a person who does not know the program gets on.

**Still open:** in live mode one sample dated in the future can keep the warning about missing data from coming. (Repaired: DEC-071.)

---

## DEC-069: What a practice trial with untidy data changed

**Date:** 2026-12-27
**Status:** Accepted with the merge of its pull request

**Context:** version 0.5.0 was installed on an empty Linux computer and taken through [FIRST_TRY.md](FIRST_TRY.md) with real data in the form a team has it: the published files of EIRSAT-1 (the satellite's own clock, 16 files of four kinds, up to 258 columns), and a train compressor (MetroPT2) rewritten as monthly exports with decimal commas, drop-outs, lost hours, repeated rows and one month from a logger that writes its dates another way. 9 of 32 commands ended in an error.

**Decision:**
- *A number too large for single precision no longer spoils a ranking.* EIRSAT-1 has packed bits that read as 1.11e53. They became an infinity, and in a 30-minute report all 252 channels had the same score, with nothing but technical warnings to show for it. Such a channel is now scaled by a power of two first. `pilot start` reads rows of 30 or more digits as patterns, not numbers.
- *A clock that only counts can be used.* `pilot start` names the column; `--epoch` (`source.epoch`) gives the moment it was zero; the list of problems may use the same counts.
- *A folder is looked at before the import.* Files that do not belong together are named at once, not after some of them are stored. Files that write the time differently are read, unless day and month could be mixed up. An import that failed leaves nothing behind.
- *Smaller things:* row numbers without a column name are left out, a log file gets every line at once, a large import says that it takes time, and the example commands use a date that the data have.

**Rejected:** guessing the unit or the start of a counting clock, or joining files of different kinds by themselves. A wrong guess moves every problem to another time.

**Not shown:** a better hit rate. On EIRSAT-1's seven ground-test faults an affected channel was among the first three for 4 before and 3 after, a plain z-score 3; seven are too few to tell, and the one that changed is a tie between equal scores. The person who ran the trial knew the program, so it does not replace a new user.

---

## DEC-068: Weak hints are added to the order of short events

**Date:** 2026-12-27
**Status:** Accepted with the merge of its pull request

**Decision:** in events of at most two hours, with at least 1,000 earlier stretches of that length, `pilot rank` adds three weaker hints to the score that the order goes by: half the channel's own score, half the score of a move against its three closest channels, and the score of repeated values. What is called unusual, longer events and live alerts stay as they are. This replaces DEC-067 where there is enough history.

**Why:** on 715 odd stretches marked by hand at weather towers not used before, the right sensor is among the first three for 51%, with version 0.4.0 for 45%, interval of the lead 3 to 8 points (EXP-072). In practice it was no worse on ESA Mission 1, on the test plant and in the greenhouse, and lost one of 175 position troubles of drones.

**Rejected:** the same with any length of history. Stuck sensors gain, but mechanical drone troubles fall from 88% to 56%.

**Consequences:** the score shown for a short event is now a sum, so it can be 3.29 or more without the mark "unusual"; the report says so. Scores of short events are not comparable with those of version 0.4.0.

---

## DEC-067: Short events keep their order

**Date:** 2026-12-27
**Status:** Accepted with the merge of its pull request

**Decision:** in events of at most two hours `pilot rank` goes on ordering by what the other channels do not explain (DEC-057, DEC-060, DEC-061). A channel's own score is not mixed in.

**Why:** the mean of the two was better at four of five places in practice, but on 572 real failures not used before its lead was 1.5 points, with an interval from minus 0.6 to plus 3.6 (EXP-071). The rule set before the test was a clear lead. In practice it also lost 5 of 81 drone troubles (GPS and mechanical).

**Rejected in practice:** the sum of the own score and the largest of the other scores. Better on real sensor failures, but stuck sensors fell from 41% to 12% and mechanical drone troubles from 88% to 59%.

---

## DEC-066: No answer is called "sure"

**Date:** 2026-12-26
**Status:** Accepted with the merge of its pull request

**Decision:** `pilot rank` and its report do not label an answer as "sure", and nobody is told that a kind of answer is right nine times out of ten. The sentence in the licence about missed problems and wrong channels stays as it is.

**Why:** the label was right for 93% on the data it was made on and for 77% (24 of 31) on two rivers not used before, where 90% was the mark (EXP-070). For live alerts no rule came close even in practice.

**What could be said instead:** with a clear lead of the first channel 68% of the answers were right in that test, without one 42%. So the report says "clear lead" or "no clear lead" with these numbers, only where it was tested: events of more than two hours (90 of 128 and 109 of 252 right, corrected on 2026-12-27; the first count also held answers that do not show the note) with at least 15 channels. In shorter events there were too few cases (3 with a clear lead, 1 right), so nothing is said. The order does not change.

---

## DEC-064: In long events a channel's restlessness is compared with the day before

**Date:** 2026-12-26
**Status:** Accepted with the merge of its pull request

**Decision:** in the sum of DEC-063 the restlessness over the whole event is no longer compared with months of history as it is. For every two hours of the event it is divided by the restlessness of the day before the event, and that ratio is compared with the same ratio in the past. It counts three times.

**Why:** months of history mix storms and calm days, so a sensor that becomes restless on a calm day looked ordinary. On 720 real troubles the right sensor is among the first three for 36% instead of 28% (EXP-066, lead 5 to 11 points). No loss on used data: 64 of 68 long anomalies of ESA Mission 1.

**What failed all the same:** the marks of that test (52% of all, 35% beyond two days, turbidity better than BARO) were missed. It goes in because it is better than what it replaces on the same troubles, not because the job is done.

**What to know:** the start time matters more now. Noted two hours too late, the gain is gone; noted too early, it stays. The guide says: when in doubt, take the earlier time.

**Rejected:** stronger versions without the first-day score or without the shift against the other channels. They were up to 2 points better on the river and lost up to six ESA anomalies.

---

## DEC-063: Events longer than two hours are ordered by the whole event

**Date:** 2026-12-26
**Status:** Accepted with the merge of its pull request

**Decision:** in events longer than two hours `pilot rank` orders the channels by a sum of four rarities: the 5-minute score of the first day (as before), the order for short events on the first two hours, how restless a channel is over the whole event, and how far it has
moved away from the other channels. Up to two weeks are looked at, and 120 days before.

**Why:** the 5-minute score looks for one jump or one new extreme on the first day. A dirty or drifting sensor often shows neither. On 549 real troubles in a river not used before the right sensor is among the first three for 52% instead of 45% (EXP-065). No loss on used data: 64 of 68 long
anomalies of ESA Mission 1, 63 before.

**What does not change:** what is called unusual (the 5-minute score, 3.29), the comparison with past events, early answers, and fleet reports, where no time of the fault is given.

**What it does not do:** troubles of more than two days are right for 35% only. The report says so and suggests marking the last day as well.

**Rejected:** the four parts one by one, and the sum without the last one, which was level in the river and behind in the lakes. About 200 combinations were looked at on used data.

---

## DEC-062: The score for a jump out of a calm spell is not used

**Date:** 2026-12-26
**Status:** Accepted

**Decision:** `pilot rank` stays as it is after DEC-061. The score of EXP-064 (`out_of_calm`) stays in the code for the record of the test and is not called by the product.

**Why:** in practice it lifted real river failures from 62% to 70%. On 50 new real failures in three lakes the gain was 2 points, with an interval from minus 6 to plus 11, and it was behind when a whole instrument failed. The mark, written down before, was a gain above zero.

**What the same test showed:** the order in use has the right sensor among the first three for 64% of those failures, against 48% for the best simple method.

---

## DEC-061: Short events also look for a channel that stands still

**Date:** 2026-12-26
**Status:** Accepted with the merge of its pull request

**Decision:** a third score joins the two of DEC-060 in `pilot rank`: how rare is the longest run of equal samples in the event, compared with every earlier stretch as long. The largest of the three counts. The new one needs a run of at least half the event, has
to be three times as rare, and has to stand out (1.3).

**Why:** a value that does not change was an ordinary value to every other score. Among about 35 real river sensors a frozen one is among the first three for 75% instead of 17% (EXP-063, freezes put in). No group of the data used before got worse.

**What it does not do:** on 201 real failures the result stays at 57%, below the mark of 64%, because few real failures are a full standstill. Sensors that often rest, such as a rounded pH value, gain nothing.

**Not an alarm.** EXP-043's alarm for frozen sensors failed and stays out. This only orders the channels of a trouble that is already known.

**Holes in the data:** a channel that sends nothing for three of its usual steps in the event gets no such score. Otherwise the value it sent last seems to stand still.

**Rejected:** a smaller allowance. It finds more frozen sensors (57% instead of 46% in the greenhouse) but loses a case in a test plant.

---

## DEC-060: Short events also look for a steady difference between channels that measure the same

**Date:** 2026-12-26
**Status:** Accepted with the merge of its pull request

**Decision:** next to the order of DEC-057, `pilot rank` predicts every channel from the other channels at the same moment only, and scores how far its mean over half the event is from that. The larger of the two scores counts. The new one counts only where the
others explain at least 90% of the channel, where it is twice as rare as the first, and where it stands out at all (1.3).

**Why:** a wrong but steady value was new to the old score for one sample only, and a slow drift never. On 776 faults in 97 real sensors the broken one is among the first three for 73% instead of 70% (EXP-062): drifting 74% instead of 66%, stuck 37% instead of
30%, shifted 88% instead of 91%. On used data real drones go from 67% to 74%, GPS stays level, and a test plant loses 2 of 109.

**Channels whose data are late** are left out of the comparison (no sample for three of their usual steps at the end of the event). Otherwise the last value they sent stands still and a healthy channel next to them looks wrong. A test of live mode showed this
before the merge.

**A sensor without neighbours gains nothing,** so it can lose a place to one that has them. In the invented example of `pilot start` the battery voltage now comes before the radio temperature that drained it; both stay among the first three.

**Not used** in the cases in which DEC-057 is not: early answers, named load channels, more than 400 channels, too little history.

**Rejected:** counting it for every channel. It finds more in the solar wind (74% instead of 65%) but costs GPS troubles, about 55% instead of 80%.

---

## DEC-059: Names from the data are text everywhere, and what stays open is written down

**Date:** 2026-12-24
**Status:** Accepted (merged, PR #116)

**Decision:** channel, satellite and parameter names count as input from strangers. They are escaped for each place they go to (reports, Slack, Grafana, the research pages), and line breaks are taken out of e-mail subjects and `alerts.log`. Reports also carry a
content policy under which nothing can run. Evidence packages, the only request that writes large files, are made one at a time and not on a nearly full disk. What was found and left open is listed in `docs/security/THREAT_MODEL.md`.

**Why:** a check of the code against the threat model found that a name could become a disguised link in Slack or stop an e-mail about a real problem. Each repair has a test that fails on the old code.

**Rejected:**
- *Refuse unusual names at import:* they come from the team's own systems, and a refused channel is lost data.
- *Slow down failed sign-ins:* personal tokens are 256 random bits, and a lock would let anyone shut the team out.

**Limits:** the developer checked their own code. It does not replace a review or a penetration test from outside.

---

## DEC-058: One command for a first try, and dates that countries read differently are refused

**Date:** 2026-12-24
**Status:** Accepted (merged, PR #115)

**Decision:** `pilot start DATA --problems LIST` looks at a CSV or Parquet file, writes the mapping file, imports the data and runs the sealed test of DEC-042. Where a file can be read in two ways it stops and names the option that settles it. A date such as
03/02/2026 is refused where a time is typed or listed; in a list of problems it is accepted when one clear date (13/02/2026) settles the order.

**Why:** following the old guide from an empty folder with ordinary exported files failed in several places. The worst was silent: 03/02/2026 was read as 2 March, so the test ranked the wrong day, and a test can be fair only once.

**Rejected:**
- *Guess and warn:* a warning is easy to miss, and the wrong result looks like a real one.
- *A setup wizard with questions:* it cannot be repeated or checked by a colleague. The mapping file can.

---

## DEC-057: Short events are ordered by what the other channels do not explain

**Date:** 2026-12-24
**Status:** Accepted

**Decision:** for events of at most 2 hours, `pilot rank` predicts every channel from the other channels now and from all channels 1, 5 and 30 samples earlier, learned on the normal past. The finer score (DEC-046, DEC-052) then runs on what is left over,
and the order goes by that. A channel that is unusual alone and clearly less so after this gets the note "perhaps only a reaction". One that is unusual before or after is marked unusual. Both scores are in the evidence package (`score`, `score_alone`).

**Why:** in a controlled machine everything reacts to a trouble and can hide the part that failed (EXP-058). On 198 troubles of real drones the system that failed was among the first three for 64% instead of 52% (EXP-059), and nothing was lost on a test
plant and on computer faults. On 60 sensor failures of a simulated drone it was 80% instead of 25% (EXP-060).

**The old order stays:**
- where no channel reaches 1.3 by itself, because then there is nothing to explain. Without this rule GPS troubles got worse; with it they are level, 80% of 40, all on used data, and 10 of 10 in a simulator (EXP-060);
- for early answers in live mode, which were tested with it (DEC-048);
- when load channels are named (`channels.operating`, DEC-049);
- with more than 400 channels and states, or fewer than five normal samples for every number to learn.

**Rejected:**
- *Predict from the past alone:* 54%, hardly better than before.
- *Leave out channels that measure the same thing:* no real gain on GPS, and a loss on mechanical troubles.
- *Average the old and the new order:* 51% on the practice days, no better than the old one.
- *Name the part that moves first:* no gain in practice, as in EXP-010.

**Limits:** on real drones the gain was in mechanical and electrical troubles; the other kinds are about level. A short event on two weeks of 86 channels, a value every second, took 22 seconds instead of 12 on four processor cores.

---

## DEC-056: Problem messages come from the web page's service when live mode itself is down

**Date:** 2026-12-23
**Status:** Accepted (merged, PR #102, #105 and #109)

**Decision:** a `notify` target gets alerts and problems only when its `send` setting asks for them. Live mode tells about its own data: a channel outside the team's limits, data that cannot be read or stop arriving (`pilot/notices.py`).
`pilot listen --config` tells what live mode cannot say: that it is dead, hangs, or was stopped and forgotten, that the disk is nearly full, that the newest backup is over two days old, and that the certificate is about to expire
(`pilot/guard.py`). Each is told once, again after each day it lasts, and once when it is over.

**Why:** before this, live alerts were written down but sent to nobody, and a dead live mode was silent. That is the failure a team is least likely to notice, because no message looks like a quiet day.

**Rejected:**
- *A third service only for watching:* one more thing to install, and it can die as quietly.
- *One shared state file:* a live mode that hangs may still be alive, so two processes would write the same file. Each keeps its own.
- *Send everything to every target:* the live alerts are not validated, and people stop reading a channel that is often wrong.

**Limits:** if the whole computer or its network is down, no message comes. For that a team's own monitoring has to ask `GET /health` from another computer.

---

## DEC-055: A token for each person and the team's own certificate, no sign-in with company accounts yet

**Date:** 2026-12-23
**Status:** Accepted (merged, PR #100 and #104)

**Decision:** `pilot people` makes a token for each person, full or read-only, and the store keeps only its hash. Removing a person works at once. A log says who marked, answered or packaged what. `pilot listen` serves https with a certificate
from the team's own authority and takes over a renewed one without a restart.

**Why:** with one shared token nobody could say who gave an answer, and every person who left meant a new token for everybody.

**Rejected:**
- *Sign-in with the organisation's accounts (SSO), and tokens that expire:* they depend on each team's system, and no team has asked yet.
- *Only a proxy in front for https:* it still works, but a small team should not need one.
- *Tokens in the backup:* an old backup would let a person who was removed since back in.

**Limits:** the log is for colleagues of good will. Whoever can write to the store folder can change it, so it is not evidence.

---

## DEC-054: Backups while live mode runs, ready setups for Linux, Docker and Windows, and a time limit for samples

**Date:** 2026-12-23
**Status:** Accepted (merged, PR #91, #93, #94, #97 and #103)

**Decision:** `pilot backup` copies a store into one zip without stopping live mode. Chunk files never change once written (DEC-038), so it copies the chunks one `meta.json` lists, and reads that file again if some were replaced meanwhile. A backup
counts only after it was read back and checked; with `--keep`, older ones are deleted after that. `pilot restore` checks every file and writes only into an empty folder. Ready setups start live mode, the web page and a nightly backup: Docker Compose, systemd
units, and Windows scheduled tasks. `keep_data` deletes samples older than the time a team sets, at least 90 days; it is off by default. `--version`, `pilot status` and sealed answers name the version, the commit and a hash of the code.

**Why:** a team cannot depend on a program that ends with the login session, or on a store it cannot get back. CI kills the process, backs up while it runs, loses the store and restores it, with all three setups on fresh machines.

**Rejected:**
- *Stop live mode for the backup:* nobody would be watching meanwhile, every night.
- *Tell teams to copy the folder:* a copy taken while live mode writes can mix two states.
- *Delete old samples by default:* the ranking needs history, and what is deleted does not come back.

**Limits:** backups are not encrypted. A restart of the whole computer is not part of the test, and none of the setups has run at a team. There is no ready setup for macOS.

---

## DEC-053: Name the step that should have come and did not

**Date:** 2026-12-23
**Status:** Accepted (merged, PR #111)

**Decision:** for events of at most 2 hours, the hints next to the ranking name up to three late steps: changes that practically always (95%) follow another change and were at least twice as late as usual (`pilot/steps.py`). They appear in
`pilot rank`, reports and incident packages. The ranking itself does not change.

**Why:** no score found the signal when both of its states are usual and only the order is wrong (34 of 100 lathe faults, EXP-056). On a station not used before, the new list has the wrong signal in the first three for 66% of 54 kinds of fault, the
shipped score for 25% (EXP-057).

**Rejected:**
- *One mixed score:* it loses up to 4 of the 48 lathe faults that the shipped score finds.
- *Rarely seen pairs of states:* a machine that stops makes all pairs rest; 18% on made-up station faults.
- *An alarm of its own:* its hits were only measured inside marked events.

**Limits:** no real sensors and valves tested. Signals with more than six states, steps seen fewer than 20 times, waits across a break in the recording and waits overdue long before the event are left out. At most the 100 signals that changed
last are used; with 100 busy ones it takes about 8 seconds.

---

## DEC-052: Count steps outside the usual range in widths of that range

**Date:** 2026-12-23
**Status:** Accepted (merged, PR #107)

**Decision:** in the score for events of at most 2 hours (DEC-046), how far a channel went outside its recent range counts from the width of its past range on, not from the largest such step of the past alone. The early answer uses the
same rule. The old rule stays available for the experiments that used it (`plant_score(..., by_range=False)`).

**Why:** a channel that never left its recent range in the past had no such step to compare with. The division then used a tiny constant, and the score depended on the unit: memory in bytes came before delay in seconds. On 430 faults in two
computer systems not used before, the right service was among the first three for 88% instead of 57% (EXP-054). The older tests keep their results.

**Rejected:**
- *A plain z-score, or the shift of the mean:* better on the computer systems (93% and 91%), far worse on the test plant (24 and at most 27 of 58 first, against 39).
- *Answer with minutes of history:* the written mark was missed, because the z-score was clearly ahead. `pilot rank` still asks for about four days.

**Limits:** with a start marked a minute late, 28 instead of 30 early answers were right on the plant's newer attacks. A channel that had never changed at all still gets a very high score, whatever its unit.

---

## DEC-051: Repair the single-channel live alert; no alarm for several channels together

**Date:** 2026-12-23
**Status:** Accepted (merged, PR #99)

**Decision:** the optional unusual-change alert (`channels.unusual`) keeps its rule from DEC-043 with two repairs (`src/chronoscope/spacecraft/change_alert.py`): a change smaller than one step of the sensor is ignored, and a channel
that only rises, such as a packet counter, is watched by how fast it rises. A restart of a counter is told, a full counter that starts again is not. The alert stays off by default and marked unvalidated.
Saved alert state from before is built again from the store, and earlier alerts are kept.

**Why:** on 11 years of ESA Mission 1 the repaired alert found as many anomalies as before, 43 of 79, with 147 instead of 446 other alarms (EXP-050). On EIRSAT-1 it found the same 5 of 7 real faults with fewer other alarms on the
ground, but hardly fewer in flight (EXP-049).

**Rejected:**
- *An alarm when three channels jump together:* it failed twice. On EIRSAT-1 it found 5 of 7 faults but alarmed 3.7 times a week in flight. With two samples in a row it was nearly free of false alarms on ESA Mission 1, 3 in
  11 years, but found only 12 of 79 anomalies.
- *Ask every channel for two samples in a row:* 21 instead of 35 anomalies with the simple threshold. Not tried on the repaired rule.

**Limits:** no pass on real machines yet. About two of three alarms still point at nothing that ESA labelled. A single lost reading can still move the mean of five samples enough.

---

## DEC-050: Late data send a new message only when they change the answer

**Date:** 2026-12-23
**Status:** Accepted (merged, PR #95)

**Decision:** in live mode a report is still updated whenever samples of the marked time arrive late, and the API answer with it. A new message to the notify targets is sent only when the first channel is another
one, or when other channels among the first three stand out than before.

**Why:** on two real satellites followed live, whose channels arrive minutes apart, three marked times would have sent 18 messages; with the rule it is 5 (EXP-048). People stop reading messages that repeat themselves.

**Rejected:**
- *Wait until every channel has arrived:* one slow or dead channel would hold up every report.
- *Never send an update:* late data can change which channel to look at, or show that nothing stands out after all.

**Limits:** a change in second or third place that does not stand out is only in the report.

---

## DEC-049: A team can name the channels that say what its machine was asked to do

**Date:** 2026-12-23
**Status:** Accepted (merged, PR #92)

**Decision:** `channels.operating: [engine_speed, load]` in the mapping file names up to six channels. For events of at most 2 hours, `pilot rank`, reports, alerts and `pilot blind` take the part of each numeric
channel that follows them out first, with a quadratic fit on past samples, and a slow shift from the half hour before the event counts as unusual too (`src/chronoscope/spacecraft/operating.py`). The named channels
are not ranked. Without the setting nothing changes.

When no score reaches the 3.29 level and the history holds fewer than about 1,950 stretches of the event's length, the report says that the history is short and that the order is the best hint, not "Nothing stands
out".

**Why:** on a ship engine with slowly growing faults the shipped score was right for 6 of 13 runs, with the load allowed for 13 of 13 (EXP-047).

**Rejected:**
- *Choose the operating channels automatically:* a channel picked from the data can be the faulty one, and its fault would then be explained away. The team knows what it commands.
- *Add the slow shift for everyone:* without the load fit it did not help on the test plant, where faults are sudden.
- *Use it for events longer than 2 hours:* not tested.

**Limits:** a fault in a named channel itself is not ranked. Tested on one engine at a steady load. A channel that follows the load with a long delay is only partly corrected.

---

## DEC-048: Live mode gives a first answer within minutes when a channel already stands out

**Date:** 2026-12-23
**Status:** Accepted (merged, PR #90)

**Decision:** after a time is marked, `pilot watch` ranks the channels with the data from its first 2, then 5, then 10 minutes, as those arrive. The first time a channel is over the 3.29 level it writes and
sends an early answer, `anomaly_..._early.html`, with `status` `"early"`. The answer says that it may change. The full report comes as before, once data up to the end (30 minutes if none was given) are in.
If nothing stands out in 10 minutes, only the full report comes. When all data are in already, there is no early answer.

**Why:** the wait was 30 minutes whatever the fault did. In EXP-046, on attacks that were never opened before, 31 of 32 early answers were right, and the first answer was as good as the one at 30 minutes.

**Rejected:**
- *Answer at 2 minutes always:* at that time 19 of 51 attacks had no channel over the level, and an answer there would be a guess.
- *Replace the full report:* faults that build up slowly show only later, and the early answer rests on one plant.
- *Compare the early answer with past events:* that comparison was never tested on 2 minutes of data.

**Limits:** the test had one sample a second and a mark at the true start or 60 seconds after it. A channel that sends a sample every 5 minutes cannot show anything in 2. A team gets one more message per marked time.

---

## DEC-047: A team can set how long a channel may keep the same value

**Date:** 2026-12-23
**Status:** Accepted (merged, PR #89)

**Decision:** `channels.unchanged` in the mapping file holds a time per channel, such as `{batt_temp: 2h}`. Live mode alerts once when the channel has sent the same value for longer
(`src/chronoscope/pilot/unchanged.py`). A gap longer than the limit starts the count again. `pilot rehearse` says how often each limit would have alerted on the team's own history, and names limits that
would have stayed quiet.

**Why:** the live alert cannot see a sensor that freezes inside its usual range. A rule that finds the limit by itself failed its test (EXP-043), so it is not offered. The same
experiment showed that how long is normal differs between channels, from minutes to months, and that one limit for all is useless. The team knows its sensors, as it does for `channels.limits`.

**Rejected:**
- *Ship the automatic rule because the labels were incomplete:* that was found after the test, and the plan said that a fail adds nothing.
- *One limit for every channel:* more than 600 incidents on ESA Mission 2, one of them right.
- *Count through gaps:* between two contacts nobody knows what the channel did.

**Limits:** the alert says that the value stands still, not why: equipment that is off, or a coarse sensor in a steady state, does the same. It is marked `UNVALIDATED ALERT` like the others.

---

## DEC-046: Order events of at most 2 hours by a finer score, and point to the first three channels

**Date:** 2026-12-22
**Status:** Accepted (merged, PR #87)

**Decision:** `pilot rank`, the report, alerts and `pilot blind` order the channels of an event of at most 2 hours by EXP-041's score: every sample
between the start and the end counts, and a channel ranks by the rarest of three sizes (its largest jump, its largest step outside its recent range, and how
far it moved). The text says "check these three first". Longer events and the fleet view keep the 5-minute method. The comparison with past
events ("Seen before?") keeps the 5-minute scores it was tested with; they stay in the evidence package as `score_5min`.

**Why:** three tests in a row had shown the 5-minute method to be weak on faults of minutes outside ESA's data (EXP-032, EXP-033, EXP-041). In EXP-042 the tampered
control loop was among the first three for 54 of 58 attacks, against 35 for the 5-minute method and 23 for a z-score. On ESA Mission 1 the finer score also puts an affected
channel first for all 46 anomalies of at most 2 hours, so nothing was seen to be lost there.

**Rejected:**
- *Use it for every length:* not tested on long events, where the 5-minute method did well.
- *Say "start with the first channel":* in EXP-041 the first one was right for only 30 of 50.
- *Show both orders:* two lists leave the choice to the reader, who has less to go on than the tests.

**Limits:** the passing test is on one plant, with staged attacks and the same plant as in practice. The check on spacecraft used data seen before. "Unusual" (a score of 3.29
or more) needs about 2,000 past stretches as long as the event, or a change larger than all before it: with a short history fewer channels get the mark.

---

## DEC-045: Let a team mark an unusual-change alert as harmless

**Date:** 2026-12-22
**Status:** Accepted (merged, PR #83)

**Decision:** an unusual-change alert can be marked harmless on the web page, with `POST /harmless` (full token) or with `pilot
harmless` (`src/chronoscope/pilot/harmless.py`). What the channel did during that alert then counts as normal for it. It can be
undone. Nothing is marked by itself.

**Why:** in EXP-037 every detector tried, the published one included, also alerted on healthy machines, and tuning did not help. Which
change matters is something the team knows. EXP-038: false alarms 20 to 8 of 50, failures found 23 to 14 of 45.

**Rejected:**
- *Silence the channel:* it would hide every later fault in it, at any level.
- *Learn harmless levels without asking:* the rule would then also learn slow failures as normal.
- *Mark alerts about the operator's own limits:* the limits are the team's rule, and are changed in the mapping file.

**Limits:** a real fault that reaches a marked level stays quiet. The page and the quick start say so. The mark is per channel: it does
not check whether the other channels look the same as last time.

---

## DEC-044: Reports show similar past events with the team's own cause and fix

**Date:** 2026-12-22
**Status:** Accepted (merged, PR #81)

**Decision:** `known_events` in the mapping file may carry `name`, `cause` and `fix`. Every report has a "Seen before?" part
(`src/chronoscope/pilot/seen.py`): up to three close matches among the past events, with those notes, or a line that
nothing similar is on the list. The wording is "something to check", never "the cause" (DEC-024).

**Why:** after "which channels", a team asks why it happened and what was done last time. ChronoScope cannot work out a root
cause, but the team's own notes hold it for problems that come back. EXP-036 tested this on ESA's cause classes and
passed: close matches had the same main cause 95% and 87% of the time.

**How it works:** the ranking scores the past events in the same pass, with the same normal behaviour as reference, so a report
takes little longer. Without a command log a second version, tested next to the first, is used.

**Limits:** it only knows what is on the list; it is weak on causes seen once or twice; tested on two ESA missions with
numeric channels only. Status channels count too, with their score capped, because a state never seen before would
otherwise outweigh everything else; that part is untested.

---

## DEC-043: Replace the optional live alert with the "beyond everything seen before" rule

**Date:** 2026-12-22
**Status:** Accepted (merged, PR #79)

**Decision:** `channels.unusual: true` now runs EXP-034's rule (`src/chronoscope/spacecraft/range_alert.py`) instead of
EXP-032's. For channels without limits it also takes the place of the past-range check. Still off by default, and its lines
stay marked `UNVALIDATED ALERT`.

**Why:** EXP-034 fixed this in advance. On three new sets the new rule beat the old one clearly (mean F0.5 0.36 vs 0.07) with
no false incident, against 4. It did not pass against a tuned threshold, because it misses faults that stay inside the
usual range. The past-range check would add single-sample glitches that the new rule is made to ignore.

**How it works live:** each channel's state is kept in the store and goes on from round to round, so the past is not read
again. Samples stored while no watch ran are caught up without alerts. An incident is told once. Late samples are left to
the past-range check. Checked on two days of EXP-034 data in hourly rounds: the same incidents as in the experiment.

**Limits:** needs 1,000 past samples; counters that always rise must be excluded; a fault in the past that is not in
`known_events` counts as normal.

---

## DEC-042: Let a team score the ranking on its own past anomalies

**Date:** 2026-12-21
**Status:** Accepted; on main since 2026-12-22 (PR #78)

**Decision:** two commands (`src/chronoscope/pilot/blind.py`). `pilot blind` ranks a list of past anomalies once, with
the default settings, and seals the answers with a SHA-256 before anyone names the affected channels. `pilot score`
compares them with the filled form, next to chance and a plain z-score with the same past and channels.

**Why:** the labelled spacecraft datasets tried so far are used up, so the next proof has to come from an operator's
archive, and many operators cannot send theirs. The runbook had this as hand work; as commands it is the same every
time, and a team can run it alone.

**Rules built in:** no settings to try; earlier answers are never replaced; anomalies that cannot be ranked are misses;
unknown ones are left out and counted; a wrong channel name stops the scoring; under 10 anomalies the result says it
proves nothing; when the z-score is better the result says so (EXP-032 and EXP-033 found that it can be on short faults).

**Checked** on every fourth CATS fault (50, already development data): 40 hits against 46 for the z-score and 15 by luck.
The difference was not clear at this size, in line with EXP-032.

**Limit:** the seal shows that the answers did not change, not that nobody looked at the channels first.

---

## DEC-041: Offer the CATS-tested change rule as optional live alerts

**Date:** 2026-12-20
**Status:** Accepted; on main since 2026-12-21 (PR #76). Its rule is superseded by DEC-043

**Decision:** live mode gets a second, optional kind of alert (`channels.unusual: true`, off by default): EXP-032's
jump + envelope rule at rarity 6, per numeric channel, on every sample a round stores (`src/chronoscope/pilot/unusual.py`).
Lines keep the `UNVALIDATED ALERT` prefix, so the page and logs show them with the range checks.

**Why:** it is the only automatic detection rule that has passed a fixed-plan test (EXP-032, frozen on SMAP and MSL,
run once on CATS: F0.5 0.73 against 0.39 for a threshold). The range checks stay, since operators know them.

**How it differs from the test:** the test's past was each channel's first million rows, all nominal. Live mode has no
labels, so the past is the channel's last million samples within the baseline, before the new samples. Left out of it:
known events, and 1,000 samples either side of the rule's own earlier alerts, unless that would drop over a quarter of
the past (then the channel has changed for good). Only the 10,000 largest past errors and their count are kept (enough
for rarity 6), rebuilt once a day of data time.

**Checked on CATS, now development data:** with nothing left out, faults became normal and the rule found only 51 of
200 (12 false alerts). As shipped it finds 153 with 70 false alerts (F0.5 0.70), against 153 and 58 (0.73) in EXP-032.
Of the margins tried (250, 1,000 and 3,600 samples), 1,000 was taken as four times the envelope's length, not as the
best score (3,600 gave fewer false alerts).

**Limit:** rarity 6 needs a long past. With 10,000 past samples a change must be about a hundred times the largest one
before, so slowly sampled channels will seldom alert.

**Alternatives considered:** on by default (rejected: one simulated system is not enough, and the rule failed in
other forms on ESA and NASA data); the shape score as well (rejected: its fitted tail caused EXP-031's false alerts).

**Open question:** whether it should become the default once a team's own labelled archive has been scored with it.

---

## DEC-040: Read InfluxDB 3 through the version 1 query API; narrow windows a server refuses; name what to fix

**Date:** 2026-12-20

**Status:** Accepted; on main since 2026-12-20 (PR #63)

**Context:**
- InfluxDB 3 (Core and Enterprise; 3.12 in December 2026) is what new installations get, and InfluxDB 1 and 2 are
  still common. InfluxDB 3 has no Flux, so a mapping file written for InfluxDB 2 got only "404: Not found" from it.
- InfluxDB 3 Core reads at most 432 files in one query by default (about 3 days of its 10-minute files) and refuses
  a query that would read more. With shorter files (`--gen1-duration 1m`), one day is already too many.
- Wrong names did not say so. A misspelt measurement looked like a quiet period ("no samples"); on InfluxDB 1 with
  logins, a database the login may not read, and Flux turned off on InfluxDB 1.8, were both reported as a refused
  login ("check the token or password").

**Decision:**
- `version: 3` reads InfluxQL through the version 1 query API (`/query`), as `version: 1` does, and needs
  `database`. On InfluxDB 3 Core 3.12.4 the same query and answer work as on InfluxDB 1 (`SELECT * ... GROUP BY *`,
  `epoch=ms`), with a token or a password. InfluxDB 2 answers the same API with a bucket's name as the database.
- A request the server refuses as too big (InfluxDB 3 Core's file limit, InfluxDB 1's `max-row-limit` or
  `max-select-point`, HTTP 429 when a query runs out of memory) is repeated with half the window, down to 10
  minutes. Later windows, and later rounds of `pilot watch`, start at the length the server took. Once per run the
  log names the refusal and the `chunk_days` that avoids it; at 10 minutes the reader stops and names the server
  setting to raise.
- Failures name the fix: the server's version (from `/ping`) and the `version` to set when Flux is missing or
  turned off; the databases, buckets or measurements that are there, with the closest name, when one is not; an
  InfluxDB 1 database the login may not read as such. `pilot try` names the server's version and checks every name
  in `measurements`.
- The live CI job runs InfluxDB 3 Core 3.12.4 over HTTPS with a query file limit of 50, so that one day of its
  20-day history is refused and the reader has to narrow. The InfluxDB 1.8 and 2.7 jobs check the new messages.

**Alternatives considered:**
- *InfluxDB 3's own SQL API (`/api/v3/query_sql`):* native, with nanosecond times and streamed answers, but tags
  and fields would have to be told apart by column type, and only Core and Enterprise serve it. The version 1 API
  is served by InfluxDB 1, 2 and 3 (and documented for InfluxData's cloud services, which are not tested).
- *Take the version from the server and ignore the setting:* one setting fewer, but the other settings (database,
  or org and bucket) depend on the version anyway, and a mapping file whose meaning changes when the server is
  upgraded is harder to trust. The server's version is reported instead.
- *Stop with a message when a window is refused:* simpler, but `pilot watch` would stand still until someone
  changed `chunk_days`. The narrowing is reported, so the setting can still be changed.
- *Ask teams to raise the file limit:* the server's own documentation warns of slow queries and memory trouble;
  that server is the team's to tune, not ChronoScope's.

**Consequences:**
- A team on InfluxDB 3 connects with `version: 3` and `database`. A team on InfluxDB 2 may use version 2 (Flux)
  or 1 (InfluxQL).
- InfluxDB 3 Core has only admin tokens, which can also write and delete, so ChronoScope's token cannot be limited
  there; Enterprise has database read tokens.
- History from InfluxDB 3 Core takes more requests than from InfluxDB 2 (6-hour windows in the CI test).
- Through the version 1 API, times arrive in milliseconds, as for InfluxDB 1.

---

## DEC-039: Encrypted connections: trust the authority the mapping file names, always check the server

**Date:** 2026-12-19

**Status:** Accepted; on main since 2026-12-20.

**Context:**
- Ground systems usually run on internal networks. Their servers' certificates often come from the organisation's
  own certificate authority, and some Kafka and MQTT brokers (and PostgreSQL servers) log clients in with a client
  certificate instead of a password.
- The InfluxDB and Yamcs readers and the webhook, Grafana, Yamcs and e-mail notify targets could only trust the
  public authorities, so a server with an in-house certificate could not be used at all. PostgreSQL, Kafka and MQTT
  had `ca_file` but no client certificates, and a relative `ca_file` was read from wherever the command ran.
- A refused certificate showed as `cannot reach host: SSLError`, or for Kafka as a timeout, which says nothing
  about what to change.
- None of the TLS or login paths had run against a real server: InfluxDB 1 and Yamcs logins were tested with
  made-up answers only, PostgreSQL, Kafka and MQTT only without TLS or passwords.

**Decision:**
- `ca_file` on every source that reaches a server and on the webhook, grafana, yamcs and email notify targets:
  the certificate (PEM) of the authority that signed the server's certificate. It replaces the computer's list of
  trusted authorities for that connection.
- `cert_file`, `key_file` and `key_password_env` on PostgreSQL, Kafka and MQTT. A key with a passphrase and no
  `key_password_env` is refused with a message (OpenSSL would otherwise wait for someone to type it).
- Paths are relative to the mapping file. Certificate files on a connection that is not encrypted are refused as a
  mistake.
- The server's certificate and name are always checked. There is no setting to turn that off.
- Failures name what to change: an authority ChronoScope was not told to trust (set `ca_file`), a certificate for
  another name, a server that wants (or refuses) a client certificate, a port that does not speak TLS. The Kafka
  library only logs these, so ChronoScope opens a TLS connection itself to find out.
- The live CI job runs every reader against real servers with TLS and logins, with certificates from a throwaway
  test authority (`tests/certs.py`), and checks the refusals (no `ca_file`, another authority, another name, no
  client certificate, a wrong password).

**Alternatives considered:**
- *A setting that skips the certificate check:* the usual fix for self-signed certificates, and the usual way
  passwords end up sent to whoever answers. A self-signed certificate can be given as `ca_file` instead.
- *The operating system's own list of authorities for HTTPS (the `truststore` package):* would pick up authorities
  that IT installs on Windows and macOS without any setting, but adds a dependency and behaves differently on every
  computer; `ca_file` is explicit and the same everywhere. Can be added later if teams ask.
- *The `REQUESTS_CA_BUNDLE` environment variable:* already works for HTTPS, but applies to every connection of the
  process and is invisible in the mapping file.
- *Client certificates for InfluxDB and Yamcs:* neither server checks client certificates itself (that is done by a
  proxy in front of them); not added until a team needs it.

**Consequences:**
- A team with its own authority connects every reader and notify target with one setting, and a failure says what
  to change.
- Without `ca_file`, HTTPS connections trust the public authorities bundled with `requests` (certifi), while
  PostgreSQL, Kafka and MQTT trust the computer's own list; an authority installed on the computer is used by the
  second group only.
- Without `tls: true`, pg8000 still encrypts a PostgreSQL connection when the server offers it, but checks nothing;
  passwords therefore still need `tls: true` (except to this computer).
- While testing MQTT: with `per_listener_settings true`, Mosquitto 2.0.20 kept none of the messages that arrived for
  a client that was away; its 2.0.23 release notes list a fix (PILOT_QUICKSTART.md).
- The live job has two more servers (InfluxDB 1.8, Yamcs with logins) and longer PostgreSQL, Kafka and MQTT checks.

---

## DEC-038: Keep each channel of a pilot store in time-ordered chunks

**Date:** 2026-12-19

**Status:** Accepted; on main since 2026-12-19. Stores written before it are read as they are and upgraded when next written.

**Context:**
- A pilot store kept one Parquet file per channel. Adding samples rewrote the whole file, and every live round also
  read every channel's whole history (alerts, the latest time, late-data checks). On a year of 10-second
  telemetry a round took 40 s for 20 channels and grew with every day of history (EXP-029), so `pilot watch`
  could not keep up for long with a team's housekeeping at its default 60 s interval.
- Importing from a server stores every 200,000 samples, so a long import rewrote the growing files again and
  again (from the code; not measured).

**Decision:**
- Each channel's samples are kept in files of at most 100,000 rows (`c00001/000001.parquet`, ...) whose time spans
  do not overlap. meta.json (store format 2) lists them in order with their first and last time and a few figures:
  rows, how many are numbers, smallest and largest number, and the distinct words if there are 50 or fewer.
- New samples are merged only into the chunks whose span they touch, or into a neighbour with room; newer samples
  still replace older ones with the same time. A live round rewrites one small file per channel.
- Live mode answers from the figures where it can: the alert ranges and known states over the last year, the
  latest time, and the sample counts of a reported window; it re-checks a reported window only when something read
  in that round is not later than the window. Numeric channels are read without their (empty) word column, and
  files are read side by side.
- A write gives new chunks new names, replaces meta.json in one step and deletes the files it replaced only at the
  next write, so a reader that loaded meta.json just before still finds them; a reader that does not, reloads
  meta.json and reads again. One process writes a store at a time (an operating-system lock, `Store.writer`).
- Stores in the old format are read as they are, each file being its channel's first chunk; meta.json is upgraded
  the next time the store is written. A store written by a newer format is refused with a message.
- Incident packages list every chunk file of a channel with its SHA-256 in `inputs.json`, plus one digest for the
  channel.

**Alternatives considered:**
- *One file per month or per day:* simple, but a month of 1 Hz data is as slow to rewrite as a year of 10 s data,
  and a day per file leaves sparse beacon channels with hundreds of tiny files.
- *DuckDB or another database file:* only one process may open it for writing while others read, and the pilot's
  readers (report, fleet view, listener) run beside the writer.
- *Small files for each round, merged later:* fewer bytes written per round, but more files and a merge step to
  get right; not needed at the measured cost.

**Consequences:**
- A round on a year of 10 s data for 20 channels: 1.0 s instead of 39.8 s; the first report 7 s instead of 48 s
  (EXP-029). Rankings, reports and scores are unchanged: the tests compare the new reads and alerts with the old
  ones on random data.
- A store holds more files (about 30 per channel for a year of 10 s data). An older ChronoScope cannot read a store
  once a newer one has written it.
- A CSV file that a logger keeps appending to is read from where the last round stopped, after a SHA-256 check
  that the part read before is unchanged (EXP-029 addendum). Any other change to a file, and any change to a
  Parquet or packet file, means reading that file whole again; a file per pass or per day suits those better.

**Amendment (2026-12-19, many channels):**
- With 1,000 channels a round still took 28 s (EXP-029, second addendum): new samples joined the newest chunk while
  it had room, so a round rewrote and read back up to 100,000 rows per channel.
- New samples now join a neighbouring chunk only while it holds fewer than 5,000 rows; after a bigger one they start
  a new, small chunk, which the next rounds rewrite. Neighbouring chunks under 50,000 rows are merged once they hold
  100,000 rows together, or once there are more than 40 of them, so a channel keeps few files.
- The alert check answers from the figures the chunks had before the round wherever nothing in its range changed,
  instead of reading back the chunk the round just wrote; samples are split into numbers and words in NumPy.
- A round with a new minute: 1,000 channels about 7 s instead of 27.8 s; 300 channels 2.0 s instead of 7.8 s.
  A report may read up to about 20 small files per channel at the end of a store (ranking a window in 5 days of
  1 Hz data for 40 channels: 2.7 s instead of 2.4 s).

---

## DEC-037: Record NASA's public ISS Live feed in GitHub Actions, into one release per month

**Date:** 2026-12-19

**Status:** Accepted; on main since 2026-12-19. Changed twice that day (the month being recorded is a draft
release, published when the month ends; hourly triggers) and on 2026-12-20 (a recording run starts the next one
itself), all below. The feed sent nothing during every run so far (EXP-028).

**Context:**
- Every real-data result so far comes from archived datasets (ESA-AD, OPSSAT-AD). None shows ChronoScope on a
  spacecraft's telemetry as it arrives, over weeks, with a live feed's gaps and oddities, and no team's data is
  available yet.
- NASA's ISS Live streams about 300 public channels of the International Space Station's telemetry through
  Lightstreamer's public server (`push.lightstreamer.com`, adapter set `ISSLIVE`). It keeps nothing: a history
  exists only if someone records it.
- The machine where the code is written cannot reach the feed; GitHub's runners can.

**Decision:**
- `scripts/iss_feed.py record` subscribes to every channel in the feed's channel list (the ISS Live demo's
  `PUIList.xml`, or the saved copy `iss_live_channels.csv` if that cannot be fetched) in MERGE mode with a snapshot,
  and asks for unfiltered dispatching so that no update is merged away (if the server refuses, it records with a
  queue and its summary says so). It writes one row per update: feed time, channel, value and status as sent, the
  raw TimeStamp, the time received, and whether the row came in the snapshot. Nothing is converted.
- `.github/workflows/iss-live.yml` runs it in three-hour slots (00:41, 03:41, ... UTC), each run to the end of its
  slot plus 30 minutes, and adds a gzipped CSV, a summary JSON and the channel list to that month's release,
  `iss-live-recordings-YYYY-MM`. The repository has immutable releases turned on, so a published release takes no
  more files: the month being recorded stays a draft, and the first run to finish in a new month publishes the
  months before it as prereleases (never marked latest), fixed from then on.
- *Changed after the first run on main:* the first version added files to a published prerelease. That run created
  `iss-live-2026-12`, empty, and could not add its files (HTTP 422: "Cannot upload assets to an immutable
  release"). A deleted immutable release's tag name cannot be used again, hence the new name.
- *Changed again the same day:* GitHub started only two of the first six three-hourly scheduled runs (EXP-028), so
  the workflow is triggered every hour. `iss_feed.py busy` makes a run exit at once when an earlier run will still
  be recording 45 minutes later, so one recorder runs at a time apart from the 30-minute handovers; if GitHub cannot
  be asked, the run records anyway.
- *Changed on 2026-12-20:* after that change GitHub started none of the hourly runs for five hours (EXP-028), and
  other users report scheduled runs hours late or missing since August 2026. So a run on main that has had a live
  update in the last hour starts the next run itself at the end of its slot (`record --hand-over`: a
  workflow_dispatch event, which GitHub turns into a run even when the workflow's own token sends it, unlike most
  events). The next run records the slot after, and the two overlap by about 30 minutes; `busy` still stops any
  extra run. A silent run does not hand over, so a silent feed costs only the hourly triggers that GitHub does
  start, and they restart recording when the feed comes back. If a hand-over fails, the run says so in a warning
  and its summary (`"hand_over"`).
- A scheduled run that connects but gets nothing at all for 10 minutes stops and leaves only its summary
  (`"feed_silent": true`), and the next hourly trigger tries again; a run that cannot connect within 5 minutes
  fails, so it shows on the Actions tab.
- `iss_feed.py get --start --end` downloads the files that overlap a span and merges them (one row per channel, time
  and value; the first one received is kept). `examples/pilot/iss_live.yaml` reads the result with the pilot kit.
- Pull requests that change the recorder record for 10 minutes into a draft release, `iss-live-test`.

**Alternatives considered:**
- *Commit the recordings to a data branch:* every clone of the repository would carry them, more each month.
- *Workflow artifacts:* deleted after 90 days at most.
- *Turn immutable releases off:* would let runs add to a published month, but gives up the guarantee that a
  month's recordings never change after the fact, and the setting protects the project's other releases.
- *One published release per run:* about 2,900 releases and locked tags a year.
- *An always-on machine (a paid host or a home PC):* steadier, but it costs money or depends on one machine staying
  on. The same script runs there unchanged if the recorder has to move.
- *Record one hour in every three:* lighter, but leaves two thirds of each day empty.
- *An outside scheduler (a cron service calling GitHub's API on time):* steadier starts, but it needs a token that
  can start workflows, kept outside GitHub.
- *py-iss-telemetry:* speaks an old version of Lightstreamer's protocol and was last released in 2020;
  Lightstreamer's own Python client (`lightstreamer-client-lib` 2.2.3, Apache-2.0) is maintained.

**Consequences:**
- A growing, public history of real spacecraft telemetry without anomaly labels: it can show that the pipeline runs
  on a real spacecraft's channels and how often its answers are noise, not how accurate they are.
- About 27 runner-hours a day while the feed is on, and at most about 4 while it is silent (hourly runs of about
  11 minutes, when GitHub starts them), free for a public repository. GitHub's terms allow Actions for
  building and testing the project and ask that a workflow not load GitHub out of proportion to its use; a
  continuous recorder is close to that line. If it has to move, the script moves as it is.
- GitHub turns off scheduled workflows after 60 days without activity in the repository; the workflow then has to
  be enabled again.
- The feed's own outages become gaps in the history (EXP-028, [ISS_LIVE_DATA.md](ISS_LIVE_DATA.md)).
- The month being recorded is visible only to the repository's collaborators (and to `iss_feed.py get` with a
  token that has push access) until it ends; a published month cannot be corrected, only described.

---

## DEC-036: A sealed incident package per anomaly, and a one-file checker anyone can run

**Date:** 2026-12-18

**Status:** Accepted (board task p09, "sealed incident export plus a free tool to verify it"). The checker's licence is
an open question (below).

**Context:**
- A team that shows ChronoScope's answer to someone outside (a customer, an insurer, an investigation board) has to
  show it was not edited afterwards, and the reader may not have ChronoScope or want to install it.
- The audit log (DEC-018) proves the team's own history to the team; it is not something to send out.

**Decision:**
- `pilot package --store S --time T [--key K]` writes `incident_<start>.zip`: the report (HTML and Markdown), the
  ranking as JSON, `inputs.json` (fingerprints of the store's data), evidence CSVs (the top 10 channels from 3 days
  before to 1 day after, at most 200,000 rows), `manifest.json` (format `chronoscope-incident/1`, SHA-256 and size of
  every file, the signer's public key) and `manifest.sig` (Ed25519 over manifest.json). With `--audit-log` the export
  is also written to the audit log.
- `pilot key --out FILE` makes a signing key (file readable by its owner only, never overwritten); `--key` or
  `CHRONOSCOPE_PACKAGE_KEY` names it. Without a key the package is unsigned and every message says so.
- The checker, `pilot/incident_verify.py`, is one file with only the Python standard library (Ed25519 after RFC 8032's
  reference code, checked against the RFC's test vectors and the `cryptography` library). `python incident_verify.py
  PACKAGE --expect-key HEX` passes only if every file matches, nothing was added or removed, no path leaves the folder,
  and the signature is by that key. Exit 0 = passes, 1 = fails, 2 = unreadable. `pilot verify` runs the same code.
  The writer signs with `cryptography` when installed, else with the same pure-Python code.

**Alternatives considered:**
- *GPG, minisign or Sigstore:* the reader needs another tool, and Sigstore needs an online identity; an offline,
  one-file check suits air-gapped teams (DEC-028).
- *Hashes only:* catch accidents, but anyone can recompute them after an edit.
- *A signed PDF:* heavy tooling, and the evidence data would not be machine-checkable.
- *A trusted timestamp (RFC 3161):* would prove when, but needs an online timestamp service. Left for later.

**Consequences:**
- A valid package shows who sealed it and that nothing changed since. It does not show when it was made, or that the
  data in the store was right. The reader must get the public key by another channel, or a re-sealed package
  passes; the checker says this whenever `--expect-key` is not given.
- **Open question:** the checker carries the repository's PolyForm Noncommercial licence like everything else, so
  a company receiving a package may need a licence just to check it. Releasing `incident_verify.py` alone under a
  permissive licence (MIT or Apache-2.0) would make "free tool" literally true. Not changed here.

---

## DEC-035: Join Kp only after its 3-hour interval ends; record cause-engine runs in the audit chain; serve them over REST

**Date:** 2026-12-18

**Status:** Accepted (board tasks t12, t08, t09). Matrices built before this are start-stamped until rebuilt.

**Context:**
- EXP-006 found weak reverse edges (kp -> bz_min, kp -> bt_max) and put them down to autocorrelation at large N and
  solar-cycle common mode; the 0.1 effect floor (DEC-010) hid them. t12 asked to remove them at the source.
- GFZ stamps each Kp at the start of its 3-hour interval. `build_hourly_features` joined Kp from that stamp, so the
  hours inside an interval saw a value that also summarises their own future (up to 2 hours ahead at hourly
  cadence, 2 h 59 min at minute cadence). A look-ahead like this also leaks into anything trained on the matrix.
- t08: the signed audit log (DEC-018) recorded reports, not cause-engine runs, so a causal answer could not be traced
  back to the data and settings behind it. t09: no API for causal questions.

**Decision:**
- `build_hourly_features(..., kp_stamp="end")` is the default: a Kp value is joined from the bin that ends when its
  interval ends (usable from start + 3 h - bin width), never earlier. `kp_stamp="start"` rebuilds old matrices exactly.
  The matrix stores its stamping in Parquet metadata (`chronoscope_kp_stamp`) and discovery reports it ("unknown"
  for older matrices).
- `discovery --detrend-days N` removes a trailing N-day mean before PCMCI. Off by default: EXP-027 found it changes
  nothing here.
- Discovery and explanation runs can be written to the signed audit log (`--audit-log PATH`; event types
  `causal_discovery_run`, `causal_explanation_issued`): matrix SHA-256, rows, time span, Kp stamping, settings, a
  SHA-256 of the graph, its edges, the known-physics scorecard, the primary cause per event, software versions.
- REST under `/api/v1/causal` with the usual API key: `GET /graph`, `POST /discover`, `GET /drivers`, `GET /explain`,
  `GET /explain/at`. The corpus comes from `CHRONOSCOPE_CORPUS_ROOT` (503 when unset). Discovery needs Tigramite (the
  GPL "causal" extra, DEC-023); without it `POST /discover` answers 501 and the rest still work. Every discovery and
  explanation served is written to the controller's audit log.

**Alternatives considered:**
- *Keep start-stamping and rely on the effect floor (EXP-006):* hides the artifact instead of removing it, and leaves
  the look-ahead in the matrix.
- *PCMCI+ or a solar-cycle conditioning variable (EXP-006's next step):* EXP-027 shows timing, not common mode, made
  the edges, so neither is needed for this.
- *Interpolate Kp to hours:* invents values for a 3-hour index.
- *A separate provenance store for causal runs:* the audit log already chains and signs entries; one log is easier to
  check.

**Consequences:**
- On 9.5 years of field data (EXP-027): no reverse edges and the raw scorecard passes. The bz_min -> kp edge moves from
  lag 1 (-0.195) to lag 3 (-0.111) because Kp is now seen only after its interval ends; EXP-006's lag-1 reading and
  its strength partly came from the look-ahead. Same-hour correlation of bz_min and Kp: -0.50 before, -0.38 now.
- Saved graphs and matrices from before are start-stamped; rebuild before comparing.
- The audit entries prove which data and settings produced an answer, not that the answer is right.

---

## DEC-034: Space-weather data after DSCOVR: NOAA's daily files from NASA's mirrors, SWPC's new real-time files

**Date:** 2026-12-18

**Status:** Accepted (board tasks t10, t11, t13; the live feed fix was found while doing them)

**Context:**
- DEC-006 deferred plasma after 2019-06-27 (where CDAWeb's DSCOVR_H1_FC stops) to NOAA NCEI. NCEI's old folder
  listing (ngdc.noaa.gov/dscovr/data/) now redirects to NOAA's new cloud archive, a browser app with no plain listing.
  NASA's Solar Data Base mirrors the same NOAA Level 2 files (f1m plasma, m1m field, one netCDF3 file a day) on four
  hosts, July 2016 to January 2026 (EXP-026).
- NOAA's space weather centre (SWPC) stopped processing DSCOVR on 2026-06-30. Its old products/solar-wind/*.json files
  (plasma-7-day, mag-7-day, plasma-2-hour) answer 404, so ChronoScope's live readers (the controller's default, the
  dashboard, the demos) fetched nothing. Real-time solar wind is now in json/rtsw/: one row per minute per spacecraft,
  SOLAR1 marked active, ACE and IMAP as backups, about the last 24 hours.
- CDAWeb's HAPI answers status 1201 ("no data for the time range") for recent days; the reader warned on its header
  lines as if they were broken rows (t11).
- t13 asked for CelesTrak orbits joined to the storm corpus.

**Decision:**
- `NCEIDscovrIngester` reads NOAA's f1m/m1m files from the SDB mirrors (newest file per day), keeps minutes with
  overall_quality 0 only, masks fill and out-of-range values, and writes the same keys as the CDAWeb packets (thermal
  speed derived as sqrt(2kT/m_p), CDAWeb's convention). NOAA's files up to mid-2019 give the velocity components the
  bulk speed's positive range (189 to 1111 km/s), which blanked every negative vx and so all 2016-2019 plasma
  (EXP-026); a vector component is therefore checked by size when its published range sits above zero. A download
  that fails on one mirror is tried on the others. The backfill gets `--post-2019-plasma ncei` (CDAWeb as before,
  NOAA plasma after the H1_FC end) and `--source ncei` (both instruments from NOAA's 1-minute files). The default stays
  CDAWeb, so existing corpora rebuild the same way.
- The live "dscovr" feed reads SWPC's json/rtsw files and keeps the spacecraft SWPC marks active, naming it in each
  packet's `source_spacecraft` (SOLAR1 today). Its class name and DSCOVR spacecraft id stay, so stored sessions and
  dashboards keep working; the dashboard calls it "L1 monitor". The ACE reader keeps ACE's own rows (before, it read
  the blended feed, whatever spacecraft SWPC used). Rows with a missing value or a bad quality flag are left out
  instead of becoming zeros.
- HAPI status 1201 is skipped quietly; unreadable rows give one warning per request.
- `corpus/orbits.py` joins CelesTrak element sets to the Kp already known at each epoch (no look-ahead) and consecutive
  epochs to decay and storm share. A research tool: one snapshot gives no decay, so no claim rests on it yet.

**Alternatives considered:**
- *NOAA's new archive directly:* its address of record, but the bucket behind the browser app was not found; the SDB
  mirrors serve the same files with a plain listing. Another base can be added when NOAA documents one.
- *OMNI (merged, propagated to Earth):* a different product (time-shifted, several spacecraft), and SPDF, like CDAWeb,
  is unreachable from both the sandbox and GitHub's runners.
- *Rename the live feed's spacecraft id to SOLAR1 or "L1":* more exact, but it breaks stored sessions, the corpus
  partitions and dashboards. Left open; `source_spacecraft` already says which instrument measured a value.
- *Make NOAA's files the default for MAG too:* they are 1-minute averages, not CDAWeb's 1-second samples, so an hourly
  minimum of Bz is less extreme; changing the default would change every derived matrix.

**Consequences:**
- A corpus can now have plasma from 2019-06-27 to 2026-01-31 (and, with `--source ncei`, from 2016-07-26). On EXP-026's
  sample days 91 to 98% of plasma minutes are kept in normal years; 2019-2020 (DSCOVR's safe hold) and 2025 are thin.
  Nothing definitive after January 2026 is on the mirrors, and DSCOVR's own data ends with SWPC's processing in
  mid-2026; where SOLAR-1's archive will be is open.
- Live data from July 2026 on is SOLAR-1's, not DSCOVR's: anything that compares live values with the DSCOVR-era corpus
  compares two instruments.
- The sandbox cannot reach the SDB mirrors or GFZ; checks on real files run in GitHub Actions (space-weather.yml).

---

## DEC-033: Call the data ESA-AD and OPSSAT-AD, and cite the dataset papers

**Date:** 2026-12-14

**Status:** Accepted

**Context:** Researcher feedback (2026-12-14) pointed out that the data collection is named ESA-AD. The DMLR paper names
the data "ESA Anomalies Dataset (ESA-AD)" and the benchmark built on it "ESA Anomaly Detection Benchmark (ESA-ADB)":
its split, metrics and baselines. Two docstrings here called the data ESA-ADB. The OPS-SAT paper and its Zenodo record
name that dataset OPSSAT-AD; we wrote OPS-SAT-AD. The README cited neither paper, although both datasets' licences
(CC BY 3.0 IGO and CC BY 4.0) ask for attribution.

**Decision:**
- Say ESA-AD for the data (missions, channels, labels) and ESA-ADB only for the benchmark's parts (its split, its
  corrected event-wise F0.5, its channel rule, GlobalSTD and the other baselines). Say OPSSAT-AD for the OPS-SAT data.
- Cite both papers and both data DOIs in the README (Data Sources).
- Keep the file name `esa_adb.py`: imports and tests use it, and the name changes no result.
- Older EXPERIMENTS.md entries stay as written. Most of their ESA-ADB mentions name the benchmark's split or metrics,
  which is correct.

**Alternatives considered:**
- *Rename the module to `esa_ad.py`:* more exact, but it breaks imports for anyone who uses it, for a file name only.
- *Rewrite older entries:* it would change the record after the fact; the README and new text carry the right names.

**Consequences:** README "Data Sources" lists both datasets with their papers and DOIs. EXP-018's comparison with the
published methods gets a dated clarification in the same change.

---

## DEC-032: Live detection as a "heads-up feed" on top of the operator's limit alarm; still research

**Date:** 2026-12-12

**Status:** Accepted

**Context:** EXP-015 tied a tuned threshold on F0.5. Utsav chose to try a heads-up feed with a rolling reference and a
shape score (EXP-025). On development data the feed found 35 of 53 Mission1 anomalies against 17 for the same limit
alarm alone, at 1.3 extra false alerts a month (tuned, optimistic). On fresh Mission3 both found all 32 events: a tie.

**Decision:**
- Frame live detection as **the operator's own limit alarm plus ChronoScope's agreement alerts** (3 channels rare at
  the same time), judged by events found within an alert budget (false alerts and alert time), with the channel to
  look at attached to each alert. `src/chronoscope/spacecraft/headsup.py` keeps the frozen settings.
- DEC-020 still holds: detection is research, not a claim. We may say "frozen settings moved to a third spacecraft with
  0.09 false alerts a month"; we may NOT say "detects more than a threshold".
- Mission3 is now used up for detection, like the test halves of Missions 1 and 2.
- The next detection test is a pilot team's own labelled archive with numeric channels, planned before it is read.
- The shape score is kept but not trusted: it added 7 development anomalies and all of the development false alerts,
  and nothing on Mission3.

**Alternatives considered:**
- *ChronoScope's alerts alone, without the limit alarm:* rejected on development data; the limit alarm catches large
  excursions (141 of 150 Mission2 rare events) that a rarity rule cannot reach within budget.
- *Retune on Mission3 and claim the development gain:* rejected, that is tuning on the test.

**Consequences:** no public claim changes. The pilot kit can offer the feed as an optional, clearly labelled
experiment once a team shares an archive.

---

## DEC-031: Grafana dashboard and Open MCT plugin read the listener; dashboards get a read-only token

**Date:** 2026-12-11

**Status:** Accepted

**Context:** Sixth and last item on the operator gap list. Operators watch Grafana or a mission control
display such as Open MCT; ChronoScope's answers and fleet view should sit there, not only in files, Slack or
annotations. Utsav agreed to build it with the fleet view (2026-12-11).

**Decision:**
- The listener gains `GET /answers?format=table`, `GET /fleet` and `GET /fleet?format=table` (flat rows; store
  folder paths are dropped), `--fleet FILE`, and `pilot fleet --every SECONDS` to keep the file fresh.
- **Grafana:** provisioning files and one dashboard (`integrations/grafana/`) using the Infinity data source
  (Grafana Labs, Apache-2.0), because Grafana has no built-in JSON-over-HTTP source. Token and address come
  from environment variables; no secret in the files.
- **Open MCT:** a plain-JavaScript plugin (`integrations/openmct/`) adding a ChronoScope folder with two table
  views, refreshed every 30 s; all values set as text, never HTML.
- **Read-only token** (`CHRONOSCOPE_READ_TOKEN`, optional): GET only. Dashboard tokens end up in browser pages
  and data-source settings, so they must not be able to mark alarms.
- **CORS** only for exact origins named with `--allow-origin` (no wildcard), so a browser console on another
  address can read; the token is still required.

**Alternatives considered:**
- *Write answers into the team's InfluxDB/TimescaleDB for Grafana to read:* no plugin, but ChronoScope would
  need write access to their database; the listener already exists and is token-protected.
- *A native Grafana panel plugin:* needs signing by Grafana Labs to load without changing settings; the
  Infinity source is already signed.
- *Open MCT telemetry provider (channel values over time):* Open MCT already shows a team's telemetry; what
  ChronoScope adds is the ranked list, so tables fit.

**Consequences:**
- Grafana needs a plugin (one zip; air-gapped sites unzip it by hand) and Grafana 11.6.11 or later.
- The Open MCT token is visible to anyone who can load that page; hence the read-only token and HTTPS advice
  (threat model row 13).
- Checked on real Grafana 12.3.0 and Open MCT 4.3.1 in CI (EXP-023), not in a team's own installation.

---

## DEC-030: Fleet view: rank each satellite against its own history, on one page

**Date:** 2026-12-11

**Status:** Accepted

**Context:** Fifth item on the operator gap list. Indian operators run constellations (Pixxel, Digantara,
Dhruva, GalaxEye), and an operator on shift wants one place that says which satellite needs a look, and
whether an event touched one satellite or several. Utsav agreed to build it (2026-12-11).

**Decision:**
- `chronoscope pilot fleet --stores ...` ranks every store with the unchanged per-satellite method, at a given
  time (`--time`) or over each satellite's latest hour (a health snapshot), and writes one self-contained page
  (`fleet.html`, no scripts) and `fleet.json`. One bad store is listed with its reason; the rest still run.
- A satellite **stands out** only when its number of unusual channels is unlikely by chance (binomial,
  P < 0.01 at a 2% per-channel rate) or its top score is 10 or more. Reason: on invented pure-noise
  telemetry, 46% of 31-channel satellites had at least one unusual channel in an hour (EXP-022), so "has an
  unusual channel" would light up half a healthy fleet.
- When two or more satellites stand out at once, the page says a shared factor (space weather, ground
  station or ground software, a fleet-wide command) is worth checking, and lists channels unusual on more than
  one. Worded as a hint, never as a cause (DEC-024).

**Alternatives considered:**
- *Pool all satellites into one ranking:* scores are relative to each satellite's own history; pooling would
  let a noisy satellite crowd out the others.
- *Calibrate "stands out" per satellite by ranking many past windows:* the right long-term answer, but about
  1 s per window per satellite; left until a team's real data shows the 2% rate is wrong for them.
- *Count any unusual channel:* rejected because of the 46% chance rate above.

**Consequences:**
- The 2% rate and the score-10 level come from invented data (the same 105 noise windows they are reported
  on, EXP-022). They are not validated on a real fleet; a team's channels may be more or less noisy.
- A small change in one channel among many can be in a satellite's top 3 without the satellite standing out
  (EXP-022: an 8-sigma shift scored about 7).
- `fleet.json` is the source for the dashboard panel (gap 6).

---

## DEC-029: Alarm-to-answer loop: send each report's answer to Slack, e-mail, webhooks, Grafana and Yamcs

**Date:** 2026-12-11

**Status:** Accepted

**Context:** Fourth item on the operator gap list. Alarms could already start a report (Grafana webhook, Yamcs
alarms), but the answer stayed in a file on the ChronoScope computer. An operator on shift looks at Slack,
e-mail, Grafana or the mission control system, not a folder. Utsav agreed to this as the next step (2026-12-11).

**Decision:**
- A `notify` list in the mapping file. When `pilot watch` writes or rewrites a report, it queues an "answer"
  (top channels, summary, caveat) for each target: Slack incoming webhook, e-mail (SMTP, report attached),
  generic JSON webhook (optional HMAC-SHA256 signature over timestamp and body), Grafana annotation, Yamcs event.
- Delivery is retried every round for a day from STORE/notify_queue.json; sending never stops the watching.
- The listener gains `POST /alarm` (any system can mark an anomaly) and `GET /answers` (a console can fetch the
  answers), both behind the existing bearer token.
- Every message carries "channels that behaved unusually, not the cause" (DEC-024).

**Alternatives considered:**
- *Microsoft Teams, PagerDuty, Opsgenie as separate types:* the generic webhook reaches them through their own
  incoming webhooks or a small adapter; add native types when a team asks.
- *Push from the listener instead of the watcher:* the watcher is the one that knows when a report is ready.
- *A full REST API with users and roles:* bigger than needed for a pilot; the token-protected endpoints cover
  "an alarm comes in, an answer goes out".

**Consequences:**
- Answer time is dominated by the watch interval (EXP-021: 8.5 s with 10 s rounds).
- Slack and e-mail are tested with stand-ins only, not real services; Grafana annotations and Yamcs events are
  tested against real servers in CI.
- Messages leave the ChronoScope computer for the first time, to targets the operator names. The threat model
  is updated: they carry channel names and summaries, not telemetry values beyond the short details.

---

## DEC-028: Air-gapped install bundle and a security pack built from it

**Date:** 2026-12-11

**Status:** Accepted

**Context:** Third item on the operator gap list. Defence and many satellite operations networks have no
internet, and evaluators ask what software they would be installing. Both also feed the iDEX application
(defence ideas 2 and 3 in /mnt/project-files/india/idex-open-challenge-application-2026-12.md). Utsav agreed to
this as the next step (2026-12-11).

**Decision:** `scripts/make_offline_bundle.py` builds a folder (and zip) with every wheel needed (binary wheels
only, so no compiler on the offline side), install scripts that never use the network (`pip --no-index`), the
pilot example and quick start, SHA256SUMS over every file, and a security pack made from a test install of that
very bundle: CycloneDX 1.6 SBOM, pip-audit report, licence report, and docs/security/THREAT_MODEL.md. GPL/AGPL
extras are refused. CI builds the Linux bundle on every change and installs and runs it in a container with
`--network none`; Windows and macOS bundles are built and installed with `--no-index`.

**Alternatives considered:**
- *Docker image only:* many operations computers do not run Docker; kept as `--docker`.
- *A self-contained executable (PyInstaller):* no Python needed on the target, but larger, harder to audit, and
  antivirus tools often flag such files. Possible later.
- *Sign the bundle (GPG, Sigstore):* wanted, but needs a key management plan; checksums only for now, stated.

**Consequences:**
- The bundle is about 150 MB and tied to one OS, processor and Python version.
- Not signed; the threat model says so.
- Checked on 2026-12-11: 34 packages, pip-audit found no known vulnerabilities; no GPL/AGPL licence.

---

## DEC-027: Read PostgreSQL/TimescaleDB, Kafka and MQTT, with pure-Python permissive clients as extras

**Date:** 2026-12-11

**Status:** Accepted

**Context:** Second item on the operator gap list (STATUS.md). Pixxel's public job post names InfluxDB/TimescaleDB
and event-driven systems; Dhruva's names PostgreSQL. Live telemetry in such teams moves over message buses
(Kafka, MQTT), not files. Utsav agreed to this as the next step (2026-12-11).

**Decision:**
- `postgres` source (TimescaleDB is PostgreSQL): wide or long tables, several name columns, equality filters,
  read in day-sized chunks like InfluxDB. The session is set read-only; names are checked against a strict
  pattern and quoted; values are always bound parameters.
- `kafka` and `mqtt` sources: messages are JSON (wide or long) or raw CCSDS packets decoded with the XTCE file
  (DEC-026). Kafka commits its offset only after the store is written (at-least-once; repeats are harmless
  because samples are keyed by time). MQTT: QoS 1, persistent session, and under `pilot watch` the client stays
  connected between rounds.
- Clients: pg8000 (BSD-3), kafka-python (Apache-2.0), paho-mqtt (EPL-2.0 or BSD-3). All pure Python, so an
  offline install needs no compiler or C library. Optional extras, so the default install does not grow.
- Passwords over an unencrypted link are refused except to this computer, as for InfluxDB and Yamcs.

**Alternatives considered:**
- *psycopg:* the common PostgreSQL driver, but LGPL and, for speed, a C library; pg8000 is enough at pilot scale.
- *confluent-kafka:* faster, but wraps librdkafka (a C library), harder to install offline on every platform.
- *Acknowledge MQTT messages only after storing:* brokers stop sending after ~20 unacknowledged messages, which
  would stall a live feed; the loss window is documented instead, and Kafka is recommended where it matters.

**Consequences:**
- MQTT can lose messages if ChronoScope is down longer than the broker's queue allows (Mosquitto: 1,000).
- pg8000 and kafka-python are slower than C clients; not measured at operator scale.
- Not used on a team's own server yet.

---

## DEC-026: Read raw CCSDS packets with the team's own XTCE file, in our own small decoder

**Date:** 2026-12-11

**Status:** Accepted

**Context:** Operators (Pixxel, Digantara, Dhruva, GalaxEye, defence users) hold their telemetry as raw CCSDS
space packets described by a packet database, often XTCE. ChronoScope could read CSV, Parquet, InfluxDB, Yamcs
and SatNOGS, but not the packets themselves, so a team without Yamcs had to convert first. Utsav chose this as
the first operator-integration gap to close (2026-12-11, out of: CCSDS/XTCE, TimescaleDB + Kafka/MQTT,
air-gapped bundle + security pack, alarm-to-answer loop).

**Decision:** a `ccsds` source type (`src/chronoscope/pilot/ccsds.py`) that splits files into packets by the
primary header and decodes them with the team's XTCE file. Written in-house on lxml (already a dependency),
about 500 lines. Anything it does not read is refused per packet and counted, never guessed. Packet time is
`epoch + sum(raw count x seconds per count) - leap_seconds`, which covers CUC and CDS time codes. Fields of
abstract containers (the CCSDS header) are not channels by default, because counters would always look "rare".

**Alternatives considered:**
- *Use LASP's space_packet_parser (BSD-3) as the decoder:* broader XTCE coverage, but three more dependencies
  (click, rich, lxml), a spline default that differs from the XTCE schema (order 0 vs the schema's 1), and less
  control for an air-gapped install. Used instead as the independent check (EXP-019).
- *Require teams to run Yamcs:* Yamcs is already supported, but many small teams do not run it.
- *Write a per-mission decoder:* does not scale; XTCE is the standard way teams describe packets.

**Consequences:**
- Not read yet: repeated/array entries, include conditions, sizes set by another field, containerEnd/nextEntry
  locations, containerStart inside an inherited container (tools disagree on its meaning), MIL-STD-1750A floats,
  math-operation calibrators, context calibrators (default calibrator used, with a note), names repeated across
  nested space systems.
- A CI job checks every field against space_packet_parser on NASA's CTIM and JPSS-1 packets on each push.
- Not yet run on a team's own XTCE file. That is the next proof needed.

---

## DEC-025: Licence: PolyForm Noncommercial or PolyForm Free Trial

**Date:** 2026-12-11

**Status:** Accepted

**Context:** The forum post and the pilot quickstart invite CubeSat operators to run ChronoScope, but the LICENSE
allowed viewing only. The project needs recurring income from commercial use (DEC-018, DEC-023).

**Decision:** ChronoScope is offered under PolyForm Noncommercial 1.0.0 or PolyForm Free Trial 1.0.0, at the
user's choice. Universities, public research organizations, charities, government teams and personal research use
it free. Companies may evaluate it for less than 32 days. Other commercial use needs a written licence from Utsav.

**Alternatives considered:**
- *AGPL-3.0:* open source and closest to the SatNOGS community; rejected for now because it gives up charging for use.
- *Apache-2.0:* widest adoption; rejected because anyone could sell it and income would come from services only.
- *Keep viewing only with written permission per team:* rejected; it slows every pilot.

**Consequences:**
- Still not "open source" (DEC-024).
- The GPL/AGPL extras keep their own licences; ask a lawyer before selling (DEC-023).
- Not legal advice. Have a lawyer check the licence before the first paid pilot.

---

## DEC-024: Public wording rules

**Date:** 2026-12-07

**Status:** Accepted

**Context:** Satellite teams will read the README and the reports. A claim that is too strong costs more than it wins.

**Decision:**
- Say "affected channels", not "went wrong first" or "root cause".
- Say "never tuned on", not "unseen".
- Never "open source" (the licence is source-available: noncommercial use and a free trial, DEC-025) and never "100%".
- Every public number comes from docs/EXPERIMENTS.md, with its limits nearby.

**Consequences:** the README was rewritten to match EXP-011 to EXP-018. Older entries in this log stay as written.

---

## DEC-023: Default install without GPL or AGPL packages

**Date:** 2026-12-07

**Status:** Accepted -- EXECUTED (`pyproject.toml`, `scripts/check_licences.py`, `.github/workflows/pilot.yml`)

**Context:** The project needs recurring income. Tigramite (GPL-3.0) and satnogs-decoders (AGPL-3.0) stand in the way of
selling a closed-source install (DEC-018). The pilot kit needs neither, except to read SatNOGS data.

**Decision:** `pip install` brings permissive packages only and gives a `chronoscope` command. The two are extras,
`[causal]` and `[satnogs]`. CI fails if a GPL or AGPL package gets into the default install.

**Alternatives considered:**
- *Replace them:* rejected for now; Tigramite's PCMCI is tested work and not needed for a pilot.
- *Release ChronoScope under the GPL:* not chosen; see DEC-025 for the licence.

**Consequences:**
- `requirements.txt` still has Tigramite: it is the developers' environment.
- The check reads what packages say about themselves. It is not legal advice; ask a lawyer before selling.
- The installed package is called `src`, which can clash with other programs, so use a venv. Renaming touches every
  import, so later.
- Publishing to PyPI or Docker Hub is left to the maintainer; a classifier makes PyPI refuse it.

---

## DEC-022: Show a command hint in reports, as a hint

**Date:** 2026-12-07

**Status:** Accepted -- EXECUTED (`src/chronoscope/pilot/hints.py`)

**Context:** The goal was to overcome "it does not find the cause". No dataset we have lists causes.

**Decision:** reports may say whether an unusual command came just before the event (EXP-017's frozen rule), which
channels may have moved first, and how many unusual channels each subsystem has. All are called hints;
the last two are called unvalidated. The "does not find the cause" line stays.

**Why not more:** EXP-017 passed, but on Mission2 it depends on a list of past events, and the fair part has 6
anomalies. Real causes need operators' cause labels, so a pilot.

**Alternatives considered:**
- *Guess a cause type from order or subsystem:* rejected, order failed in EXP-008 and EXP-010.
- *Retune the detector on Mission1 or 2:* rejected by DEC-020. EXP-018 uses a new spacecraft instead.

---

## DEC-021: Pilot kit, so a satellite team's data can be plugged in the same day

**Date:** 2026-12-07

**Status:** Accepted -- EXECUTED (`src/chronoscope/pilot/`, docs/PILOT_QUICKSTART.md)

**Context:** the next step is a pilot with a CubeSat team. Nothing could read their data. This is
engineering, not an experiment: no new accuracy claim.

**Decision:**
- One form inside (time, channel, value), one Parquet file per channel, and a YAML/JSON mapping file
  per satellite that refuses unknown settings.
- Ranking is the frozen EXP-012 method; a test checks that it orders channels exactly as the
  experiment code does. Status channels use EXP-016's rule. The reference is all history before the
  event window, so later data never change a result.
- Two guards: an error with no reference is not scored (it would get an arbitrary, huge score), and
  less than about 4 days of history is refused. Short or sparse history only warns.
- Every report carries a fixed "Limits" box. Live alerts are labelled UNVALIDATED (DEC-020).
- Servers are read-only: secrets come from environment variables, only over https, and redirects
  are not followed. A fetch that fails halfway is repeated in full; each fetch re-reads the last day,
  because satellites often send stored data late.
- No new dependency. Plots are hand-written SVG, so a report is one file with no scripts.

**Not done:** live tests of InfluxDB and Yamcs (mocked answers only); a COSMOS connection (CSV export
instead); raw CCSDS packets (need each mission's packet definitions).

**Alternatives considered:**
- *Retune the method for sparse data:* rejected for now, there is nothing to validate it on.
- *Extend the DSCOVR controller:* rejected, it is built around one fixed data format.

---

## DEC-020: Detection is not a ChronoScope strength yet; do not retune on the same data

**Date:** 2026-12-07

**Status:** Accepted

**Context:** EXP-015 failed: our detector tied a tuned GlobalSTD threshold on ESA-Mission1 and
lost to it on ESA-Mission2.

**Decision:**
- Keep `src/chronoscope/spacecraft/detect.py` as a working alarm (0.2 to 1.1 false alarms a
  month), and describe it as "on par with a tuned simple threshold", never as better.
- The test halves of Missions 1 and 2 are used up for detection. A new detector needs a new
  plan and data it has not been scored on.
- Lead with what passed: pointing to an affected channel once an event is known
  (EXP-012/013).

**Alternatives considered:**
- *Adjust the thresholds and rerun:* rejected, that is tuning on the test.
- *Report only the win over GlobalSTD at 3 and 5 SD:* rejected, misleading.

**Consequences:** roadmap step 2 is not done.

---

## DEC-019: Rank affected channels by rarity against their own nominal history

**Date:** 2026-12-07

**Status:** Accepted -- EXECUTED (EXP-012 PASS)

**Context:** EXP-008/010's onset rules compared a channel with a few hours of its own
past, so ordinary noise looked like a deviation.

**Decision:** `src/chronoscope/spacecraft/root_channel.py` scores each channel by how
rare its largest jump (vs the previous 2 h) and its excursion (vs the previous 3 days)
are among nominal windows of similar length over years of that channel's data.

**Alternatives considered:**
- *Predict each channel from other channels and telecommands* (the plan's sketch): not
  built. Own-history errors already reached 62/63 on the development half, and an
  anomaly in one channel would spoil the predictions of others.
- *Use how often a channel was labelled before:* rejected; it would learn this
  mission's repeat faults rather than read the telemetry. Reported as a baseline.

**Consequences:** We may say "given the event time, finds an affected channel: top 3 in
51 of 55 unseen ESA anomalies". We may NOT say "finds the root cause" or "detects
anomalies". Needs a long nominal history of the mission (the calibration used 7 years;
18 months sufficed in a development check).

## DEC-018: Trust fixes before pilots — clean install, CI, keys from env, signed audit log, honest wording

**Date:** 2026-12-07

**Status:** Accepted -- EXECUTED (code + tests; 575 passing)

**Context:** An outside review (2026-12-07) found trust leaks a buyer or pilot
partner would hit in the first hour:
- `pip install -r requirements.txt` failed: safety 3.7.0 (and every safety
  release up to 3.8.1) needs filelock<4, and every filelock 3.x has known CVEs
  fixed only in 4.x (36 for 3.29.0 per PyPI advisory data).
- API keys were hard-coded in the code.
- The audit chain had no secret, so anyone able to edit it could recompute every
  hash; it lived only in memory; `get_summary()` returned `chain_intact: True`
  without checking; `cli audit` checked a brand-new empty log.
- No CI; the test badge was hand-edited (README said 554 in one place, 511 in
  another).
- Demos still called threshold rules "AI" and printed hand-set "~89% success";
  README section 3 said the ESA run was "not yet complete" although EXP-008/010
  had finished with FAIL; README called the Bz→Kp result a "novel contribution".
- INSTALLATION.md listed commands that do not exist (`scripts/demo_local.py`,
  `cli report --format`, `cli ingest --file`, `pip install -e .`) and a stale
  "246 tests"; CONTRIBUTING named "ChronoScope AI Inc." (no company yet,
  DEC-013) and @chronoscope.ai addresses that could not be reached.

**Decision:**
- requirements.txt: drop `safety` / `safety-schemas` (dev-only scanner, not
  imported anywhere) and move filelock to 4.3.3. `pip-audit` stays as the
  scanner; `pip-audit -r requirements.txt` reports no known vulnerabilities.
- CI: `.github/workflows/tests.yml` — Python 3.13, `pip check`, full pytest on
  every push to main and every pull request. README badge comes from CI.
- API keys: read from `CHRONOSCOPE_API_KEYS` (comma-separated) on each request.
  Unset or empty → 503 (fail closed). Constant-time comparison; rejected keys are
  not logged.
- Audit log (src/chronoscope/audit/log.py):
  - optional HMAC-SHA256 signature per entry, key from `signing_key` or
    `CHRONOSCOPE_AUDIT_KEY`;
  - optional append-only JSON-lines file, `AuditLog(path=...)`, re-verified on
    load (a tampered file refuses to open);
  - `verify_chain(expected_latest_hash=...)` catches entries cut off the end,
    given a head hash kept elsewhere;
  - summary and export report the real chain status and whether it is signed;
  - CLI: `audit --file PATH [--expect-latest HASH]`.
- Wording: demos say "rule-based flags", show the rule score as a heuristic
  (not a probability), drop hand-set success rates, say NOAA (not NASA).
  README: Bz→Kp described as known physics reproduced (not novel); real ESA and
  SatNOGS results in section 3; license note (Tigramite GPL-3.0,
  satnogs-decoders AGPL-3.0); dashboard endpoints flagged as not behind the API
  key. INSTALLATION.md rewritten with checked commands. CONTRIBUTING and
  SECURITY use the one known contact (chronoscope.ai@gmail.com).

**Alternatives considered:**
- *Pin filelock back to 3.29.0:* rejected — brings back 36 known CVEs.
- *Drop the "tamper-evident" claim instead of signing:* rejected — HMAC signing
  is small and makes the claim true against anyone without the key.
- *Ed25519 signatures* (anyone can verify without the secret): better for
  outside verifiers but needs key distribution; HMAC now, asymmetric later if a
  customer must verify independently.
- *Wire an audit-file env var into the controller:* rejected for now — two
  processes appending to one file would fork the chain. Storage stays explicit,
  one writer per file.
- *Put /dashboard, /map, /globe behind the API key now:* deferred — the pages'
  JavaScript needs a key flow. Flagged in README and SECURITY.md.

**Consequences:** Clean installs work and are tested on every push. Starting the
API now needs `CHRONOSCOPE_API_KEYS` (the old demo key no longer works, by
design). Audit claims now match the code: unsigned catches accidents; signed
catches edits and rebuilds without the key; truncation needs an outside copy of
the latest hash. Open: license decision (with a lawyer), dashboard auth, and
anchoring the latest hash outside the log (e.g. in every exported report).

## DEC-017: Pool satellites within satellite x month strata, with an exact conditional CI

**Date:** 2026-12-06

**Status:** Accepted -- EXECUTED (src/chronoscope/spacecraft/storm_pool.py, 10 tests)

**Context:** GRBAlpha alone had 5 resets in storms. Its crude ratio (0.43) was
misleading because resets became rare just as solar maximum brought more storms.

**Decision:** Compare storm and quiet time only within the same satellite and
month. Given a stratum's total resets, the storm share is binomial and does not
depend on that stratum's rate; the sum over strata gives an exact CI.

**Alternatives considered:** crude pooling (confounded); Poisson regression with
stratum fixed effects (same estimate, but approximate CI at these small counts).

**Consequences:** Months without both storm and quiet time, or without resets,
add nothing, so the CI honestly reflects how little data informs the answer.
Bursts still make it too narrow; a one-reset-per-24 h check is always reported.

## DEC-016: Calibrated per-channel thresholds + chance/null baselines for onset diagnosis

**Date:** 2026-12-06

**Status:** Accepted -- EXECUTED (code + tests); real re-test pending (EXP-010)

**Context:** EXP-008's all-channel rerun showed the plain z > 4 "who moved
first" rule finds the labelled channel at chance level (37/196 vs ~38.5):
noisy and quantised channels trip at the first sample of the search window.

**Decision (src/chronoscope/spacecraft/esa_adb.py):**
- `--calibrate`: split each channel's pre-event baseline; fit median/MAD on the
  first 70%, and set the channel's threshold to max(k, 1.25 x the highest z it
  sustained in the quiet last 30%). A channel must beat its own normal noise.
- `--rank evidence`: order deviating channels by peak z / own threshold, not by
  time alone. Every onset now carries its threshold, so both rankings can be
  recomputed from the JSON.
- `--search-lead`: start looking earlier than 30 min before the label.
- Summary reports the chance level (expected labelled-first picks if a
  deviating channel were chosen at random), the labelled channel's rank
  (median, top-3, top-5) and channels deviating per event.
- `--null N`: the same diagnosis on N random windows at least 12 h from any
  label, giving the false-alarm baseline.

**Consequences:** Results are now reported as lift over chance and over quiet
windows, not as raw counts. Success bar for EXP-010: first-labelled clearly
above the chance line, and far fewer deviating channels in null windows than
in real events.

## DEC-015: SatNOGS CubeSat telemetry for the space-weather link; resets vs Kp as the first test

**Date:** 2026-12-06

**Status:** Accepted -- EXECUTED (code + tests); real run pending (EXP-009)

**Context:** ESA-AD timelines are anonymised (EXP-008), so the space-weather
question needs telemetry with real dates. SatNOGS DB stores frames from a
worldwide amateur ground-station network with real timestamps, and the
community satnogs-decoders package decodes ~170 CubeSats.

**Decision:**
- src/chronoscope/spacecraft/satnogs.py: fetch (SatNOGS DB telemetry API,
  paged, 429-aware, token from SATNOGS_DB_TOKEN), decode (satnogs-decoders,
  de-duplicating frames heard by several stations), detect resets (uptime drops
  or reset-counter rises between consecutive frames), and compare reset RATES in
  storm (max Kp >= 5 in the gap) vs quiet gaps, exposure-weighted, with an exact
  Poisson rate-ratio 95% CI (conditional binomial / Clopper-Pearson).
- First target: GRBAlpha (NORAD 47959, launched 2021): a 1U CubeSat whose
  beacon carries reset_count and uptime, observed through the 2024 solar
  maximum including the May 2024 Gannon storm.
- Gaps longer than 12 h are excluded (a reset cannot be timed inside them).

**Alternatives considered:**
- Per-channel storm/quiet distribution tests (temperature, battery): confounded
  by season, eclipse and orbit; left for later.
- Historic NOAA satellite anomaly database: real dates, but it ends long before
  the DSCOVR era.

**Consequences:** The first ChronoScope result that could link a real
spacecraft's behaviour to real space weather. Kp is planetary; LEO dose also
depends on the South Atlantic Anomaly and orbit, not modelled yet. satnogs-decoders
is an optional dependency (pip install satnogs-decoders).

## DEC-014: ESA Anomalies Dataset as the first real spacecraft telemetry; onset-order diagnosis

**Date:** 2026-12-05

**Status:** Accepted -- EXECUTED (code + tests); real run pending (EXP-008)

**Context:** ChronoScope had never run on real spacecraft housekeeping
telemetry -- the biggest gap for pilots, jobs and credibility (DEC-013). The
ESA Anomalies Dataset is public, real, engineer-labelled telemetry.

**Decision:**
- New package src/chronoscope/spacecraft/ with esa_adb.py: ESAMission reads the
  raw Zenodo layout (pickled channels/telecommands, labels.csv,
  anomaly_types.csv, channels.csv, telecommands.csv); events group labels by ID
  (Anomaly and Rare Event only; communication gaps skipped).
- Diagnosis per event = DEC-003's first question, "which parameter deviated
  first": robust-z onset order against each channel's own pre-event baseline,
  telecommands in the look-back before the first deviation, optional PCMCI on
  the event window (self-links dropped).
- Read the RAW dataset, not ESA-ADB's preprocessed TimeEval CSVs: raw keeps
  telecommand timestamps and every channel.

**Alternatives considered:**
- *NASA SMAP/MSL benchmark:* smaller, single-channel labels, also anonymised.
  Kept as a later second dataset.
- *Space-weather join on ESA-AD:* impossible -- the timelines are anonymised
  (EXP-008). Moved to SatNOGS / CubeSat pilot data with real dates.

**Consequences:** First spacecraft-level diagnosis capability. Onset order is
evidence, not proof (sampling rate and sensitivity affect who "moves first");
reports say so. pandas.read_pickle can execute code -- load only the official
Zenodo files.

## DEC-013: Go-to-market plan -- free pilots first, company after 3 customers

**Date:** 2026-12-05

**Status:** Accepted (plan; execution starts now)

**Context:** The goal is a plan that makes ChronoScope useful for a career, sellable, and able to scale. ChronoScope has a validated causal engine on 10 years of DSCOVR data, but no run on real spacecraft telemetry, no customer, no company, and a solo founder (DEC-002).

**Decision:**
- ChronoScope doubles as portfolio proof for space-software roles while the business is validated.
- Sales track: free pilots with university CubeSat teams -> paid investigations for small-sat startups (guess US$2-5k) -> monthly plan (guess US$500-2,000) -> insurer incident packages in year 2. Paid work starts only once the legal and company setup is in place.
- Product next: ESA Anomaly Detection Benchmark adapter (first real spacecraft telemetry), README pilot offer, then the verifiable incident package + free verifier, cause query API, audit-chain link.
- Targets: month 3 = 2 free pilots; month 12 = 3 paying customers + 1 co-founder committed.

**Alternatives considered:**
- *Sell the project/IP now:* rejected. No customers, revenue or team; the corpus is rebuilt from public data, so the price would be small.
- *Compete on AI anomaly detection:* rejected. Crowded (Google + Aerospace Corp, MDA, ESA). Compete on cause explanation and verifiable evidence.

**Consequences:** The next work focuses on real-telemetry validation and pilot readiness, not new causal features. Prices and targets are untested guesses until pilots answer the price question.

## DEC-012: Honesty cleanup -- remove fabricated metrics from README and detector

**Date:** 2026-06-13

**Status:** Accepted -- EXECUTED

**Context:** The README and the rule-based anomaly detector presented fabricated
numbers as if measured: a "89% historical success rate", "Confidence: 86%", and
similar_events_count literals (2841/847/89/...) framed as a database of
"historical precedent". No such database or model existed -- the values were
hand-set. With the causal engine now genuinely validated (DEC-010/011), the
project has real results to show and every reason to drop invented ones, which
would destroy credibility with any reviewer (CDL, employers, pilots).

**Decision:**
- README rewritten: stale test badge 334 -> 511; removed the fabricated
  success-rate / confidence / ROI claims; foregrounded the validated causal
  engine (corpus, Bz->Kp discovery, Gannon attribution, EXP-001/003/004/006/007);
  added an explicit "Honest Scope" section (validated vs not-yet-built).
- detector.py: removed similar_events_count entirely (a fabricated count with no
  honest value). Relabeled success_rate as an ESTIMATED operational prior
  (hand-set, not measured) in docstrings and display; dropped false precision
  (89.3% -> ~89%). The detector is now documented as rule-based, not a model.
- Removed similar_events_count from the API schema/routes too (pre-launch
  contract change). The unrelated ingestion success_rate (a real fetch metric)
  was left untouched.

**Alternatives considered:**
- Keep the numbers as "illustrative": rejected -- they were presented as
  empirical. Relabeling success_rate as an estimate is honest; a specific
  fabricated event count (2841) has no honest framing, so it is removed.
- Rename success_rate: rejected as needless churn -- it is a legitimate field for
  an estimated prior once documented as such.

**Consequences:** The public face and the detector now match the project's
honesty standard (DEC-002). 511 tests still pass (test_ai_detector + integration
API updated). If the causal engine later supplies real event-similarity, an
honest count can return.

## DEC-011: Causal explanation via a structural model on discovered parents

**Date:** 2026-06-13

**Status:** Accepted -- EXECUTED

**Context:** Causal discovery (DEC-010) yields the STRUCTURE (which drivers, at
which lags, cause Kp). To attribute a specific event to its cause we need effect
MAGNITUDES and a per-event decomposition.

**Decision:**
- src/chronoscope/causal/explanation.py: fit a linear structural equation on
  exactly the discovered causal parents of the target (the graph IS the feature
  selection), then decompose an event into per-driver contributions.
  CLI: python -m src.chronoscope.causal.explanation --root <corpus> [--top N]
       [--exogenous] [--exo-window H].
- Two attribution views, both legitimate, labelled explicitly:
  * FULL model (default): discovered parents incl. target autocorrelation. High
    R^2 but the persistence term absorbs the driver effect (it already showed up
    in the previous hour), UNDER-crediting the exogenous cause.
  * DRIVER attribution (--exogenous): drop autoregressive terms, spread each
    exogenous driver over lags 1..W (default 6). Estimates the CUMULATIVE causal
    effect of sustained forcing -- physically motivated (the magnetosphere
    integrates southward Bz over hours) and the honest view for storm attribution.
- Loads saved causal_graph.json if present, else runs discovery; missing rows
  dropped at fit time.

**Alternatives considered:**
- A single attribution mode: rejected -- neither alone is honest (full hides the
  cause in persistence; driver ignores persistence). Present both, labelled.
- do-calculus / counterfactual estimation: out of scope for v1; output and docs
  frame this as linear effect estimation UNDER the discovered DAG, not proof.

**Reasoning:** Using discovered parents as predictors avoids spurious regressors;
the driver mode's distributed lag matches cumulative-forcing physics.

**Consequences:** First product capability -- attributing geomagnetic events to
their causal drivers. KNOWN LIMITATION: the model is LINEAR, so on extreme storms
it over-predicts past the Kp ceiling of 9 (Kp saturates; the linear model
extrapolates) -- see EXP-007. Saturating/nonlinear coupling is future work.
Per-spacecraft anomaly diagnosis (vs geomagnetic-index attribution) needs
spacecraft housekeeping telemetry, not yet available.

## DEC-010: Causal discovery via PCMCI with effect-size-floored evaluation

**Date:** 2026-06-10

**Status:** Accepted -- EXECUTED

**Context:** Phase 2 needs a causal-discovery method over the feature matrix, a
way to grade its output against known physics, and a first-class causal-graph
object. PCMCI (Tigramite) is the standard for lagged causal discovery in
geoscience time series.

**Decision:**
- New package src/chronoscope/causal/: graph.py (CausalGraph -- directed lagged
  edges with strength + p, the first-class object), evaluation.py (known-physics
  scorecard), discovery.py (PCMCI runner -> CausalGraph, auto-scored). CLI:
  python -m src.chronoscope.causal.discovery --root <corpus>.
- PCMCI with the ParCorr test; lagged links oriented by time, contemporaneous
  taken only where tigramite orients them ('-->').
- Edges recorded at one explicit MCI significance (alpha, default 0.01) on the
  p-matrix -- not tigramite's looser internal default -- so weak spurious links
  do not slip in via a mismatched threshold.
- Grade on EFFECT SIZE, not significance. With ~85k autocorrelated hourly
  samples the effective N is far smaller, so p-values flag negligible partial
  correlations as significant. The CLI applies an effect-size floor by default
  (--min-strength, default 0.1 = Cohen small-effect boundary; NEGLIGIBLE_EFFECT);
  --min-strength 0 shows the full raw graph.
- Scorecard: GATING links must be found (bz_min -> kp); SOFT links reported as
  recall (bt_max -> kp, speed -> kp, in_icme -> kp); FORBIDDEN links must be
  absent (kp -> any upstream solar-wind var; g_scale -> upstream). passed = all
  gating found AND no forbidden violations.
- Missing values via tigramite's numeric missing_flag (NaN -> 999.).

**Alternatives considered:**
- Grade on presence/p-value alone: rejected -- at this N every trivial link is
  significant; presence-based grading fails on unavoidable weak artifacts.
- Trust tigramite's internal 0.05 graph significance: rejected -- inconsistent
  with the chosen alpha, recorded weak reverse edges.
- Granger / pairwise correlation: rejected -- no confounder conditioning, no
  proper multi-variable lag structure.

**Reasoning:** PCMCI conditions out confounders and orients by lag, going beyond
the -0.549 contemporaneous correlation toward a directed edge. Effect size is
the honest filter at large N with autocorrelation; 0.1 sits in the natural gap
between the true driver (0.181) and the artifacts (<=0.074) in EXP-006.

**Consequences:** ChronoScope produces and grades causal graphs; the default run
is robust, the raw graph one flag away. KNOWN LIMITATION: the unfloored graph
has weak non-physical reverse edges from autocorrelation-inflated significance
and unconditioned solar-cycle/rotation common-mode. Removing them at the source
-- conditioning on common-mode drivers, and/or moving to PCMCI+ which handles
autocorrelation natively -- is future work. Tigramite pinned in requirements.txt.

## DEC-009: Labeled training dataset as a materialized hourly feature matrix

**Date:** 2026-06-10

**Status:** Accepted -- EXECUTED

**Context:** Phase 2 causal discovery (PCMCI) needs a regularly-sampled,
aligned, labeled multivariate time series -- not 271M raw 1-second rows. And
the live ICME interval-join over full-resolution telemetry took ~6.5 min (271M
rows x 619 intervals, nested scan). Both are solved by resampling once and
materializing the labels onto the grid.

**Decision:**
- Build one derived artifact: <root>/derived/hourly_features.parquet, produced
  by src/chronoscope/corpus/training.py (build_hourly_features; CLI:
  python -m src.chronoscope.corpus.training --root <corpus>).
- Resample telemetry to a COMPLETE regular hourly spine from the first to the
  last telemetry hour. Hours with no telemetry are present as rows with NULL
  features (not absent) so the series keeps a regular cadence for PCMCI.
- MAG -> bz_mean, bz_min (peak southward), bt_mean, bt_max, mag_n. Plasma ->
  sw_speed_mean/max, density_mean, temp_mean, plasma_n (NULL after 2019-06-27,
  the H1_FC cutoff).
- Align labels AT BUILD TIME (paid once, on ~85k buckets not 271M rows):
  Kp/g_scale via ASOF join; in_icme + icme_mc_flag + icme_dst_min via the
  interval join (QUALIFY keeps one row per bucket -- the most geoeffective
  covering ICME if intervals ever overlap).
- Cadence is parameterised (hour default, minute available); both label sets
  (kp + icme) must exist or the build raises.

**Alternatives considered:**
- Materialise in_icme on raw 1-second telemetry: still 271M rows, too fine for
  PCMCI. Rejected for resample-then-join.
- Keep recomputing the interval-join live: 6.5 min every run. Rejected.
- 1-minute default cadence: ~5M rows, finer than the 3-hourly Kp response can
  resolve for the Bz->Kp link. Offered as an option, not the default.

**Reasoning:** Hourly is the OMNI-standard cadence for space-weather causal
work; Kp is only 3-hourly so finer telemetry buys little for the target link.
Resampling before joining turns the expensive nested scan into a cheap
aggregate plus small joins (build runs in ~45 s on the real corpus). A complete
spine with NULL gaps is what PCMCI assumes.

**Consequences:** The corpus now has a Phase-2 input that loads instantly
(~85k rows). Solar-wind-speed-driven causal links are limited to the 2016-2019
plasma era; MAG-derived (Bz, Bt) -> Kp links use the full ~10 years. The
artifact is regenerable and untracked (like the corpus and labels).

## DEC-008: Event labels in a sibling labels/ tree, joined at query time

**Date:** 2026-06-06
**Status:** Accepted

**Context:** Phase 2 causal work needs ground-truth event labels (geomagnetic
activity, ICME passages) cross-referenced against the telemetry corpus. Labels
come from different sources than telemetry (GFZ, NOAA, Richardson-Cane), have
different shapes (Kp is a regular 3-hourly series; ICMEs are sparse irregular
intervals), update on different cadences, and carry different licensing.

**Decision:** Store labels in a sibling `labels/` directory under the corpus
root -- NOT inside the dscovr/ telemetry partition tree, and NOT as columns on
telemetry rows. Layout:
  - labels/geomagnetic/kp_ap.parquet  (3-hourly: timestamp, kp, ap, g_scale, status)
  - labels/icme/richardson_cane.parquet  (interval table; built next)
Reading is unified: CorpusReader registers a `kp` view (and later `icme`) when
the files exist, so telemetry and labels join in one query. Each Kp value covers
a 3-hour UT interval; the stored timestamp is the interval START, so labeling a
telemetry row uses an ASOF join (most recent kp.timestamp <= telemetry.timestamp).

**Sources:**
  - Kp/ap: GFZ JSON webservice (kp.gfz.de/app/json), CC BY 4.0, Matzka et al.
    2021 DOI 10.5880/Kp.0001. Two calls (Kp, ap) joined on datetime.
  - G-scale is DERIVED from Kp (G1=Kp5 ... G5=Kp9), not a separate source.
    Because GFZ reports Kp in thirds (5- = 4.667 is Kp level 5 = G1), the
    derivation ROUNDS to the nearest Kp level rather than flooring. Raw kp is
    preserved as source-of-truth.
  - ICME: Richardson & Cane near-Earth ICME catalog (HTML table at
    izw1.caltech.edu/ACE/ASC/DATA/level3/icmetable2.htm; DOI 10.7910/DVN/C2MHTH).

**Alternatives considered:**
- Labels as columns on telemetry: rejected -- would explode multi-day ICME
  intervals into millions of per-second rows and force unrelated schemas together.
- Labels inside the dscovr/ partition tree: rejected -- different provenance and
  update cadence; re-fetching labels must never risk the telemetry corpus.
- A separate database: rejected -- DuckDB joins across Parquet trees natively;
  no new storage engine needed.

**Consequences:**
- Labels and telemetry stay physically separate but logically joinable.
- Fetch/parse logic lives in src/chronoscope/labels/; read path via CorpusReader.
- Querying `kp` on a corpus without labels raises a clear error (no silent empty).
- 28 new tests (24 geomagnetic + 4 reader label-view); suite now 437.

---

## DEC-007: Physical-plausibility filter as a third storage-layer gate

**Date:** 2026-06-06
**Status:** Accepted

**Context:** Whole-corpus validation (validation.py / EXP-002) found 647 plasma
rows with physically impossible proton_density_n_cc values: 636 negative (down
to -82.3 cm^-3) and 11 absurdly high (up to 3.57e10 cm^-3). These were NOT fill
values (-1e31) and were flagged data-quality-good (DQF=0), so the existing
fill-value and DQF gates did not catch them -- they are genuine source-level
corruption. 647 of 1.38M plasma rows (0.047%); MAG (271M rows) was clean.

**Decision:** Add a physical-plausibility filter as a THIRD gate in the storage
layer (write_partitioned_parquet), alongside the fill-value and DQF gates.
Rows whose physical quantities fall outside generous bounds (PHYSICAL_BOUNDS in
storage.py) are dropped at write time and never enter the corpus. Bounds:
  - proton_density_n_cc: [0, 200] cm^-3   (real L1 <100 even in extreme sheaths)
  - bulk_speed_km_s:     [150, 1500] km/s
  - ion_temperature_k:   [0, 1e8] K
  - bt_nt / b*_gse_nt:   [0,500] / [-500,500] nT
The filter is on by default (apply_plausibility_filter=True) and can be disabled
for raw data exploration. The existing corpus was remediated in place by
scripts/clean_corpus_plausibility.py (same bounds, imported from storage.py so
they cannot drift) -- 647 rows removed, no CDAWeb re-fetch needed.

**Alternatives considered:**
- Read-side filtering only (each consumer excludes bad rows): rejected -- pushes
  the problem downstream and every consumer must remember to filter. Corpus
  should be trustworthy as stored.
- Widen validation bounds until the check passes: rejected -- that hides
  corruption rather than removing it.
- Re-fetch the whole corpus with the new gate: rejected -- 10+ hours for no
  benefit over an in-place rewrite of 83 affected files.

**Bound rationale:** 200 cm^-3 for density catches 100% of the garbage (bad
positives were all >=500 except one at ~250) while never clipping a real
measurement (L1 density essentially never exceeds ~100). Tightening to 100 would
clip rare-but-real high-density events for zero additional garbage caught.

**Consequences:**
- Corpus is clean-by-construction for all future backfills.
- A small number of legitimate-but-extreme readings could in principle be
  clipped, but the bounds are set well beyond any physically real value.
- WriteReport now carries rows_dropped_implausible. 7 new unit tests pin the
  gate's behavior (409 tests total).

---

## DEC-006: Defer post-2019 definitive plasma to NOAA NCEI; corpus plasma stops at 2019-06-27

**Date:** 2026-06-06
**Status:** Accepted

**Context:** The CDAWeb HAPI plasma dataset DSCOVR_H1_FC was not updated past
2019-06-27 (the dataset effectively froze after the DSCOVR safe-mode incident).
The 1-second magnetometer dataset DSCOVR_H0_MAG is unaffected and runs to the
present. The 2026-06-06 backfill therefore produced a corpus with MAG coverage
2016-07-27 -> present (~271M rows) but plasma only through mid-2019 (~1.38M
rows). Post-2019 definitive plasma exists, but in a different product/format at
NOAA NCEI, not via the same HAPI endpoint.

**Decision:** Accept the asymmetric corpus as-is for now. MAG runs full-length;
plasma stops at 2019-06-27. Do NOT block Phase 2 causal work on acquiring
post-2019 plasma. The ingester already short-circuits plasma requests past the
H1_FC end date and logs a clear warning, so this is explicit, not silent.

**Alternatives considered:**
- Ingest NOAA NCEI post-2019 plasma now: rejected for this phase — different
  format/endpoint, real integration cost, and the 2016-2019 plasma+MAG window
  is already enough to develop and validate the causal pipeline.
- Drop plasma entirely and go MAG-only: rejected — the 2016-2019 joined
  plasma+MAG window is the richest part of the corpus for causal discovery.

**Reasoning:** The ~3-year overlapping plasma+MAG window spans real storms
(incl. the validated Sept 2017 G4 event, EXP-001) — sufficient to build labeled
datasets and run/validate causal discovery. Post-2019 plasma is an enhancement,
not a prerequisite.

**Consequences:**
- Any analysis requiring BOTH plasma and MAG is limited to 2016-07-27 ->
  2019-06-27 until NCEI ingestion is built.
- MAG-only analyses (and MAG-only anomaly windows) can use the full ~10 years.
- A future NCEI plasma ingester would extend the joined window; tracked as a
  follow-on, not scheduled.

---

## DEC-005: HAPI column-order verification + DSCOVR_H1_FC end-date acknowledgement

**Date:** 2026-05-26
**Status:** Accepted (implemented)

**Context:** DEC-004 committed to using the CDAWeb HAPI server for historical DSCOVR ingest, but the column mapping in the initial parser was based on documented dataset schemas rather than a live `/info` response (the development environment couldn't reach NASA domains). This was flagged as the first thing to validate before any corpus-building work began.

A 30-second `curl` against `https://cdaweb.gsfc.nasa.gov/hapi/info?id=DSCOVR_H1_FC` and `DSCOVR_H0_MAG` surfaced three things the documented-schema approach got wrong, plus one additional finding about dataset coverage.

**What we learned:**

1. **HAPI flattens vector parameters across multiple CSV columns.** A parameter declared with `size: [3]` (e.g. `V_GSE`, `B1GSE`) is published as three consecutive columns. The CSV column count is therefore much larger than the number of named parameters in `/info`. Real layouts:

   `DSCOVR_H1_FC` — **14 CSV columns**:
   `Time, DQF, V_GSE[0], V_GSE[1], V_GSE[2], V_GSE_ErrorBars[0..2], THERMAL_SPD, THERMAL_SPD_ErrorBars, Np, Np_ErrorBars, THERMAL_TEMP, THERMAL_TEMP_ErrorBars`

   `DSCOVR_H0_MAG` — **15 CSV columns**:
   `Time, B1F1, B1SDF1, B1GSE[0..2], B1SDGSE[0..2], B1RTN[0..2], B1SDRTN[0..2]`

2. **The original parser had every column wrong after `Time`.** Plasma parser assumed `[1]=Np` when it's actually `[1]=DQF`. Mag parser assumed `[2]=Bx` when it's actually `[2]=stddev of |B|`. If we had built corpus storage on top of this, every Parquet file would have contained silently wrong data — DQF values stored as density, stddev stored as Bx, RTN-frame values mixed in, etc. The errors would have surfaced weeks later as nonsense causal-discovery results, costing a re-run of the full multi-hour backfill.

3. **`THERMAL_TEMP` is published directly in Kelvin.** The original parser computed temperature from thermal speed via `T = v_th² × 60.5`. That math is now redundant and removed; we use the published value directly.

4. **`DSCOVR_H1_FC` was not updated past 2019-06-27.** The dataset's `stopDate` in `/info` is `2019-06-27T23:58:59Z`. This corresponds to the DSCOVR safe-mode incident in June 2019; later definitive plasma data exists at NOAA NCEI in a different format, but not on CDAWeb HAPI. The `DSCOVR_H0_MAG` dataset is unaffected — its `stopDate` is current (`2026-04-05` at time of verification) and continues updating.

**Decision:**

- Rewrite both parsers to match the verified column order.
- Drop the thermal-speed-to-temperature math; use published `THERMAL_TEMP` directly. Keep thermal speed as a separate parameter for downstream use.
- Preserve `DQF` (data quality flag) in the parameters dict so downstream filters can drop bad-quality rows.
- Add a `DSCOVR_H1_FC_END_DATE` constant (`2019-06-28`, exclusive upper bound) and gate plasma fetches on it. Post-2019 plasma requests get a clear `WARNING` log entry and skip the HTTP round-trip instead of silently returning an empty corpus.
- MAG fetches are unconditional (other than the operational-date floor from DEC-004) since `DSCOVR_H0_MAG` covers the full operational period.

**Coverage consequences for the planned corpus:**

| Product | Coverage | Years available |
|---|---|---|
| `DSCOVR_H0_MAG` (1-sec magnetometer) | 2015-06-08 → present | ~11 years |
| `DSCOVR_H1_FC` (1-min Faraday Cup plasma, definitive) | 2016-06-03 → 2019-06-27 | ~3 years |

Post-2019 plasma backfill is a separate work item — see EXPERIMENTS.md for the open question.

**Alternatives considered:**

- *Continue building corpus storage on the unverified parser* — Rejected. Compounding investment on a wrong foundation. The cost of verification was 30 seconds of `curl`; the cost of discovering the bug after a multi-hour backfill would be the entire backfill.
- *Use only MAG for now, defer plasma to later* — Tempting but rejected. Causal discovery between plasma and field parameters (e.g. `Bz` → enhanced geomagnetic activity, `density × velocity` → dynamic pressure) is the whole scientific point. We need both products in the corpus from the start, even if the plasma window is shorter.
- *Switch to NOAA NCEI plasma archive immediately to get post-2019 coverage* — Deferred. NCEI uses NetCDF in a different schema; integrating it is significant work that would push back Phase 1. Better to ship the 3-year plasma corpus now and add post-2019 as DEC-006 once basic ingest + storage works.

**Reasoning:**

- Verifying assumptions at the lowest layer of the stack early is dramatically cheaper than discovering wrongness after layers of code depend on it.
- The 3-year plasma window is still 3 × 365 × 1440 ≈ 1.5M plasma records, plenty for initial causal discovery experiments. The full MAG corpus (11 years × ~86k records/day ≈ 350M records) is also more than enough.
- Preserving `DQF` is cheap and protects future ML experiments from silently consuming bad-quality rows.

**Consequences:**

- *Easier:* Corpus we build now is trustworthy by construction. No silent data corruption to chase later.
- *Easier:* Operators get a clear warning instead of mysterious silence when requesting post-2019 plasma. The H1_FC end-date being a named constant makes the constraint discoverable.
- *Harder:* The 3-year plasma window vs 11-year MAG window means any joined plasma+mag corpus is limited to ~3 years until we ingest NCEI post-2019 plasma. We accept this for now.
- *Harder:* `_safe_float` still treats HAPI fill values (`-1.0E31`) as valid data. A future filter pass needs to drop fill rows before training.

---

## DEC-004: Use HAPI for historical DSCOVR ingest; Parquet + DuckDB for the corpus

**Date:** 2026-05-25
**Status:** Accepted

**Context:** Phase 1 of the causal-diagnosis work (DEC-003) requires a multi-year historical DSCOVR corpus. The storage approach was flagged as an open blocker. Two sub-questions had to be resolved:

1. *How do we pull historical DSCOVR data?* The live ingester uses the SWPC 7-day rolling JSON files, which are useless for archive work.
2. *Where do we store the resulting corpus?*

**Decision:**

**Fetch path:** Use the CDAWeb HAPI server (`https://cdaweb.gsfc.nasa.gov/hapi/`) as the primary access mechanism for historical DSCOVR data. Two datasets are relevant:

- `DSCOVR_H0_MAG` — 1-second definitive fluxgate magnetometer data (Bx/By/Bz in GSE, magnitude)
- `DSCOVR_H1_FC` — 1-minute Faraday Cup solar wind plasma (proton density, velocity vector in GSE, thermal speed)

HAPI is a standardized REST/CSV interface (`/info`, `/data` endpoints) with no auth required. It returns ASCII CSV streamed over HTTPS — no CDF/netCDF binary parsing required for the MVP.

**Storage path:** Persist the corpus as **partitioned Parquet files** on local disk under `data/corpus/dscovr/{instrument}/year={YYYY}/month={MM}/*.parquet`. Query via **DuckDB** (zero-config, embedded) over the Parquet files. No database server, no orchestration layer.

**Coordinate-frame note:** Archive MAG data is published in GSE; the live SWPC ingester publishes in GSM. We will NOT convert in the ingester — we will store under explicitly-named `bx_gse_nt` / `bx_gsm_nt` parameter keys so downstream code can choose. A coordinate-conversion layer can be added later if needed for cross-source comparison.

**Alternatives considered:**

- *Parse CDF files directly from SPDF mirror (`spdf.gsfc.nasa.gov/pub/data/dscovr/`)* — Rejected as primary path. Adds `cdflib` dependency and CDF metadata parsing complexity. Kept as future fallback for resilience if HAPI is down or for sub-second sampling we don't need yet.
- *TimescaleDB / PostgreSQL with time-series extension* — Rejected. Adds a daemon, requires schema migrations, operational burden. Real benefit (concurrent writes, multi-tenant queries) is irrelevant at our current scale and team size.
- *Raw JSON or CSV files in the repo* — Rejected. No compression, no columnar pruning, slow to scan.
- *DuckDB native tables (`.duckdb` file)* — Rejected as the storage format. Parquet is more portable, can be read by anything (pandas, polars, Spark), and DuckDB queries Parquet natively. Best of both worlds: open format + fast queries.

**Reasoning:**

- **HAPI over CDF**: A 10-line `requests.get(...)` call returning CSV is dramatically simpler than parsing CDF binary files. We can iterate fast. The CDF path remains available if we ever need it.
- **Parquet over alternatives**: At our estimated corpus size (see below), columnar Parquet gives ~5–10× compression versus raw CSV, predicate pushdown via DuckDB, and zero infrastructure. We are not write-heavy; we ingest once and query many times.
- **DuckDB over a server DB**: Single-machine analytical workloads with a small team. Embedded DuckDB removes an entire layer of operational complexity for no measurable cost at our scale.
- **Partition by year/month/instrument**: keeps individual files small (tens of MB), makes time-range queries fast via partition pruning.

**Estimated corpus volume (grounded but not yet measured):**

DSCOVR has been operational since 2016-07-27. Through 2026, that's ~10 years.

| Dataset | Cadence | Daily est. | Yearly est. | 10-year est. |
|---|---|---|---|---|
| `DSCOVR_H0_MAG` (1-sec MAG) | 86,400 records/day | ~1.5–3 MB CDF (per THEMIS 1 Hz mag sibling at SPDF: 1.7 MB/day) | ~0.5–1 GB | ~5–10 GB raw |
| `DSCOVR_H1_FC` (1-min FC plasma) | 1,440 records/day | ~100–300 KB | ~50–100 MB | ~0.5–1 GB raw |
| Combined raw | | | | **~6–11 GB raw** |
| Combined Parquet (zstd) | | | | **~1–3 GB on disk** (estimate, 5× compression) |

These are inferred from sibling datasets at SPDF and standard cadence × bytes-per-record arithmetic — we have not yet downloaded a real DSCOVR file from the development environment (NOAA/NASA domains were not reachable from it). First actual ingestion will validate or correct these numbers; the conclusion (fits comfortably on a laptop, no need for cloud or server DB) is robust to even a 3× miss.

**New dependencies required:**

- `pyarrow` (Parquet read/write) — well-maintained, standard
- `duckdb` (embedded analytical query) — single-binary install, no daemon

Both are pure-Python-installable and have no native build steps on standard Linux/macOS. To be added to `requirements.txt` when the corpus storage layer ships.

**Consequences:**

- *Easier:* Building Phase 1 (historical ingest, labeled training data, eval framework) is now a straight line — write code, run it, write Parquet.
- *Easier:* Anyone can inspect the corpus with any Parquet-aware tool (pandas, polars, command-line `duckdb` CLI). No vendor lock-in.
- *Harder:* If we ever need concurrent writes from multiple processes or true real-time append, we'll need to revisit (Parquet append patterns are awkward). Not a near-term concern.
- *Harder:* HAPI is one external service. If CDAWeb is down during bulk ingestion, we'd need to fall back to the SPDF mirror or wait. We should plan an offline-resumable bulk ingest script with checkpoint files for the multi-year backfill.

---

## DEC-003: Build automated causal root-cause diagnosis as the next major capability

**Date:** 2026-05-25
**Status:** Accepted

**Context:** ChronoScope currently detects anomalies but doesn't diagnose them. Operators still spend days reconstructing causal chains manually. This is the actual bottleneck in the "weeks of investigation" problem.

**Decision:** Build a causal diagnosis engine that, given an anomaly, automatically determines: which parameter deviated first, how the failure propagated through correlated parameters, and produces a verifiable explanation. Use established causal inference techniques (PCMCI, Granger causality, transfer entropy, DoWhy) rather than novel research.

**Alternatives considered:**
- *Cross-organization federated intelligence platform* — Rejected as next step. Requires too much capital and timeline for current resources. Will revisit after causal diagnosis succeeds.
- *Better visualization / dashboard* — Rejected. Already exists in OpenMCT. Not differentiating.
- *Real-time alerting improvements* — Rejected. Incremental, not transformative.
- *Deeper ML on anomaly detection itself* — Deprioritized. Diagnosis is the actual customer pain, not detection.

**Reasoning:**
- Solves a long-standing (40+ year) industry problem
- Builds on ChronoScope's existing strengths (replay + audit)
- Achievable in 12-18 months with focused effort
- Acquisition-worthy combination (audit chain + causal AI is unique)
- Bridges to the federated moonshot (need causal infrastructure first anyway)

---

## DEC-002: Keep the project record in the repository

**Date:** 2026-05-25
**Status:** Accepted

**Context:** Solo founder building a complex ML system. Limited capital for hires. Work needs continuity from one working stretch to the next.

**Decision:** Use GitHub as the single source of truth. DECISIONS.md and EXPERIMENTS.md record what was decided and tested, and why.

**Honest limitations of this approach:**
- Less domain intuition than a dedicated ML researcher
- Acquisition due diligence value is lower than having named human experts on the team
- Still need to bring on a human ML cofounder before serious acquisition discussions

**Why we're doing it anyway:**
- Best available option given current capital
- Sufficient for prototype stage that proves the concept
- Generates traction needed to raise funds / recruit the right human teammate

---

## DEC-001: Repository cleanup and honest positioning

**Date:** 2026-05-25
**Status:** Accepted (implemented)

**Context:** Original README and documentation contained overclaims (TRL 7, "exclusive" public data, "AI" for threshold detection, "first unified platform"). Repository contained junk files, encoding issues, and committed generated output. CDL application reviewers and potential customers would see this.

**Decision:** Rewrite all public-facing documentation to be technically honest. Remove sensitive internal docs (pricing strategy, SBIR draft) from public repo. Fix encoding issues. Update test count to actual 334 (was variously 181, 246).

**Reasoning:** Credibility with sophisticated reviewers (CDL mentors, space industry technical people, potential acquirers) requires honest claims. Overclaims that get caught in due diligence cost more than the marketing benefit they provide.

---

## Template for Future Decisions

```
## DEC-NNN: [Short title]

**Date:** YYYY-MM-DD
**Status:** Proposed / Accepted / Superseded by DEC-XXX

**Context:** What problem are we solving? What constraints exist?

**Decision:** What we're doing.

**Alternatives considered:** Other options and why we rejected them.

**Reasoning:** Why this choice over the alternatives.

**Consequences:** What this commits us to, what becomes easier, what becomes harder.
```
