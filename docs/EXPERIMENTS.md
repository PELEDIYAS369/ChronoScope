# ChronoScope — ML Experiments Log

A research notebook for every ML experiment we run: what we tried, what data,
what we found, what it means.

This is the equivalent of a researcher's lab notebook. Without it, we will
repeat failed experiments and forget hard-won insights.

Format: most recent experiments at the top. Number them sequentially
(EXP-001, EXP-002, ...).

---

## EXP-080: A team says which channels measure the same. Is the broken one easier to find?

**Date:** 2027-01-02
**Status:** PLANNED. Rules, code and pass marks are pushed before any of the test days happen. Run once, on or after 2027-01-05 06:00 UTC.

**Why:** in EXP-061 one of three spacecraft was broken and ChronoScope had the broken channel among its first three for 43%. A simple vote of two against one had 52%, because it is told which channels measure the same thing. This gives ChronoScope the same knowledge.

**What is new** (`spacecraft/same_thing.py`). The team writes down groups of channels that measure the same. Here these are seven groups of three: each quantity on SOLAR1, ACE and IMAP.
1. *Four looks at every channel:* how far the mean of the event, and the mean of its second half, are from an equally long time just before; the mean itself, in case the start is marked too late; and how rough the channel is.
2. *Compared within the group.* How much the three usually differ in each look is learned from all earlier stretches. What counts is how much less unusual the whole group would be without this one channel. What all three show is no fault. When the wind itself moves a lot, larger differences are allowed.
3. *A repeated value:* a channel that sends one value for half the event or longer is compared with how long it did that before.
4. *Order:* the largest of these, plus the score that `pilot rank` goes by today.

**Data:** the recording of EXP-061, which goes on by itself. Used for practice: everything before 2027-01-01 06:00 UTC. Nothing after that has been looked at.

**Test days:** 2027-01-02 06:00 to 2027-01-05 06:00 UTC. If all three spacecraft send at fewer than 40 of the drawn moments, the end moves by whole days until there are 40. If the recorder leaves a hole of more than 6 hours in which nobody sends, the end moves by as many whole days as are needed to make up for it.

**Faults:** those of EXP-061, made by the same code. One channel is broken for 30 minutes: shifted, drifting, stuck at its last value or noisy, 5 times the usual distance between the spacecraft. 3 spacecraft, 7 quantities, 4 kinds, four times each: 336 faults at random moments (seed 80).

**Compared with, on the same faults:** the order of `pilot rank` today, the order up to 0.2.0, the vote, both z-scores, and a new simple rule that knows as much: the vote counted from the time just before. Chance: 14% for the channel, 33% for the spacecraft.

**Question 1, is it better than the best so far? Pass (all four):**
1. the broken channel is among the first three for more than 52%;
2. the right spacecraft comes first for more than 54%;
3. channel: ahead of the vote and of today's order on the same faults, 95% intervals above zero (whole 6-hour blocks drawn);
4. spacecraft: ahead of the order up to 0.2.0 and of today's order on the same faults, 95% intervals above zero.

**Question 2, is it worth more than a simple rule? Pass:** the channel is among the first three more often than with the vote counted from the time just before, 95% interval above zero.

**Counted, no pass mark:** faults of half the size, and a start that is marked 10 minutes late (a quarter of the faults each); real disagreements, as in EXP-061.

**Practice** (252 faults each, channel among the first three / right spacecraft first):

| | New | Today | Up to 0.2.0 | Vote | Vote since before | Largest z |
|---|---|---|---|---|---|---|
| 29 December to 1 January, the days of EXP-061 | 86% / 81% | 45% / 51% | 45% / 56% | 49% / 45% | 48% / 52% | 34% / 44% |
| 27 to 29 December | 90% / 82% | 56% / 60% | 49% / 56% | 45% / 54% | 45% / 51% | 36% / 46% |
| Half the size, both periods (63 each) | 68 and 75% | 33 and 46% | 38 and 48% | 52 and 65% | 54 and 51% | 17 and 25% |
| Marked 10 minutes late, both periods (63 each) | 78 and 86% | 46 and 60% | 44 and 56% | 76 and 73% | 43 and 38% | 35 and 38% |

By kind, channel among the first three: stuck 98 to 100%, shifted 87 to 92%, noisy 84 to 92%, drifting 73 to 79%. ACE 64 to 77%, IMAP 94 to 95%, SOLAR1 99 to 100%.

**Said in advance:**
- Practice figures often come out too high. The rule was chosen on these days, with about 20 variants; most of them lay within a few points of each other.
- The faults are staged and start exactly at the marked time. Real ones are harder (EXP-058).
- A large part of the gain on stuck values comes from a plain fact: real solar wind never shows the same digits for 15 minutes. An instrument that rounds strongly would gain less.
- ACE is at another place and sees the wind some minutes later, so its faults are harder to tell from the wind.
- On real disagreements the new order is **not** better in practice: the channel that stands alone is among the first three for 23 of 55, the vote has 35. Most of them are ACE's delay, which is ordinary for it. Nobody knows who was right there.
- A group needs at least three channels. With two it can only say that they differ.

**What follows:** it goes into the product, as a setting in which a team names such groups, only if both questions pass and its owner agrees. Otherwise nothing changes.

**FREEZE RECORD, 2027-01-02:** `src/chronoscope/spacecraft/same_thing.py` and `spacecraft/solar_wind.py`; the command is `python -m src.chronoscope.spacecraft.same_thing --feed feed.csv --since 2027-01-02T06:00 --until 2027-01-05T06:00 --json exp080.json`.

---

## EXP-079: A live alert that makes itself stricter, tested on Hubble

**Date:** 2027-01-01
**Status:** COMPLETE: all four questions FAIL. On Hubble the alert kept to 0.82 wrong messages a month, where the alert of EXP-078 sent 2.95, but it found only 39 of 476 troubles (8%). It is not in the product.
Rules, code, list of troubles and pass marks were pushed (e493b22) before any reading of the test was scored; run once. After that and before the test one repair of the reader (3da3cae): signals without a value in a file are left out.

**Why:** the alert of EXP-078 remembers the signals of earlier troubles. On INTEGRAL it found 112 of 156, but with 2.06 wrong messages a month where one was allowed. Nothing in it noticed that it was wrong too often, and 60 of its 96 wrong messages from the memory rested on one or two signals.

**What is new** (`spacecraft/strict_memory.py`). What a returning status change is worth, and the allowances of the other parts, stay as in EXP-078.
1. *It sets its own level, every week.* The weight needed for a message is the lowest one with which the whole alert, all parts together, would have sent at most 0.85 wrong messages a month in the last three years. The memory may always send 0.1 a month and never more than 0.6. Only notes at least a week old are used. Until there are 60 days to look back on, the level is 0.6 (it was 0.5, fixed).
2. *Few signals count less.* When only one or two signals say that a trouble is back, the weight counts 0.85 times.

**Practice** (each spacecraft gone through in order, as if live; troubles found, in brackets those found without the commonest trouble, and wrong messages a month):

| | Troubles | Without the memory | EXP-078 | New |
|---|---|---|---|---|
| RXTE | 44 | 14 (7), 0.64 | 24 (10), 0.73 | 22 (8), 0.72 |
| NICER | 69 | 19 (19), 0.62 | 35 (34), 0.72 | 33 (32), 0.84 |
| Suzaku | 76 | 18 (18), 0.47 | 44 (30), 0.85 | 42 (29), 0.90 |
| INTEGRAL | 156 | 18 (16), 0.67 | 112 (39), 2.06 | 97 (23), 0.89 |

Below one wrong message a month on all four. The price: a little less is found, and on INTEGRAL without the commonest trouble only 23 of 80 (29%), which would not have been enough for question 1. More than 100 variants were tried on these four, so the numbers are optimistic. Left out because not clearly better: other ways to add up the signals, a model learned from the other spacecraft, a trust for every table of signals, separate levels for few and many signals, a look back of one year, one controller for all parts.

**Test data, new to this project:** the Hubble Space Telescope, 15 July 2010 to 10 November 2015. Two small files of every exposure in the public archive: the telemetry of the instrument at the exposure, and how steadily the telescope pointed (`spacecraft/hubble.py`). Judgements that the ground software itself writes into these files are left out. For the reader a few files were opened, without comparing them with the troubles. Counted before the test, nothing scored: 1,514 whole-number signals, 905 measured values, readings in 62% of the quarters of an hour, 476 of the 481 troubles with readings, 446 of them with guide stars.

**Troubles:** the control team's daily reports (numbers 5189 to 7059), which list every anomaly with a number and a time; the lists are in the code:
- 451 times a guide star was not found, was found late, or was lost; those within six hours count as one, each lasts one orbit;
- 30 other troubles: instruments suspended or in safe mode, lock-ups, recorders, gyroscopes;
- neither right nor wrong: 33 planned works and losses of data.

Everything else counts as wrong. The first 67 days are the history. A trouble without a reading at its time is left out for every rule.

**Known limits of this test, before it is run:**
- nearly all troubles are of one kind, so the count without it rests on at most 30 and will be uncertain;
- there are readings only when something is observed, and some of the 30 may not show in them;
- a guide star that is not found shows in the pointing file of the same exposure. Finding it says that the alert recognises a trouble it was told about, not that it foresees one.

**Compared with** the alert of EXP-077 (the best so far that kept to one wrong message a month on practice), the alert of EXP-078, the new one without its memory, today's alert, and a limit in standard deviations chosen on the test itself so that it has no more wrong messages than the new alert. Counted as in EXP-074 to EXP-078.

**Questions, run once** (everything is counted twice, with and without the guide stars; without them, they are neither right nor wrong):
1. *Usable:* at most one wrong message a month, and at least 40% of the troubles found, both times.
2. *Better than the best quiet alert so far:* more found than by the alert of EXP-077, with a 95% interval above zero, both times, and at most one wrong message a month.
3. *Better than a simple limit:* the same against the limit above, both times.
4. *Stricter without losing much:* fewer wrong messages than the alert of EXP-078, and at least 80% of what it finds.

Only if all four pass does it become a proposal for the product.

**Result** (run once; 1,514 whole-number signals and 905 measured values, 20 September 2010 to 9 November 2015, 38 months with readings; 476 of the 481 troubles have readings):

| | Found, of 476 | Within an hour | Wrong a month | Found by chance | Found without the guide stars, of 30 |
|---|---|---|---|---|---|
| New: stricter memory | **39 (8%)** | 33 | **0.82** | 1.7% | 5 (17%) |
| Part of it: the memory alone | 33 (7%) | 30 | 0.26 | 1.0% | 3 (10%) |
| Part of it: all but the memory | 11 (2%) | 5 | 0.58 | 0.8% | 3 (10%) |
| EXP-078, without the strictness | 117 (25%) | 92 | 2.95 | 5.6% | 9 (30%) |
| EXP-077 | 12 (3%) | 7 | 1.05 | 1.4% | 4 (13%) |
| Today's alert | 135 (28%) | 30 | 26.2 | 26% | 19 (63%; by chance 59%) |
| Simple limit, 200 standard deviations | 8 (2%) | 3 | 0.61 | 0.6% | 1 (3%) |

1. *Usable:* **FAIL.** The wrong messages stay below one a month, but 8% are found where 40% were needed; 17% without the guide stars.
2. *Better than the best quiet alert so far:* **FAIL.** With all troubles 5.7 percentage points more (interval 3.6 to 8.0); without the guide stars 3.3 points (-6.7 to 13.3), so not shown.
3. *Better than a simple limit:* **FAIL**, narrowly. With all troubles 6.5 points more (4.2 to 9.0); without the guide stars 13 points (0 to 30), and zero does not count as above zero.
4. *Stricter without losing much:* **FAIL.** 31 wrong messages instead of 112, but only 39 of 117 troubles kept (33%; 80% needed).

**Looked at afterwards, not planned:**
- *Most troubles hardly show in these readings.* In 183 of the 446 guide star troubles not one status signal changed in a way the alert listens to. The signals that tell such a trouble from an ordinary day (19, mostly "the exposure was interrupted" and "the target was not centred") reach 105 of the 446 (24%). There are readings only at exposures, so this is a weak place to look for a fault, and 40% was hardly within reach of a memory.
- *The strictness works, but it is blunt.* After half a year the level rose from 0.6 to 0.75, and then stayed between 0.65 and 0.85. It is one level for all signals, so the good ones are silenced together with the bad ones: the memory sent 0.26 wrong messages a month where up to 0.6 were allowed, and found 33 where the fixed level found 112.
- *Some wrong messages look like the same trouble, not noted.* At least five of the 31 come with an interrupted exposure or a target that was not centred, on days without a report. They count as wrong, as fixed before.

**What it means:** an alert can hold itself to one wrong message a month on a spacecraft it has never seen, where the same alert with fixed numbers sent three. That part held on the new spacecraft as in practice. But it does so by staying silent, and it does not find enough. Practice had said 42% to 62%. How much can be found depends first on whether the troubles show in the readings at all.

**To beat:** 39 of 476 with 0.82 wrong messages a month, 5 of 30 without the commonest trouble, and the mark of 40% with at most one, both times. First to try: a level for every signal by itself, so that a signal that proved right stays loud while the others go quiet; and a test on readings that run all day, not only at exposures. Hubble from 2010 to 2015 is used up for alerts.

---

## EXP-078: A live alert that remembers earlier troubles, tested on INTEGRAL

**Date:** 2026-12-31
**Status:** COMPLETE: questions 1 and 2 FAIL, question 3 PASS. On 156 troubles of INTEGRAL the new alert found 112 (72%), the alert of EXP-077 21 (13%), but with 2.06 wrong messages a month where one was allowed. It is not in the product.
Plan, code, list of troubles and pass marks were pushed (b4c5295) before any reading of the test was looked at or scored; run once.

**Why:** on RXTE the status signals doubled what was found (EXP-077), and most wrong messages came from the measured values. In 12 of the 27 missed troubles an error flag was up, but it had been up on other days too, too often for an alert that knows nothing about the past troubles. Most of these were the same trouble coming back.

**What is new** (`spacecraft/returning_flags.py`). A change is one state of one status signal that appears, or that is missing, as in EXP-077.
1. *A memory of noted troubles.* From a week after the end of a trouble that the team has noted, every change seen during it counts as a sign of trouble. When the same change comes back, its weight is k / (k + n + 1): k noted troubles in which it was seen, n earlier days with it outside any trouble. A weight of one half or more sends a message by itself: the change was seen in more noted troubles than on other days.
2. *Most of the allowance for status signals.* Messages allowed a month: 0.3 for the measured values (it was 1.0), 0.3 for states that appear (as before), 0.1 for states that are missing (0.2).

Nothing else is learned, and every number is fixed.

**Practice** (each mission gone through in order, as if live; troubles found, and wrong messages a month):

| | Troubles | EXP-077 | Less allowance, no memory | Memory alone | New |
|---|---|---|---|---|---|
| RXTE | 44 | 17, 1.26 | 14, 0.64 | 18, 0.13 | 24, 0.73 |
| NICER | 69 | 19, 0.64 | 19, 0.62 | 26, 0.13 | 35, 0.72 |
| Suzaku | 76 | 27, 0.94 | 18, 0.47 | 37, 0.43 | 44, 0.85 |

More than half are found on each, with less than one wrong message a month. All three were used before and about 60 variants were tried on them, so the numbers are optimistic. A check that the memory does not see the answer: with the notes moved to other times, the memory alone finds none, once 2 and once 1 of them. Tried and left out: a weight that sets its own level from past wrong messages (as good, not better), one third as the level (more found, up to 1.3 wrong a month), only states that appear.

**The comparison is not even, on purpose:** the new alert uses the team's notes from a week after each trouble, the others do not. It can only be used by a team that notes its troubles.

**Test data, new to this project:** INTEGRAL, ESA's gamma-ray satellite, July 2003 to October 2009. Housekeeping of its pointings, and of times without a plan, in NASA's public archive (revolutions 85 to 855): spacecraft, spectrometer, imager, both X-ray monitors, optical camera and modes, all columns, shortened to 15 minutes. Slews of a few minutes are left out. No science is done, and mostly nothing is archived, while it passes the radiation belts every three days. For the reader one revolution of 2012 was opened, outside the test; of the test period, only names of files and columns.

**Troubles:** the control centre's weekly mission reports (numbers 36 to 368) and their numbered problem reports; the lists are in the code (`spacecraft/integral.py`):
- 160 times something on board stopped, went wrong or changed by itself: 71 resets of the radiation monitor alone, broken-down high voltages and latched-up detector modules of the imager, X-ray monitors whose program was not loaded after an eclipse, computer resets, battery regulators and power lines that switched by themselves, two safe modes.
- Neither right nor wrong: problem reports without a time that could be found, and reports about programs, packets and commands with nothing wrong on board.
- Everything else counts as wrong, also values out of limits for which the team noted "no action".

The first 67 days are the history. A trouble without a reading at its time is left out for every rule.

**Compared with** the alert of EXP-077 unchanged, the best so far; the same with more messages allowed, chosen on the test itself so that it has no more wrong messages than the new alert; today's alert; and a limit in standard deviations chosen in the same way. Counted as in EXP-074 to EXP-077.

**Questions, run once:**
1. *Usable:* at least 40% of the troubles found, with at most one wrong message a month.
2. *Better than the best so far:* more troubles found than the alert of EXP-077, with a 95% interval above zero, and at most one wrong message a month.
3. *Better than a simple limit:* the same, against the limit above.

**One trouble is nearly half of the list**, and an alert that knows only that one would pass. So all is counted a second time without the 71 resets of the radiation monitor (they are then neither right nor wrong). Only if all three questions pass both times does it become a proposal for the product.

**Result** (run once; 5,837 whole-number signals and 1,279 measured values, 30 August 2003 to 16 October 2009, 67 months of data; 156 of the 160 troubles have readings):

| | Found, of 156 | Within an hour | Wrong a month | Found by chance | Found without the monitor resets, of 88 |
|---|---|---|---|---|---|
| New: with a memory of troubles | **112 (72%)** | 89 | **2.06** | 11% | 45 (51%) |
| Part of it: the memory alone | 106 (68%) | 86 | 1.43 | 9% | 39 (44%) |
| Part of it: all but the memory | 18 (12%) | 7 | 0.67 | 2.6% | 17 (19%) |
| The best so far (EXP-077) | 21 (13%) | 10 | 1.01 | 4.0% | 20 (23%) |
| The same, twice as many messages allowed | 29 (19%) | 12 | 1.85 | 6.8% | 27 (31%) |
| Today's alert | 55 (35%) | 15 | 9.36 | 26% | 42 (48%) |
| Simple limit, 100 standard deviations | 14 (9%) | 6 | 0.91 | 3.3% | 13 (15%) |

1. *Usable:* **FAIL.** 72% found, far above the 40% needed, but twice as many wrong messages as allowed. Without the monitor resets 51%, with the same wrong messages.
2. *Better than the best so far:* **FAIL**, only because of the wrong messages. 91 troubles more, 58 percentage points (interval 50 to 66); without the monitor resets 28 points (18 to 39).
3. *Better than a simple limit:* **PASS.** 63 points more (54 to 71); without the monitor resets 36 (25 to 48).

Against the alert of EXP-077 with more messages allowed the lead stays 53 points (44 to 62), without the resets 20 (10 to 31). So the gain comes from the memory, not from sending more.

**Looked at afterwards, not planned:**

| Kind of trouble | Number | New | EXP-077 | Today's alert |
|---|---|---|---|---|
| Reset of the radiation monitor | 72 | 70 | 2 | 15 |
| Imager | 29 | 15 | 3 | 9 |
| X-ray monitors | 14 | 9 | 3 | 8 |
| Spectrometer | 13 | 3 | 4 | 7 |
| All others | 28 | 15 | 9 | 16 |

- *It works where the same trouble returns.* After the first few, nearly every reset of the radiation monitor is told within a quarter of an hour. Troubles that came once or twice (battery regulators, star tracker, most of the spectrometer) gain nothing.
- *Most of the wrong messages are coincidences.* 60 of the 96 wrong messages of the memory rest on one or two signals. With about 6,000 status signals, a few do something rare during any trouble, by chance. Seen once in a trouble and on no other day was enough for a message. INTEGRAL has five times as many signals as RXTE and three times as many troubles a month as Suzaku or NICER, so there are more such coincidences than in practice.
- *A few were not wrong.* At least three of the messages counted as wrong are restarts of the radiation monitor that the team made on purpose (28 April, 27 June and 29 August 2006). They were not in the list; the count stays as it was fixed.
- *What would have helped.* If the memory sets its own level every week from its own wrong messages of the past year (0.2 a month allowed), the whole alert finds 97 (62%) with 0.98 wrong a month; on RXTE 24 with 0.84, NICER 34 with 0.83, Suzaku 39 with 0.68. This had been tried in practice and left out as no better. Chosen on the test itself, so it proves nothing. Without the monitor resets it finds 29 of 88 (33%), still below the mark.

**What it means:** a team's own notes are the strongest sign found so far for a live alert: five times as many troubles found as by the best alert before, on a spacecraft never opened before. What fails is the number of wrong messages, and with fixed numbers it cannot be known beforehand for a new spacecraft. The alert knows what it has seen before; a trouble of a new kind it finds no better than the alert of EXP-077.

**To beat:** 112 of 156 with 2.06 wrong messages a month (45 of 88 without the commonest trouble), and the mark of 40% with at most one, both with and without the commonest trouble, on a spacecraft not used yet. First to try: the memory sets its own level from its own wrong messages, and a single coincidence is no longer enough. INTEGRAL from 2003 to 2009 is used up for alerts.

---

## EXP-077: A live alert that also listens to status signals, tested on RXTE

**Date:** 2026-12-30
**Status:** COMPLETE: questions 1 and 2 FAIL, question 3 PASS. On 44 troubles of RXTE the new alert found 17 (39%) with 1.26 wrong messages a month, the alert of EXP-075 8 with 0.85. It is not in the product.
Plan, code, list of troubles and pass marks were pushed (1a475ab) before any reading of the test was looked at or scored; run once. A first start ran out of memory before anything was scored; the channels were then taken part by part, as in EXP-076, with the same rule.

**Why:** the alerts of EXP-075 and EXP-076 want several measured values to move together. A diverged position solution on NICER showed in one flag alone, and Suzaku's attitude computer gave an error number while its temperatures and voltages stayed as they were. Such status signals (on or off, mode, error number) had been left out by name.

**What is new** (`spacecraft/status_alerts.py`). The alert of EXP-075 on the measured values stays as it is. Beside it, every whole-number signal that has shown at most 12 values so far is watched for two things:
1. *A state appears* that the signal was in on few earlier days.
2. *A usual state is missing* for two hours of readings: a switch that stays off, or something that always moves and stops.

Each change is as rare as the share of earlier days with the same, or, if that is more common, the share of earlier days on which this signal did anything as rare. So a signal that often shows something new is quiet. All changes within an hour are added as squares; signals named after errors (ERR, FAIL, ABN, REJ and the like) are also looked at alone, because they drown among thousands of others. The levels set themselves every week from the past year as in EXP-075, with 1.0 message a month allowed for the measured values, 0.3 for states that appear and 0.2 for states that are missing. Nothing is learned from marks.

**Practice** (each mission gone through in order, as if live; troubles found, and wrong messages a month):

| | Troubles | EXP-075 | With status signals |
|---|---|---|---|
| Suzaku, 6,350 whole-number signals | 76 | 21, 0.70 | 27, 0.94 |
| NICER, 74 | 69 | 14, 0.47 | 19, 0.60 |

It helps on both. But more messages are sent too. On Suzaku the alert of EXP-075 alone finds as many (28 with 0.95) when it is allowed 1.5 messages a month; on NICER more boldness did not help (14 with 0.85, EXP-076). About 100 variants were tried on these two, so the numbers are optimistic. Tried and left out: how long an unusual state lasts, one rank for every part of the spacecraft, only signals with two or three values, and one common strength for values and states.

**Test data, new to this project:** RXTE, NASA's X-ray satellite, 1996 to January 2012. Housekeeping of its pointed observations in NASA's public archive (110,948 folders in the listing), 20 tables of each, chosen by the names of tables and columns: the five counters, both X-ray clusters, the event analysers, attitude electronics and modes, instrument power, temperatures, spacecraft power and transmitters; shortened to 15 minutes. Slews have folders of their own and are left out. One observation was opened to read the names of the columns, and a dozen to check that the shortening works; nothing was scored.

**Troubles:** what the team wrote in "XTE Big Events" and "RXTE Data Anomalies"; the lists are in the code (`spacecraft/rxte.py`):
- 44 times something on board stopped, went wrong or was upset: 14 times an X-ray cluster stopped rocking (12 of them from December 2005 to May 2006), 9 times one stayed idle, off or in the wrong mode, 5 safe holds, event analysers, counters that lost their propane, a transmitter, a memory card, star trackers.
- Neither right nor wrong: planned work, mistakes of people (commands, schedules, the ground), and data lost for a reason that is not given.
- Everything else counts as wrong. Also the breakdowns of the counters, about 13 a month, which switch a counter off for a short time by design: a message for each would be a nuisance.

The first 67 days are the history. A trouble without a reading at its time is left out for every rule.

**Compared with** the alert of EXP-075 alone; the same with more messages allowed, chosen on the test itself so that it has no more wrong messages than the new alert, which favours it; today's alert; and a limit in standard deviations chosen in the same way. Counted as in EXP-074 to EXP-076.

**Questions, run once:**
1. *Usable:* at least 40% of the troubles found, with at most one wrong message a month.
2. *Better than without status signals:* more troubles found than the alert of EXP-075, with a 95% interval above zero (troubles drawn at random), and at most one wrong message a month.
3. *Better than a simple limit:* the same, against the limit above.

Only if all three pass does it become a proposal for the product. If not, it stays out.

**What to expect:** the second change, a usual state that is missing, was partly chosen with the published list in mind (a cluster that stops rocking); no reading was used for it. Practice found 28% and 36%, so 40% is not to be expected with confidence.

**Result** (run once; 1,194 whole-number signals and 218 measured values, 8 March 1996 to 5 January 2012, 174 months of data; all 44 troubles have readings):

| | Found, of 44 | Within an hour | Wrong a month | Found by chance |
|---|---|---|---|---|
| With status signals | **17 (39%)** | 3 | 1.26 | 5.5% |
| Measured values alone (EXP-075) | 8 (18%) | 3 | 0.85 | 3.2% |
| Part of it: states that appear | 8 (18%) | 0 | 0.29 | 1.4% |
| Part of it: usual states that are missing | 4 (9%) | 0 | 0.18 | 1.3% |
| Today's alert | 10 (23%) | 3 | 1.31 | 4.7% |
| Simple limit, 30 standard deviations | 5 (11%) | 2 | 1.26 | 4.7% |

1. *Usable:* **FAIL**, on both halves and closely: 39% found where 40% were needed, 1.26 wrong messages a month where one was allowed.
2. *Better than without status signals:* **FAIL.** 9 troubles more, 20 percentage points (interval 9 to 32), a clear lead, but with more than one wrong message a month.
3. *Better than a simple limit:* **PASS.** 27 points more (16 to 41).

The stricter comparison: the alert of EXP-075 with more messages allowed still finds 8 at 1.35 wrong messages a month, and 12 at 2.58. So the gain comes from the status signals, not from sending more.

**Looked at afterwards, not planned:**

| Kind of trouble | Number | With status signals | Measured values alone | Today's alert |
|---|---|---|---|---|
| X-ray cluster stopped rocking | 14 | 6 | 0 | 4 |
| X-ray cluster idle, off or in the wrong mode | 9 | 1 | 0 | 0 |
| Safe hold | 5 | 4 | 4 | 2 |
| Others | 16 | 6 | 4 | 4 |

- *Status signals cost little.* They sent 0.44 of the 1.26 wrong messages a month and found 12 troubles by themselves. The measured values sent most of the wrong ones. The allowance was shared out wrongly: half as much for the measured values gives 16 found with 0.83 wrong a month, status signals alone with 1.0 and 0.5 allowed 18 (41%) with 0.88. Chosen on the test itself, so this proves nothing.
- *The trace was there more often than it was told.* In 12 of the 27 missed troubles an error flag of the X-ray clusters ("the last command did not work") was up. It had been up on one day in 10 to 50 before, too often for a message. Most of these are the same trouble coming back. A team that has seen it once would want to hear of it again.
- *Slow.* Half of the 17 took more than three hours. States that appear took 14 hours in the middle: for three of the clusters that stopped, the first sign was the restart by the team.
- *No trace in the tables used:* the event analysers (5 troubles, none found), star trackers (one quarter of an hour of readings in a day).

**What it means:** one status signal can be enough, and on a spacecraft never opened before it doubled what was found. This is the first change since EXP-075 that clearly found more troubles. It misses the mark by one trouble and by a quarter of a wrong message a month.

**To beat:** 17 of 44 with 1.26 wrong messages a month, and the mark of 40% with at most one, on a spacecraft not used yet. First to try: most of the allowance for the status signals, and an error flag that was up during a known trouble counts more when it comes back. RXTE is used up for alerts.

---

## EXP-076: A live alert that learns from the team's marks, tested on NICER

**Date:** 2026-12-29
**Status:** COMPLETE: questions 1 and 2 FAIL, question 3 PASS. On 69 troubles of NICER the learning alert found 15, the same alert without learning 14 and a simple limit 6. It is not in the product.
Plan, code, list of troubles and pass marks were pushed (6ea5239) before any reading of the test was looked at or scored; run once.

**Why:** the alert of EXP-075 found 21 of 76 troubles on Suzaku with 0.70 wrong messages a month. It treats every channel alike and never hears whether a message was right. A team knows. If it marks each message as right or wrong, and adds the troubles that were missed, the alert could learn what matters on that spacecraft.

**What is learned** (`spacecraft/self_learning.py`). The signs are those of EXP-075, unchanged. Marks are used from seven days after the end of a trouble, never earlier:
1. *The level.* Every week it is set to the lowest that would have sent at most 0.9 **wrong** messages a month in the past year, a little below the one that is allowed. Without marks, right messages count too, as in EXP-075.
2. *The weights.* Every four weeks a logistic regression is made anew around the unlearned sum: which channels, going up, going down or showing weak signs, came with troubles, and which came with everyday work. Examples of a trouble are the strongest hour of each marked trouble; all other hours that stood out are everyday work. With few marks the weights stay near zero and the alert stays as it was.
3. *The check.* The version with weights is used only while it has found more of the marked troubles than the version without, each at its own level on the whole past. Every version is kept, so a team can see what changed and go back.

**Practice** (every mission gone through in order, as if live; troubles found, and wrong messages a month):

| | Troubles | Without learning | Only the level learned | Learning |
|---|---|---|---|---|
| Suzaku | 76 | 21, 0.70 | 26, 0.82 | 26, 0.84 |
| ESA Mission 1 | 115 | 70, 0.23 | 89, 0.70 | 91, 0.73 |
| Kepler | 16 | 3, 0.59 | 4, 0.76 | 5, 0.82 |
| K2 | 9 | 4, 1.03 | 4, 0.95 | 4, 0.95 |
| TESS | 26 | 14, 0.79 | 14, 0.97 | 14, 0.97 |
| Together | 242 | 112 | 137 | 140 |

All five were used before and more than 100 variants were tried on them, so these numbers are optimistic.

**What practice already says:** almost all of the gain comes from the level. Marks let the alert be bolder, because right messages no longer use up the one message a month. The weights add little: 3 troubles of 242. Against the unlearned alert with a fixed level picked afterwards so that it sends as many wrong messages, learning only ties (with one wrong message a month allowed: Suzaku 26 and 26, ESA 92 and 91, Kepler 5 and 5, K2 4 and 4, TESS 15 and 15). So a pass of question 2 would mean that marks help to find the right boldness by itself, not that the alert knows the causes. This stricter comparison is reported with the result.

**Test data, new to this project:** NICER, NASA's X-ray telescope on the International Space Station, June 2017 to 2025. Housekeeping of all its observations in NASA's public archive (63,687 in the listing): voltages, currents and temperatures of the seven detector boxes and their 56 detectors, error counters, pointing errors, stars in view, whether the star tracker and GPS solutions are valid; about 485 channels, shortened to 15 minutes. Set points, states and counts of photons from the sky are left out by name. Files of two observations were opened to read the names of the columns and to check the shortening; nothing was scored. Its instruments stand on a station, not on a satellite of their own.

**Troubles:** what the team wrote in its public log ("NICER Significant Events", 1,284 entries). The lists are in the code (`spacecraft/nicer.py`):
- 70 unexpected troubles: 22 times a stuck star tracker, 17 times no GPS (mostly with a safe mode), 6 times a diverged position solution, detector boxes that went off, computer resets, motor trouble, a light leak, overheating. Only entries whose begin is given. Entries less than six hours apart are one; without an end, a trouble lasts a day.
- Neither right nor wrong, 6% of the time: planned work (folded away, switched off, detectors warmed up for repair, settings changed), mistakes of people, troubles of the station itself (power, attitude, leaks), 19 times when the log says only when a trouble was noticed (the two days before), and the time after July 2025, when motor and cooling had failed.
- Everything else counts as wrong, also routine work such as updates and look-aways.

The first 67 days with data are the history. A trouble without a reading at its time is left out for every rule.

**Compared with** the same alert without learning as it ran on Suzaku; the version that learns only the level; today's alert; and a limit in standard deviations whose level is chosen on the test itself, the one that finds most without more wrong messages than the learning alert, which favours the limit. A message counts from an hour before a trouble begins to six hours after its end or its first day.

**Questions, run once:**
1. *Usable:* at least 40% of the troubles found, with at most one wrong message a month.
2. *Better than without learning:* more troubles found, with a 95% interval above zero (troubles drawn at random), and at most one wrong message a month.
3. *Better than a simple limit:* the same, against the limit above.

Only if all three pass does learning become a proposal for the product. If not, it stays out.

**What to expect:** star tracker troubles left few traces on Suzaku (2 of 19 found) and are a third of the list here, so 40% is not to be expected with confidence.

**Result** (run once; 459 channels, 31 August 2017 to 4 July 2025, 93 months of data; 69 of the 70 troubles have readings and are judged):

| | Found, of 69 | Within an hour | Wrong a month | Found by chance |
|---|---|---|---|---|
| Learning | **15 (22%)** | 4 | 0.90 | 3.3% |
| Without learning | 14 (20%) | 3 | 0.47 | 2.0% |
| Only the level learned | 14 (20%) | 4 | 0.85 | 3.0% |
| Today's alert | 23 (33%) | 7 | 8.06 | 15.3% |
| Simple limit, 50 standard deviations | 6 (9%) | 1 | 0.63 | 1.8% |

1. *Usable:* **FAIL.** 22% found, 40% were needed. The wrong messages stayed below one a month.
2. *Better than without learning:* **FAIL.** One trouble more, 1 percentage point (interval 4 fewer to 7 more), with twice the wrong messages.
3. *Better than a simple limit:* **PASS.** 13 points more (4 to 22).

The stricter comparison: without learning, at a fixed level picked afterwards (1.50), also 15 are found, with 0.74 wrong messages a month. Learning brought nothing here.

**Looked at afterwards, not planned:**

| Kind of trouble | Number | Learning | Without learning | Today's alert |
|---|---|---|---|---|
| Star tracker stuck | 22 | 0 | 0 | 1 |
| No GPS | 17 | 2 | 1 | 6 |
| Detector box went off | 8 | 6 | 7 | 7 |
| Position solution diverged | 6 | 1 | 0 | 1 |
| Computer reset itself | 5 | 5 | 5 | 5 |
| Others | 11 | 1 | 1 | 3 |

- *What shook many channels at once was found, with or without learning:* 11 and 12 of the 13 detector boxes and computer resets.
- *A stuck star tracker leaves no trace in the readings used.* It stops storing pictures but goes on measuring. In all 22 cases each of the nine pointing channels looks like the three days before. No rule on these channels can find a third of the list.
- *A diverged position solution shows in one channel only.* The flag that says the GPS solution is good drops clearly in 5 of 8 cases (two of them together with a stuck star tracker). The rule asks for several channels, so one flag never reaches the level, and eight marks in eight years are too few to learn it from.
- *Being bolder did not help.* In practice more messages meant more troubles found, since many lay just below the level. Here 35 of the 54 missed troubles did not reach half of a level of 1.5, and only 6 came to 80% of it.
- 16 of the 84 wrong messages came within six hours of another entry in the log, 8 would by chance: spacecraft docking, turns of the station, a spacewalk to repair the instrument that should have been on the list of planned work. Whether the others were something real cannot be checked.

**What it means:** marks teach the alert how bold it may be, and it kept that promise on a new spacecraft (0.90 wrong messages a month). They do not make a trouble visible that the signs do not show, and a spacecraft has too few troubles, about nine a year here, to learn single channels from. The next gain must come from better signs, not from more learning: above all status flags that almost never change, where a single one should be enough.

**To beat:** 40% of the troubles with at most one wrong message a month. NICER is used up for alerts.

---

## EXP-075: Live alerts that count how far a spacecraft's channels jump, tested on Suzaku

**Date:** 2026-12-29
**Status:** COMPLETE: questions 1 and 2 FAIL, question 3 PASS. On 76 troubles of Suzaku the new rule found 21, today's alert 29 and a simple limit 10. It is not in the product.
Plan and code were pushed (acdb40b) before any reading of the test was looked at or scored; run once.

**Why:** In EXP-074 the new rule found 8 of 35 troubles, less than today's alert and less than a simple limit. The missed resets had moved 5 to 11 channels by 50 to 158 standard deviations at once, and the rule counted only how seldom something happens, not how far it goes.

**Test data, new to this project:** Suzaku, a Japanese X-ray satellite of JAXA with NASA, August 2005 to 2015. Housekeeping of all observations in NASA's public archive (3,055 in the listing): temperatures, voltages, currents, pressures, wheels, star tracker errors and stars in view, 467 channels, shortened to 15 minutes. Clocks, set points and states are left out by name. One observation was opened to read the names of its columns; no value was looked at.

**Troubles:** what the team wrote in its operation logs (www-xray.isas.jaxa.jp/suzaku/log: operation, xis, hxd), with their times. The lists are in the code (`spacecraft/jump_alerts.py`):
- 77 unexpected troubles on board: safe holds, star tracker failures, halted camera or detector computers, a stopped recorder, damaged or noisy detectors, low battery voltage. Entries on the same thing within six hours are one. An entry with only a date counts as the whole day.
- 178 times when the housekeeping gave a camera's temperature wrongly, mostly for one orbit. They are counted for themselves and do not enter the questions, because nothing on board stopped and they would outnumber the rest. A message then is not wrong.
- Neither right nor wrong: planned work, mistakes in the plan of an observation, solar flares, two unexpected modes the log leaves open, and five days whose housekeeping was not recorded properly.
- Left out: full recorders, troubles at the ground station, one bad contact and one failed playback. A message at such a time is wrong.
- The first 67 days with data are the history. A trouble without a reading at its time is left out for every rule.

**The rule.** Three signs, each as how seldom any earlier day of the same spacecraft reached it (minus the logarithm of the share of days):
1. *Far:* the mean logarithm of the distance of the six channels that jumped furthest within the last hour, in standard deviations from everything before. A jump counts only when it goes half as far again as anything that channel did in the three days before.
2. *Together:* the change of all channels over eight hours against how they usually move together (EXP-074).
3. *Weak signs:* the largest weighted sum of any channel (EXP-073).

The root of the sum of their squares is compared with one level. Every week the level is set anew from the past year alone: the lowest that would have sent at most one message a month. Before 60 days are there it is 1.5. After a message the sum must stay below the level for a day before the next one.

**Practice** (troubles found, and wrong messages a month for the whole spacecraft):

| | Troubles | New rule | Today's alert | Simple limit of EXP-074 |
|---|---|---|---|---|
| ESA Mission 1 | 115 | 70, 0.23 | 34, 0.25 | 26, 0.05 |
| Kepler | 16 | 3, 0.59 | 3, 1.18 | 3, 0.55 |
| K2 | 9 | 4, 0.98 | 1 | 0 |
| TESS | 26 | 14, 0.79 | 13 | 11 |

On TESS and K2 together today's alert sent 4.41 and the limit 0.83 wrong messages a month. All four sets were used before and about 550 variants were tried on them, so the numbers of the new rule are optimistic. Choosing the variant without the mission it is then counted on gives 58, 3, 3 and 12. The mean share found is 45% as chosen and 37% that way, so a pass at 40% is not to be expected with confidence. On Kepler the rule is weak.

**Rejected in practice:** adding today's alert as a fourth sign (no gain, 44.3% against 44.5%); one fixed level for all missions; the largest or the mean of the signs instead of squares; a silence of three days, because a rule that is always on sends few messages and the level then sinks to nothing.

**Compared with** today's alert, the rule of EXP-074 (for information), and a limit in standard deviations from the mean of the whole past. The level of the limit is chosen on the test itself, the one that finds most without more wrong messages than the new rule, which favours the limit. A message counts from an hour before a trouble begins to six hours after its end or its first day.

**Questions, run once:**
1. *Usable:* at least 40% of the troubles found, with at most one wrong message a month.
2. *Better than today's alert:* more troubles found, with a 95% interval above zero (troubles drawn at random), and no more wrong messages.
3. *Better than a simple limit:* the same, against the limit above.

Only if all three pass does the rule become a proposal for the product. If not, it stays out.

**Result** (run once; 465 channels, 17 October 2005 to 30 May 2015, 112 months of data; 76 of the 77 troubles have readings):

| | Found, of 76 | Within an hour | Wrong a month | Found by chance |
|---|---|---|---|---|
| New rule | **21 (28%)** | 5 | 0.70 | 3.4% |
| Today's alert | 29 (38%) | 15 | 4.79 | 20.0% |
| Simple limit, 50 standard deviations | 10 (13%) | 5 | 0.52 | 2.8% |
| Rule of EXP-074, for information | 26 (34%) | 6 | 1.06 | 4.7% |

1. *Usable:* **FAIL.** 28% found, 40% were needed. The wrong messages stayed below one a month.
2. *Better than today's alert:* **FAIL.** 11 percentage points fewer troubles (interval 21 fewer to 0), with one seventh of the wrong messages.
3. *Better than a simple limit:* **PASS.** 14 points more (7 to 22).

"Chance" is the share found when the same messages are moved by a random time. Of the 176 wrong camera temperatures with readings the new rule told 2, today's alert 101. In the middle the new rule spoke 7 hours after the begin of a trouble.

**Looked at afterwards, not planned:**
- What was found depends on the kind of trouble: 6 of 9 low battery voltages, but 2 of 19 star tracker failures, 2 of 12 angular momentum errors and 1 of 5 noisy detectors. Of the other 31, 10 were found. Today's alert found 4 of the 19 star tracker failures, the limit 2.
- In all 55 missed troubles the sum stayed below the level. 10 came to at least 80% of it, 26 not even to half.
- The self-set level was too careful here. It holds all messages, right ones too, to one a month. With 1.5 allowed instead of 1, the rule would have found 28 (37%) with 0.95 wrong ones a month, and with 2 it would have found 32 (42%) with 1.36. These numbers were chosen on the test and prove nothing.
- Whether a "wrong" message was something real that the logs do not mention cannot be checked.

**What it means:** the level that sets itself carried over: 0.70 wrong messages a month on a spacecraft it had never seen, where the fixed limits needed 50 standard deviations for that. The share found did not: 45% in practice, 37% when chosen without the mission it was counted on, 28% here.

**To beat:** 40% of the troubles with at most one wrong message a month. Suzaku is used up for alerts.

---

## EXP-074: Live alerts for a whole spacecraft, tested on two space telescopes not opened before

**Date:** 2026-12-28
**Status:** COMPLETE: all three questions FAIL. On 35 troubles of TESS and K2 the new rule found 8, today's alert 14 and a simple limit 11. It is not in the product.
Plan and code were pushed (24f2b80, 0f14667) before any reading of the test was scored; run once.

**Why:** EXP-073 beat today's alert (`channels.unusual`, DEC-051) on a river, but not a simple limit, and it was of no use where a sensor rests at one value and jumps. From here on the data are from spacecraft only.

**Data, new to this project (public domain, archive.stsci.edu):**

| | What | Channels | Used for |
|---|---|---|---|
| Kepler, 2009 to 2013 | pointing errors, wheel speeds, temperatures | 39 | practice |
| K2, the second mission of the same telescope, 2014 to 2018 | the same | about 39 | **test** |
| TESS, 2018 to 2026 | engineering data of the four cameras and their computers, star guiding | about 600 | **test** |

ESA Mission 1, used many times before, is the second practice set.

**Troubles:** what the mission teams wrote in their data release notes, for example a safe mode, a star tracker upset, a failed detector module or lost fine pointing, with the time they gave. The test ends with the last note of TESS, on 7 September 2026. All notes (121 of TESS, 65 of Kepler and K2) were searched by keyword and the lists written into the code before any telemetry of the test was looked at: 27 for TESS and 9 for K2.
With readings at that time, 26 and 9 are left. Left out, with the reason in the code: two full recorders after missed downlinks (nothing was wrong on board), one safe mode whose telemetry was given up, and everything in the first 67 days, which are the history. Planned work (engineering tests, shutdowns for an eclipse) is neither right nor wrong. Downlinks and momentum dumps are everyday work: a message then is wrong.

**Why troubles are missed and messages are wrong (practice):**
- Many wrong messages repeat one state: a heater that switches for weeks, a sensor that stays at a new level. On Kepler, at a level of 5, 36 of 84 wrong messages came from a channel that had already caused one in the two weeks before, and 14 others followed a gap in the data.
- The more channels there are, the more often a fixed level is reached somewhere by chance. TESS has about 600.
- Some troubles move every channel a little and none much. When detector module 3 failed in 2010, all temperatures sank together, and no channel alone was unusual.
- In a safe mode the archive often holds no telemetry at all. Then only the return of the data can show it, hours later. In a live link the silence itself would be told first (`watch` does that today); this test does not count it, for any rule.

**The rule (`spacecraft/space_alerts.py`), one message for the whole spacecraft when either is true:**
1. *One channel:* its sum of weak signs (EXP-073, weights unchanged) is at least 5 instead of 4, and the highest sum of all channels was that high on at most 5% of the days of the past year.
2. *All together:* the change of all channels over eight hours, whitened by how they moved together in the last 60 days, is as large as on at most one earlier day in 40.

A channel that has spoken stays quiet until it was calm for three days. Messages less than six hours apart are one. The same two rules hold for the alerts compared with. How far the readings of 15 minutes lay apart is a channel of its own.

**Practice.** The settings were chosen on these numbers after about 100 variants, and the weights were learned partly on ESA Mission 1, so they are optimistic. Troubles found, and wrong messages a month for the whole spacecraft:

| | Troubles | New rule | Today's alert | Simple limit, best level with no more wrong messages |
|---|---|---|---|---|
| Kepler 2009 to 2013 | 16 | 8, 0.98 | 3, 1.18 | 3, 0.55 |
| ESA Mission 1 | 115 | 53, 0.07 | 34, 0.25 | 26, 0.05 |

On Kepler most of them are found late, 13 hours after the begin in the middle, because the data stop in a safe mode.

**Rejected in practice:** the sum over all channels; the second or fourth highest channel; two samples in a row; one weighted sum of both halves; the common change over 15 minutes or two hours.

**Compared with:** today's alert and a limit in standard deviations from the mean of the whole past, on the same channels. The level of the limit is chosen on the test itself: the one that finds most without more wrong messages than the new rule. That favours the limit.

**A message counts** for a trouble from an hour before its begin to six hours after its end or its first day. A trouble with no reading at all in that time is left out for all rules.

**Questions, on TESS and K2 together, run once:**
1. *Better than today's alert:* more troubles found, with a 95% interval above zero (troubles drawn at random), and no more wrong messages.
2. *Better than a simple limit:* the same, against the limit above.
3. *Usable:* at least 40% of the troubles found, with at most one wrong message a month. This is the mark set after EXP-050.

Only if all three pass does the rule become a proposal for the product. If not, it stays out.

**Result** (run once; 35 troubles, 145 months of data; wrong messages a month for the whole spacecraft):

| | Found, of 35 | TESS, of 26 | K2, of 9 | Wrong a month | Found by chance |
|---|---|---|---|---|---|
| New rule | **8 (23%)** | 6 | 2 | 1.02 | 3.5% |
| Today's alert | 14 (40%) | 13 | 1 | 4.41 | 12.6% |
| Simple limit, 30 standard deviations | 11 (31%) | 11 | 0 | 0.83 | 2.5% |

1. *Better than today's alert:* **FAIL.** 17 points fewer found (95% interval 34 fewer to equal), with a quarter of the wrong messages.
2. *Better than a simple limit:* **FAIL.** 9 points fewer (29 fewer to 11 more).
3. *Usable:* **FAIL.** 23% instead of 40%, and 1.02 instead of at most 1.0 wrong messages a month.

No rule here is usable: today's alert finds 40%, but with 4.4 wrong messages a month. "Chance" is the share found when the same messages are moved by a random time.

**Looked at afterwards, not planned:**
- Seven of the eight troubles that the limit found and the new rule missed are resets of the instrument or a computer, or a safe mode, on TESS. In the six resets among them, 5 to 11 channels at once were 50 to 158 standard deviations away from their past. The sum of weak signs does not count how far a value goes, only how rare that is. It was 7.1 for the first of them and 3.5 to 4.8 for
  the next five, below the 5 that was needed; the likely reason is that a state seen before is no longer rare. The first was held back by the condition "that high on at most 5% of the days".
- The sum reached 5 on 11% of the days on TESS, against 3% on K2: with about 1,100 columns a fixed level is reached more often.
- The sign for all channels together found 3 of 35, with 0.25 wrong messages a month. In practice it found much more on ESA Mission 1.
- The two find different things: 5 of the 8 of the new rule were not found by the limit. 17 of the 35 were found by none of the three.
- Whether a "wrong" message was something real that the notes do not mention cannot be checked.

**What it means:** the lead in practice (8 against 3 on Kepler, 53 against 34 on ESA Mission 1) did not carry over to a new spacecraft. The size of a jump, in several channels at once, was the best sign of a reset on TESS, and the rule threw it away.

**To beat:** 40% of the troubles with at most one wrong message a month. TESS until Sector 107 and K2 are used up. TESS adds a sector about every month, with notes, so later sectors can be a new test.

---

## EXP-073: A live alert that adds up weak signs. Does it find more real sensor troubles than today's alert?

**Date:** 2026-12-28
**Status:** COMPLETE: questions 1 and 3 PASS, question 2 FAIL. On four years of a river the new rule found 11.0% of 1,114 marked troubles, today's alert 4.2% and a simple limit 6.6%, but the limit sent fewer wrong messages. At a weather station the new rule was of no use. It is not in the product.
Plan and code were pushed (9656699) before any reading was scored; run once.

**Why:** live alerts are the weakest part. On the seven sets of real data in the table below, today's alert (`channels.unusual`, DEC-051) sends a message for 3 to 17% of the troubles that people had marked, and for 25% on ESA Mission 1.

**Why troubles are missed and alerts are wrong (used data):** about two thirds of the missed troubles in the Logan River and the Cache la Poudre (44% in Red Butte Creek) show nothing in any of 11 signs that does not also happen by itself every 50 days or so. Most of the others jump, stop following the other channels, drift or stand still inside their usual range, where
today's alert cannot see them. Two thirds of its wrong messages on the Cache la Poudre come while several channels move together, so they are the river, not a sensor.

**The new rule (`spacecraft/weighted_signs.py`):** 15 signs per sample (jump, difference from what the other channels predict, difference from the same hour of the last seven days, drift, standing still and others), each as a rarity against the channel's own last 60 days and against all earlier days. A message is sent when their weighted sum
reaches 4, or when a value is more than 10 standard deviations from the mean of everything before. The weights come from the marks, by a logistic regression without negative weights. No reading from later is used.

**Practice, on data used before.** The weights for each place were learned from the other places only. The choice of signs, the threshold of 4 and the 10 standard deviations were made on the same data, after about 40 variants, so these numbers are optimistic. Troubles found, and wrong messages per sensor and year:

| | Troubles | New rule | Today's alert | Limit at 5 standard deviations |
|---|---|---|---|---|
| Logan River 2014 to 2020 | 2,354 | 13.7%, 0.65 | 4.4%, 0.64 | 11.0%, 0.83 |
| Cache la Poudre 2019 to 2022 | 2,439 | 6.1%, 0.23 | 2.7%, 0.69 | 7.5%, 0.19 |
| Cache la Poudre 2024 and 2025 | 699 | 5.9%, 0.36 | 3.9%, 0.66 | 4.1%, 0.33 |
| Red Butte Creek | 630 | 18.4%, 1.46 | 16.8%, 0.80 | 15.2%, 1.79 |
| Provo River | 227 | 22.0%, 1.26 | 15.4%, 1.06 | 18.1%, 1.34 |
| Oak Ridge weather towers | 839 | 11.9%, 5.61 | 4.8%, 2.32 | 12.4%, 6.37 |
| ESA Mission 1, a value every 15 minutes | 1,181 | 37.4%, 0.27 | 25.3%, 0.08 | 19.0%, 0.17 |

**Rejected in practice:** each sign alone (too many wrong messages); the last 60 days alone as memory (on ESA Mission 1 up to 25 times as many wrong messages as today's alert); a model of 150 decision trees (no better than the sum).

**Test data 1: five stations of the Logan River, Utah, 2021 to 2024** (hydroshare.org, resource 61a71043bc5240bea4baf3ec18872e9d), 30 sensors that technicians went through and marked, a value every 15 minutes. 2020 was used before and serves as history only. The same stations until 2020 are in the practice table, so for this test the
weights are learned without any data from the Logan River. Read so far: the marks and which readings are there. 1,114 troubles in 192 weeks; half of them last half an hour or less, 407 are on the turbidity sensors.

**Counting:** a trouble is found when a message comes from an hour before its begin to six hours after its end or its first day. A message is right when the same sensor has any mark within six hours. Alerts of one sensor at most 250 samples apart are one message, as in live mode. All three rules have the same history.

**Question 1, is it better than today's alert? Pass:** more troubles found, with a 95% interval above zero (whole weeks drawn), and at least as large a share of right messages.

**Question 2, is it better than a simple limit? Pass:** more troubles found than with a limit at 5 standard deviations, with a 95% interval above zero, and no more wrong messages.

**Question 3, can it be used? Pass:** at least half of the messages are right, and at most one wrong message per sensor and year.

**Test data 2, shown without a mark because it is small:** the weather station at Falling Creek Reservoir, Virginia, 2018 to 2025 (github.com/FLARE-forecast/FCRE-data), 13 sensors, with the log of the people who run it: 57 troubles in 21 weeks. Not every trouble is in the log.

**Limits known before:** a river again, and the same stations and team as in part of the practice. Technicians' marks also hold troubles that no reading shows. No spacecraft data are left that were not used before.

**Result, Logan River 2021 to 2024** (30 sensors, 119 sensor years):

| | New rule | Today's alert | Limit at 5 standard deviations |
|---|---|---|---|
| Troubles found, of 1,114 | **11.0%** | 4.2% | 6.6% |
| The same messages moved to other times (chance) | 0.4% | 0.3% | 0.3% |
| Messages | 295 | 186 | 201 |
| Right messages | 74% | 67% | 75% |
| Wrong messages per sensor and year | 0.64 | 0.52 | 0.43 |
| Found, one reading (391) | 9% | 1% | 5% |
| Found, up to 2 hours (529) | 10% | 2% | 5% |
| Found, up to a day (130) | 12% | 11% | 10% |
| Found, longer (64) | 34% | 27% | 23% |
| Median time from the begin to the message | 0 min | 30 min | 0 min |

- **Question 1: PASS.** 6.7 points more than today's alert, interval 5.0 to 8.5, and 74% of the messages are right instead of 67%.
- **Question 2: FAIL.** 4.4 points more than the limit, interval 2.7 to 6.1, but 0.64 wrong messages per sensor and year instead of 0.43. Both were asked for.
- **Question 3: PASS.** 74% right, 0.64 wrong messages per sensor and year.

**Result, weather station at Falling Creek Reservoir** (13 sensors, 97 sensor years, 57 troubles, no mark set): the new rule found 1 and sent 2.3 wrong messages per sensor and year; today's alert found the same 1 with 0.6, the limit found 4 with 3.8. 137 of the 227 wrong messages of the new rule are about the rain gauge, which means that it rained.

**Looked at afterwards, not planned:**

- With a threshold of 5 instead of 4 the new rule finds 8.6% with 0.28 wrong messages per sensor and year, 84% right: more found and fewer wrong than both others. These data are used up by now, so that is a sign, not a pass.
- By kind of sensor, found with the new rule against today's alert: water temperature 13 and 3 of 27, water level 19 and 2 of 119, pH 25 and 12 of 188, conductivity 25 and 13 of 212, oxygen 14 and 2 of 161, turbidity 26 and 15 of 407. On turbidity the simple limit has 29.

**What it means:** on river sensors a sum of signs learned at other places finds more than twice as many troubles as today's alert, and most of the gain is in troubles of up to two hours. Still, nine of ten marked troubles stay unseen. The rule does not carry over to every kind of place: a channel that is 0 nearly all the
time, like a rain gauge, is strange by nature whenever something happens.

**To beat:** 11.0% with at most 0.43 wrong messages per sensor and year, on a place that is not on the Logan River. To try first, on used data: a threshold of 5, and no alert for channels that rest at one value most of the time.

## EXP-072: Something about a sensor only looked odd to a person. Do three weak hints together help to name it?

**Date:** 2026-12-27
**Status:** COMPLETE: all three questions PASS. On 715 odd stretches at weather towers not used before the marked sensor is among the first three for 51% with the change, for 45% with version 0.4.0 and for at most 7% with a simple method (chance 4%).
Plan and code were pushed (9c1d1f0) before any reading was scored; run once.

**Why:** in EXP-071 the ranking had the right sensor among the first three for 71% of all short failures, but only for 42% of the 126 that a technician had marked as "suspicious values" without a clearer reason.

**What was found by looking at the 126 cases one by one (used before):** most are light sensors at sunrise with snow or frost on them, incoming heat radiation, and wind sensors that send 0 several times. The values are possible ones, so the channel hardly stands out. For 34% none of seven scores shows
anything that does not also happen in 1 of 100 ordinary stretches; those are found for 7%, the others for 60%. So a part of these marks cannot be found by any score tried here, and about two thirds is what can be hoped for.

**The change (`pilot/ranking.py`, `hints`; `spacecraft/unexplained.py`, `off_closest` and `repeats`):** in events of at most two hours three weaker hints are added to the score that the order goes by: half the channel's own score, half the score of a move of its difference to the three channels it usually goes along with most, and
the score of a value that is sent again and again. Only with at least 1,000 earlier stretches as long as the event. What is called unusual does not change, nor do longer events or live alerts.

**Practice, on data used before,** first three, about 45 combinations tried on the same cases, so these numbers are optimistic:

| | Cases | Version 0.4.0 | With the change |
|---|---|---|---|
| Logan weather stations (EXP-071), all | 572 | 71% | 77% |
| of these "suspicious" | 126 | 42% | 52% |
| Logan weather stations, one reading only | 200 | 88% | 92% |
| Red Butte Creek, half of the troubles | 302 | 67% | 74% |
| Provo River | 206 | 68% | 75% |
| Logan River | 242 | 76% | 78% |
| Cache la Poudre 2019 to 2022 | 425 | 53% | 57% |
| Cache la Poudre 2024 and 2025 | 93 | 48% | 49% |
| Lakes | 33 | 82% | 85% |
| Forest | 174 | 60% | 70% |
| Test plant HAI 22.04 and 23.05 | 109 | 91% | 91% |
| Greenhouse, shifted and stuck | 388 | 65% | 65% (too little history, unchanged) |
| Drones | 326 | 68% | 69% |
| ESA Mission 1 | 46 | 98% | 98% |

**Rejected:** the same without the condition on the history: better in the greenhouse (stuck 58% instead of 41%), but mechanical drone troubles fall from 88% to 56%. Comparing with the same hour of earlier days only: no better than with all earlier stretches.

**Data: six weather towers of the Oak Ridge Reservation, Tennessee, 2017 to 2022** (zenodo.org/records/15171289, CC BY 4.0), not used before: temperature, humidity, pressure, wind and its spread at 2 to 60 metres, light and rain, 97 sensors, a value every 15 minutes. An automatic rule had removed the plain outliers. It "missed a LOT",
so a researcher drew every sensor next to the others and wrote down by hand what looked wrong: jumps that the other towers do not have, values that repeat, "visual strangeness". No reason is given for a mark. That is as close to "suspicious" as was found. Absolute humidity is worked out from other sensors and left out.

**Not usable:** the Nevada climate network NevCAN (zenodo 15587084) has a mark for suspect values, but none is left in the published files. The six Logan River stations after 2020 have 5 short suspicious cases.

**The troubles:** as in EXP-071 (marks less than six hours apart are one trouble, a day without a mark before, up to three sensors of the tower, 15 sensors or more, past 120, 60 or 30 days), but a single reading counts too: 1 to 9 readings, at most two hours.

**Read so far:** the marks, the column names and which readings are there. 715 troubles can be used, on 42 sensors in 245 weeks, with 81 to 96 sensors to choose from; 554 are one reading, 161 two to nine. One light sensor has 212 of them and five pressure sensors 196, so the mean over sensors is given as well.

**What is compared:** the ranking with the change, versions 0.4.0, 0.3.0 and 0.2.0, and three simple methods, on the same troubles.

**Question 1, is it better than version 0.4.0? Pass:** among the first three more often, with a 95% interval above zero (whole weeks drawn).

**Question 2, is it better than simple methods? Pass:** more often than z of the mean, largest z and BARO, each with a 95% interval above zero.

**Question 3, is nothing lost against the older versions? Pass:** at least as often as version 0.3.0 and as version 0.2.0.

**Limits known before:** one person's marks, made by looking at the readings next to those of the other towers, which is also what the change looks at. The start is known. A jump of one reading is easier than most "suspicious" cases of EXP-071.

**Result,** first three:

| | Cases | With the change | 0.4.0 | 0.3.0 | 0.2.0 | z of the mean | Largest z | BARO | Chance |
|---|---|---|---|---|---|---|---|---|---|
| All | 715 | 51% | 45% | 43% | 40% | 7% | 7% | 6% | 4% |
| One reading | 554 | 51% | 47% | 45% | 37% | 5% | 5% | 4% | 4% |
| Two to nine readings | 161 | 50% | 38% | 36% | 48% | 12% | 12% | 14% | 4% |
| Every sensor counts the same | 42 sensors | 59% | 49% | 46% | 55% | 18% | 17% | 9% | 4% |

The marked sensor is first for 28%, with version 0.4.0 for 22%.

- **Question 1: PASS.** 5.7 points more than version 0.4.0, interval 3.1 to 8.3. 73 troubles are gained, 31 lost.
- **Question 2: PASS.** 44 to 45 points more than each simple method, lowest end of an interval 40.
- **Question 3: PASS.** 8 points more than version 0.3.0, 11 more than version 0.2.0.

**Looked at afterwards, not planned:**

- One day before the mark, in 143 of the troubles, the same sensor is among the first three for 13%, at the mark for 55%, chance 4%. So most of it is skill, but some sensors are named often.
- The gain does not hang on the light sensor with 212 troubles: without it 42% against 36%, interval 3 to 9 points.
- **Pressure sensors gain nothing:** 24% against 22% of 196, interval minus 4 to plus 7. All other sensors without that light sensor: 54% against 46% of 307.
- For troubles of two to nine readings the oldest order, version 0.2.0, is about as good (48%).

**What it means:** three weak hints together help where a reading only looks odd, at a place, with a person and in a climate not used before. About half of such marks are still missed. Practice had promised 6 points for all short failures, and the test gave 6. The 10 points on "suspicious" marks alone are from practice; the test has no reason per mark, so it cannot confirm them.

**Checked again before version 0.5.0,** on data used before, with the released code called as a team calls it (first three):

| | Cases | Version 0.4.0 | Version 0.5.0 |
|---|---|---|---|
| ESA Mission 1, all labelled anomalies | 118 | 114 | 114 |
| ESA Mission 2, all labelled anomalies | 31 | 28 | 29 |
| Test plant HAI 22.04 | 58 | 56 | 57 |
| Weather and river stations (EXP-071) | 572 | 71% | 77% |
| Forest, up to two hours (EXP-067) | 174 | 61% | 70% |

The hints were chosen with the last two sets, so their gains are optimistic. The drone set cannot be ranked this way: its flights last for minutes, and `pilot rank` asks for days of history. The weather towers above were run with the released order already.

In events of more than two hours the order is the same, channel by channel, in all 78 ESA anomalies and all 453 river troubles of EXP-070. In short events the first three are other ones for 54 of 71 ESA anomalies, but only one result changes, for the better.

**To beat:** 51% here is used up; on another place more than this order has on the same cases, and pressure sensors above 24%.

## EXP-071: A sensor fails for minutes or an hour or two. Does its own score help to name it?

**Date:** 2026-12-27
**Status:** COMPLETE: question 1 FAIL, questions 2 and 3 PASS. The change is not used. On 572 real sensor failures of at most two hours at stations not used before the failed sensor is among the first three for 72% with the change and for 71% with version 0.4.0, too close to call. This is the largest test
of short real failures so far, and version 0.4.0 does well as it is: the best simple method has 42%, chance is 7%. Plan and code were pushed (bbd8e7c) before any reading was scored; run once.

**Why:** in troubles of up to two hours the versions since 0.3.0 were no better than before in the forest of EXP-067: 61% of 174, version 0.3.0 62%.

**What was found, on data used before:** since EXP-059 the order goes by what the other channels do not explain, and a channel's own score is dropped. That was right for drones and test plants, where many parts react to one cause. For single sensors that fail for a few samples the own score alone, the order of version 0.2.0, is
often better: 77% against 60% in the forest, 91% against 82% in the lakes. In the Logan River it is worse, 70% against 76%.

**The change (`pilot/ranking.py`, `shown`, in commit bbd8e7c only):** in events of at most two hours the order goes by the mean of the two scores. The scores for a steady difference (EXP-062) and for standing still (EXP-063) can still be larger, as before. What is called unusual does not change, nor do longer events or live alerts.

**Practice, on data used before,** first three, about 30 combinations tried, so these numbers are optimistic. Real troubles are all those of at most two hours from the first to the last marked reading, so the numbers differ from those of the earlier tests:

| | Cases | Own score alone (0.2.0) | Version 0.4.0 | With the change |
|---|---|---|---|---|
| Logan River, real | 242 | 70% | 76% | 77% |
| Cache la Poudre 2019 to 2022, real | 425 | 56% | 53% | 58% |
| Cache la Poudre 2024 and 2025, real | 93 | 40% | 48% | 48% |
| Lakes, real | 33 | 91% | 82% | 88% |
| Forest, real | 174 | 77% | 60% | 69% |
| Test plant HAI 22.04 | 58 | 84% | 90% | 95% |
| Test plant HAI 23.05 | 51 | 84% | 92% | 92% |
| Greenhouse, shifted | 194 | 72% | 88% | 90% |
| Greenhouse, stuck | 194 | 0% | 41% | 41% |
| Drones, position | 175 | 43% | 59% | 62% |
| Drones, GPS | 40 | 82% | 82% | 78% |
| Drones, mechanical | 41 | 32% | 88% | 80% |
| Drones, altitude | 70 | 54% | 71% | 74% |
| ESA Mission 1 | 46 | 98% | 98% | 98% |

It loses 2 GPS and 3 mechanical cases of the drones. **Rejected:** the sum of the own score and the largest of the other three. It is better on real sensor failures (79, 59, 51, 91 and 75%), but finds stuck sensors for 12% instead of 41% and mechanical drone troubles for 59% instead of 88%.

**The data first planned cannot be used.** Soil sensors in German grassland (zenodo 24777775): the marks were set by automatic rules for jumps and noise. A test on them would show agreement with a rule, not with a person. Only the marks and the authors' code were read.

**Data: the Logan River Observatory, Utah** (hydroshare.org, resource def147fa06de4c67810586d45337b413, CC BY 4.0): four weather stations in the mountains and at a golf course (snow depth, soil temperature and moisture at five depths, wind, radiation, pressure, rain) and the smaller river, spring and canal stations. A value every 15 minutes since 2014.
None of them was used before; the six river stations of EXP-063 belong to the same observatory and are left out. Technicians went through each sensor's record and gave a reason for every value they took out.

**The troubles:** marks "sensor malfunction", "suspicious values" and "linear interpolation" (bad values replaced by a straight line), from 2 to 9 readings, at most two hours, with the raw values there. Marks less than six hours apart are one trouble, and a day without a mark on that sensor must come before. If up to three sensors of the station are
marked in it, any of them is right (one soil probe measures temperature and moisture); with more it is the station and not a sensor: not used. The past is 120, 60 or 30 days. Values worked out from other sensors are left out. At least 15 sensors to choose from. Ice, snow, maintenance and power failures are not counted as failures, and sensors under such a mark are left out.

**Read so far:** the marks, the column names and which readings are there. 572 troubles can be used, on 76 sensors in 328 weeks: 521 at weather stations, 51 at water stations; half have more than 86 sensors to choose from. Reasons: 421 straight line, 126 suspicious, 25 malfunction. In 328 of them two or three sensors are marked together.

**What is compared:** the ranking with the change, versions 0.4.0, 0.3.0 and 0.2.0, and three simple methods, on the same troubles.

**Question 1, is it better than version 0.4.0? Pass:** among the first three more often, with a 95% interval above zero (whole weeks drawn).

**Question 2, is it better than simple methods? Pass:** more often than z of the mean, largest z and BARO, each with a 95% interval above zero.

**Question 3, is nothing lost against the older versions? Pass:** at least as often as version 0.3.0 and as version 0.2.0.

**Limits known before:** the same observatory and technicians as one of the practice sets, though other stations and mostly other kinds of sensors. The start of the trouble is known. A straight line also replaces values that were only a little odd. The marks were set by looking at the readings.

**Result,** first three:

| | Troubles | With the change | Version 0.4.0 | Version 0.3.0 | Version 0.2.0 | Largest z | z of the mean | BARO | Chance |
|---|---|---|---|---|---|---|---|---|---|
| All | 572 | **72%** | **71%** | 71% | 66% | 42% | 26% | 17% | 7% |
| Weather stations | 521 | 71% | 69% | 70% | 64% | 41% | 25% | 14% | 7% |
| River, spring and canal stations | 51 | 86% | 85% | 85% | 88% | 55% | 33% | 43% | 9% |
| Up to one hour | 391 | 73% | 72% | 71% | 68% | 40% | 30% | 16% | 7% |
| Longer | 181 | 70% | 68% | 72% | 62% | 47% | 18% | 17% | 7% |
| Replaced by a straight line | 421 | 81% | 80% | 82% | 79% | 49% | 30% | 19% | 7% |
| Suspicious values | 126 | 42% | 42% | 34% | 22% | 19% | 15% | 6% | 8% |
| Sensor malfunction | 25 | 68% | 68% | 72% | 68% | 36% | 20% | 24% | 7% |
| First trouble of each sensor | 76 | 67% | 66% | 67% | 59% | 38% | 24% | 17% | 7% |

The failed sensor is the first one for 55% with the change, 52% with version 0.4.0.

- **Question 1, FAIL:** the lead over version 0.4.0 is 1.5 points (minus 0.6 to plus 3.6). 21 troubles gained, 13 lost.
- **Question 2, PASS:** the lead over the largest z-score is 30 points (26 to 35), over the z-score of the mean 46, over BARO 56.
- **Question 3, PASS:** 72% against 71% (0.3.0) and 66% (0.2.0).

**Why the gain did not carry over:** the change brings back a channel's own score. In the forest that score alone beat version 0.4.0 by 17 points. Here it is 5 points behind (66% against 71%), as it was in the Logan River. The forest gave the largest gain of the practice and did not stand for other places. A likely reason, not tested: sun and wind move many weather
sensors at once, and there it helps to take out what the others explain.

**Looked at afterwards, not in the plan:** does version 0.4.0 name sensors that always look odd? For every fifth trouble it was also asked about an equally long stretch one day before. There the same sensor is among the first three for 11%, against 70% in the trouble itself (113 cases, chance 7%). So nearly all of the result comes from the trouble.
Where only one sensor is right (244 troubles) version 0.4.0 has 62%, chance 5%.

**Where it is weak:** values that a technician only found suspicious, 42%, and among the kinds with at least 15 troubles light (PAR) 26%, incoming long-wave radiation 37%, wind direction 37% and wind speed 39%.

**Limits:** the same observatory as one of the practice sets. None of this is a satellite. The marks were set by looking at the readings.

**To beat next:** 71% of short real failures, 62% where only one sensor is right, 42% on suspicious values, at another place. The short troubles of these stations are now used up.

## EXP-070: Can ChronoScope say when its answer can be trusted?

**Date:** 2026-12-26
**Status:** FAIL on both questions. Run once.

**Why:** the failed sensor is among the first three for 36% to 76% of real sensor failures, depending on the place. A team cannot see which of its answers belong to the good part. A label that is right nine times out of ten would say when to act on an answer and when to look further.

**The label (`spacecraft/sure_answers.py`),** set on 2,842 answers about real sensor failures used before (EXP-063 to EXP-067: Logan River, three lakes, Cache la Poudre in 2019 to 2022 and in 2024 and 2025, the forest Hohes Holz), all ranked again with version 0.4.0:

- **Sure:** the first score is at least twice the fourth, and at least one of three simple methods (z of the mean, largest z, BARO) has the same channel among its first three.
- **Likely:** the first score is at least one and a half times the fourth.
- **Not sure:** everything else. In an event of at most two hours also when the first score is below 2.

**Practice, on data used before.** About 60 rules and 10 fitted formulas were compared, so these numbers are optimistic. "Right" means that the failed sensor is among the first three:

| | Answers | All right | Sure: right | Sure: how often | Likely: right | Not sure: right |
|---|---|---|---|---|---|---|
| Forest | 907 | 60% | 96% | 12% | 72% | 45% |
| Logan River | 376 | 76% | 96% | 19% | 82% | 62% |
| Cache la Poudre 2019 to 2022 | 748 | 57% | 90% | 15% | 63% | 44% |
| Cache la Poudre 2024, 2025 | 764 | 37% | 91% | 6% | 53% | 27% |
| Lakes | 47 | 74% | 3 of 4 | 9% | 9 of 10 | 70% |
| Together | 2,842 | 56% | 93% | 12% | 67% | 41% |

A first form of the rule, in which a simple method had to have the same channel in front, was made without 2024 and 2025 and had 31 of 35 there. The form above was then chosen with all five sets. Fitted formulas with up to eleven numbers were not better at a place they had not seen. At 106 ordinary moments of the river the label was "sure" for 8%.

**Test data: the iUTAH GAMUT network, Utah,** two rivers and their weather stations, 2013 to 2023: Red Butte Creek (University of Utah) and Provo River (hydroshare.org, CC BY 4.0). Water, air, radiation, snow and soil sensors, raw readings every 15 minutes. The published version that technicians checked has a code for what was wrong.
Only these codes are taken from it. These rivers and stations were not used before. The Logan River set of EXP-063 belongs to the same project, but to another river and team.

**The troubles:** stretches of at least an hour marked as sensor malfunction, sediment, ice, suspicious or wrong calibration. Marks less than six hours apart are one trouble, and a day without a mark must come before. No other sensor of the same station may come under a mark within a day, so that one sensor is the answer. The past is the last 120, 60 or 30 days,
the longest in which the sensor sent at least 80%. Of a trouble longer than two weeks the first two weeks are looked at. Other sensors under a mark, a power failure or snow at the time are left out, and so are values worked out from another sensor.

**Read so far:** the codes, and which readings are there. 483 troubles can be used: 402 at Red Butte Creek (66 sensors, half of the troubles longer than 26 hours) and 81 at Provo River (19 sensors, 14 hours); 27 last up to two hours. Half the time there are more than 113 and 104 sensors to choose from, so chance is about 3%. That the code runs, and how long it takes, was tried on five ordinary moments three days before a trouble; no order and no label was printed.

**Question 1, is a sure answer right? Pass (both):** the failed sensor is among the first three for at least 90% of the sure answers, and there are at least 25 of them.

**Question 2, is it sure often enough to be of use? Pass:** for at least one answer in ten. In practice it was one in seventeen with about as many sensors, so this may well fail.

**Also reported, without a mark:** the 95% interval (whole weeks drawn), likely and not sure, how often the first one is right, each river, short and long troubles, the first trouble of each sensor, how often it is "sure" at ordinary moments, and how often the simple methods are right on as many answers, chosen by their own lead.

**Result.** The failed sensor is among the first three:

| | Answers | All right | Sure: right | Sure: how often | Likely: right | Not sure: right |
|---|---|---|---|---|---|---|
| All | 483 | 51% | **77%** (24 of 31) | **6%** | 66% (127) | 42% (325) |
| Red Butte Creek | 402 | 49% | 17 of 22 | 5% | 63% | 42% |
| Provo River | 81 | 59% | 7 of 9 | 11% | 78% | 44% |
| Up to 2 hours | 27 | 30% | none | 0% | 1 of 3 | 29% |
| 2 hours to 2 days | 262 | 58% | 17 of 21 | 8% | 66% | 49% |
| Longer than 2 days | 194 | 45% | 7 of 10 | 5% | 69% | 38% |
| Weather and soil | 85 | 45% | 4 of 5 | 6% | 54% | 37% |
| First trouble of each sensor | 85 | 61% | 4 of 4 | 5% | 77% | 51% |

- **Question 1, FAIL:** 77% is below 90% (95% interval 61 to 91%). There are 31 sure answers, 25 were needed. The first sensor of a sure answer is the failed one for 65%.
- **Question 2, FAIL:** one answer in sixteen is sure, one in ten was needed.
- As many answers, chosen by the largest lead of a simple method: z of the mean 74%, BARO 58%, largest z 45%. So the rule is hardly better than the lead of a plain z-score.
- At ordinary moments "sure" is rare: 2% of 483, likely 22%, not sure 76%.

**What holds:** the order of the labels. With a lead of at least 1.5 (sure and likely together, a third of all answers) 68% are right, without it 42%. That is a hint on how closely to look, not a promise.

Counted afterwards for the hint in the report: in events of more than two hours 107 of 155 (69%, interval 61 to 76%) with a clear lead and 131 of 301 (44%, 38 to 49%) without.

**Corrected on 2026-12-27, before version 0.5.0:** all 483 troubles were ranked again with the code of that version. The order of all 453 events of more than two hours is exactly the same. But the count above was too wide: it also held 73 events in which no channel is marked unusual, where the report shows no such note, and 3 events of two hours, which are short ones.
Over the 380 answers that do show it, 90 of 128 are right with a clear lead (70%, interval 62 to 78%) and 109 of 252 without (43%, 37 to 49%). The report now gives these numbers; its words, about 2 in 3 and about 2 in 5, stay. Without the note 39 of 73 are right.

**What does not hold:** "when it is sure, it is right nine times out of ten." It must not be said to anyone. The 93% of practice came from picking the best of about 60 rules on the same data.

**The seven sure answers that were wrong:** another sensor was in front each time, in two cases one at the same station. The marks do not say whether something was wrong there too, so they count as wrong.

**The same idea for live alerts, practice only.** The optional alert of live mode (DEC-051) was replayed on data used before, the Cache la Poudre in 2019 to 2022 and in 2024 and 2025 and the Logan River in 2014 to 2020. 1,711 of its alerts could be judged. An alert counts as right when technicians marked the same sensor between six hours before and a day after it.
Of all alerts 18% are right. When the ranking at that moment has the alerting sensor in front with the label "sure", 17 of 30 are right; sure or likely, 56 of 92. Of 240 rules with other limits only two reached 90% on at least 20 alerts, with 22 and 23 of them, nearly all at one river. The best rule with at least 60 alerts had 67%. So no new data were spent on a test.
Storms and floods move natural sensors beyond everything seen before, and that is not a failure.

**How it was run:** the plan was pushed as EXP-068 and renumbered afterwards, since that number was taken by other work. The first start, with four workers, was stopped by the computer after two minutes because the memory was full, before it gave any number. It was started again with two workers and the same code.

**To beat next:** 77% right among 6% of the answers, or 68% among a third, at another place. These data are now used up.

## EXP-067: A different place and a different kind of sensor. Does the ranking still name the one that failed?

**Date:** 2026-12-26
**Status:** COMPLETE: all three questions PASS. On 907 failures of soil sensors in a German forest, marked by hand, the failed sensor is among the first three for 60% and first for 40%. Version 0.3.0 has 42%, the best simple method 42%, chance is 7%. Beyond two days it is 57%.
Plan and code were pushed (6538bc2) before any reading was scored; run once.

**Why:** the last improvements (EXP-062 to EXP-066) were found and tested on water sensors, the last two on one river. Whether they help anywhere else is open.

**Data: soil moisture in the deciduous forest Hohes Holz, Germany,** 2014 to 2025 (doi 10.5281/zenodo.17531749, CC BY 4.0). 24 boxes with 6 or 7 sensors each at different depths, 148 in all, raw readings every 10 to 15 minutes (every minute in four boxes). Every reading has five marks.
One of them was set by hand: fine, minor or critical. The others come from automatic rules or say that data are missing; they are not used.

**What is tested:** `pilot rank` as it is on the main branch (c407ca5), called the way a team calls it, with nothing changed for these data. Next to it version 0.3.0, the last release, on the same troubles.

**The troubles:** every stretch marked by hand, at least half of it critical. Marks less than six hours apart are one trouble, and a day without a mark must come before. Where four or more sensors of a box come under a mark within a day it is the box and not a sensor: not used. The past is the last 120, 60 or
30 days, the longest in which the sensor sent in at least 80% of the hours. Of a trouble longer than two weeks the first two weeks are looked at. Other sensors under a mark at the time are left out. At least 15 sensors must be there.

**Read so far:** the marks and which readings are there. 907 troubles can be used, on 124 sensors in 251 weeks: 174 of up to two hours, 564 longer than two days. Half the time there are more than 52 sensors to choose from, so chance is about 6%. That the code runs, and how long it takes, was tried on seven
ordinary moments three days before a trouble; no ranking was printed.

**Question 1, does it name the sensor? Pass (both):** among the first three for more than 36% (the result of EXP-066); and more often than with every simple method (z of the mean, largest z, BARO), with 95% intervals above zero (whole weeks drawn).

**Question 2, is it better than version 0.3.0? Pass:** more often, with a 95% interval above zero.

**Question 3, troubles longer than two days. Pass:** among the first three for more than 26% (the result of EXP-066).

**Limits known before:** the marks do not say what was wrong with the sensor, and whoever set them looked at the readings, so troubles that nobody could see are missing. All sensors measure the same quantity.

**Result,** first three:

| | Troubles | Now | Version 0.3.0 | Largest z | z of the mean | BARO | Chance |
|---|---|---|---|---|---|---|---|
| All | 907 | **60%** | **42%** | 36% | 22% | 42% | 7% |
| Up to 2 hours | 174 | 61% | 62% | 28% | 20% | 44% | 7% |
| 2 hours to 2 days | 169 | 73% | 47% | 40% | 22% | 36% | 8% |
| Longer than 2 days | 564 | 57% | 34% | 37% | 23% | 43% | 7% |
| First trouble of each sensor | 124 | 68% | 58% | 54% | 42% | 37% | 5% |

The failed sensor is the first one for 40%; with version 0.3.0 for 24%, with BARO for 24%.

- **Question 1, PASS:** 60% is above 36%. The lead over BARO is 19 points (13 to 24), over the largest z-score 24 (19 to 30), over the z-score of the mean 38 (33 to 43).
- **Question 2, PASS:** the lead over version 0.3.0 is 19 points (14 to 23).
- **Question 3, PASS:** 57% beyond two days is above 26%.

**Looked at afterwards, not in the plan:** does it name a sensor that always looks odd? For every fourth trouble the ranking was also asked about a stretch of at most 12 hours that ends 12 hours before the mark. There the same sensor is among the first three for 3%, against 56% in the trouble itself (227 cases, chance 7%). So the
result comes from the trouble. With every sensor counted once the ranking has 65%, version 0.3.0 47%, BARO 38%. It holds with few and with many sensors to choose from (56 to 71%).

**What helped and what did not:** all of the gain is in troubles of more than two hours (EXP-065, EXP-066). In those of up to two hours the repairs for steady and stuck sensors (EXP-062, EXP-063) changed nothing here, 61% against 62%.

**How it was run:** the run of version 0.3.0 was stopped by the computer because both ran side by side and the memory was full. It was started again alone with the same code; neither result had been looked at.

**Why it may be easier than the river:** the sensors measure the same quantity, so the others say more about what one of them should show, and the marks here are mostly for failures that can be seen in the readings.

**Limits:** what was wrong with a sensor is not written down. The marks were set by looking at the readings, so this shows that the ranking agrees with a person who looked, not that it finds hidden failures. The start of the trouble was known.

**To beat next:** 60% of all, 57% beyond two days and 61% up to two hours, at another place. These data are now used up.

## EXP-066: Sensor troubles of more than two days. Does it help to compare with the day before?

**Date:** 2026-12-26
**Status:** COMPLETE: question 1 FAIL, question 2 PASS, question 3 FAIL. On 720 troubles of the same river in 2024 and 2025 the marked sensor is among the first three for 36% (26% beyond two days); 52% and 35% were needed. The repair is better than the order before it, 36% against 28% on the same
troubles, and than every simple method (at most 24%); chance is 4%. On turbidity BARO is still ahead, 35% against 28%. Plan and code were pushed (e152883) before any reading was scored; run once.

**Why:** EXP-065 had the right sensor among the first three for 52% of the troubles of more than two hours, but only for 35% beyond two days, and for 40% of the turbidity sensors, where BARO has 49%.

**What was found:** the restlessness of a sensor was compared with months in which storms and calm days are mixed. A turbidity sensor that becomes restless on a calm day has been that restless before, in every storm.

**The repair (`spacecraft/calm_before.py`):** for every two hours of the trouble, how many times larger is the mean step from sample to sample than on the day before the trouble began? How rare was such a multiple in the past? The mean of these rarities takes the place of
the old restlessness in the sum of EXP-065 and counts three times. The other three parts stay as they are.

**Practice, on data used before,** first three, about 200 combinations looked at, so these numbers are optimistic:

| | Cases | Order of EXP-065 | With the repair |
|---|---|---|---|
| Cache la Poudre 2019 to 2022, all | 549 | 52% | 61% |
| of these longer than two days | 63 | 35% | 49% |
| of these turbidity (BARO 49%) | 141 | 40% | 58% |
| Logan River, longer than two hours | 232 | 66% | 78% |
| Lakes, longer than two hours | 23 | 70% | 83% |
| ESA Mission 1, longer than two hours | 68 | 64 of 68 | 64 of 68 |

Stronger versions, up to 63% on the first line, were dropped: they lost up to six anomalies of ESA Mission 1.

**It depends on the start time.** On a quarter of the troubles of 2019 to 2022: with the start noted 2 hours too early 51% against 47%, 6 hours too early 51% against 43%, but 2 hours too late 47% against 49%, because the day before then already holds a part of the trouble.

**Data:** the river of EXP-065, years 2024 and 2025, same rules for what is a trouble and what can be used.

**Read so far:** the marks and which values are there. 720 troubles can be used (244 and 476), on 113 sensors in 62 weeks. **This is a harder test than the last one:** half of the troubles are longer than 56 hours (5.75 before), and there are about 82 sensors to choose from
at a time instead of 25, so chance is about 4% instead of 13%.

**Question 1, is it better than the last result? Pass (all):** among the first three for more than 52% of all troubles; for more than 35% of those longer than two days; and more often than with every simple method (z of the mean, largest z, BARO), with 95% intervals above zero (whole weeks drawn).

**Question 2, is the repair better on the same troubles? Pass:** more often than with the order of EXP-065, with a 95% interval above zero.

**Question 3, turbidity. Pass:** more often than with BARO.

**Limits known before:** the same river and team as in EXP-065, so a pass does not show that it works elsewhere.

**Result,** first three:

| | Troubles | With the repair | Order of EXP-065 | Order of EXP-012 | First two hours only | Largest z | z of the mean | BARO | Chance |
|---|---|---|---|---|---|---|---|---|---|
| All | 720 | **36%** | **28%** | 19% | 20% | 21% | 10% | 24% | 4% |
| Up to 8 hours | 139 | 51% | 43% | 32% | 37% | 24% | 12% | 24% | 4% |
| 8 hours to 2 days | 200 | 44% | 36% | 20% | 25% | 20% | 10% | 32% | 4% |
| Longer than 2 days | 381 | 26% | 18% | 13% | 11% | 20% | 9% | 20% | 4% |
| Turbidity | 239 | 28% | 17% | 14% | 10% | 26% | 8% | 35% | 4% |
| Values that must not be used | 147 | 72% | 67% | 40% | 51% | 45% | 28% | 46% | 4% |
| Values to be used with care | 573 | 27% | 18% | 13% | 12% | 15% | 6% | 18% | 4% |
| First trouble of each sensor and year | 152 | 48% | 44% | 29% | 39% | 24% | 20% | 21% | 4% |

The marked sensor is the first one for 24%; with the order of EXP-065 for 16%.

- **Question 1, FAIL:** 36% and 26% are below 52% and 35%. The third part holds: the lead over BARO is 12 points (7 to 17), over the largest z-score 15 (11 to 20), over the z-score of the mean 26 (21 to 30).
- **Question 2, PASS:** the lead over the order of EXP-065 is 8 points (5 to 11), about the same in every length (8, 8 and 8 points). In practice it had been 9.
- **Question 3, FAIL:** 28% against 35%, a lead of minus 6 points (minus 13 to 0).

**Why the numbers are lower than in EXP-065:** the order of EXP-065 itself falls from 52% to 28%, so it is the test that is harder. Troubles beyond two days are 53% of all instead of 11%, and there are about 82 sensors to choose from instead of 25. Even with the same mix of lengths as in EXP-065
the repair would have about 47%. The marks were set as numbers from the easier test; the fair comparison is the one on the same troubles.

**By sensor,** with the repair against the order of EXP-065: pH 58% and 50% (52), ORP 54% and 42% (26), chlorophyll 45% and 39% (127; BARO 62%), conductivity 41% and 39% (61), oxygen 40% and 31% (48), turbidity 28% and 17% (239), dissolved organic matter 25% and 17% (151; new, BARO 2%). Depth has 45% and
55% but only 11 troubles, temperature 80% and 80% with 5.

**When it works and when not:** values so bad that they must not be used are found for 72%. Values that a technician would still use with care are found for 27%: there the error is small. It needs the start time: noted too late, the gain is gone.

**In the product:** `pilot rank` orders events longer than two hours this way (DEC-064). The built-in form was run on used data: a quarter of the troubles of 2019 to 2022 58% (133), Logan River 78% (116), lakes 83% (23).

**Limits:** BARO is ahead on the two optical sensors turbidity and chlorophyll. Part of that is not skill: EXP-064 showed that it puts turbidity sensors first at ordinary moments too. This was not measured again here.

**To beat next:** 36% of all, 26% beyond two days and BARO's 35% on turbidity, with about 80 sensors to choose from, on another river or plant. 2024 and 2025 are now used up.

## EXP-065: A sensor is in trouble for hours or days. Does the ranking name it?

**Date:** 2026-12-26
**Status:** COMPLETE: question 1 PASS, question 2 PASS. On 549 real troubles of more than two hours in a river not used before, the marked sensor is among the first three for 52%; the order before the repair has 45%, the best simple method 28%, chance is 13%.
Troubles of more than two days stay weak: 35%. Plan and code were pushed (c9fe2be) before any reading was scored; run once.

**Why:** on troubles noted for longer than two hours EXP-064 had the right sensor among the first three for 35% only, against 82% for shorter ones.

**What was found first:** that 35% was not what `pilot rank` does. EXP-063 and EXP-064 scored the first two hours of a long trouble with the order for short events. `pilot rank` orders events longer than two hours by the method of EXP-012, over the first 24 hours. Measured
on the same river and lakes, with the whole length of the trouble known, that order has the right sensor among the first three for 54% (232 river troubles) and 48% (23 lake notes). Why it misses the rest: it asks only for one large jump or one new extreme. A dirty
sensor shows neither: it becomes restless, or its level moves away from the others, and it does so for days.

**The repair (`spacecraft/long_troubles.py`):** a sum of four rarities, each compared with the channel's own past: the order in use (first day), the order for short events on the first two hours, how much the channel moves from sample to sample over the whole trouble, and how
far its mean has moved from an equally long stretch just before, after everything is taken out that the other channels show at the same moment.

**Practice, on data used before,** first three, about 200 combinations of nine parts looked at, so these numbers are optimistic:

| | Cases | Order now | With the repair | First two hours only | Largest z | z of the mean | BARO |
|---|---|---|---|---|---|---|---|
| River (EXP-063), all years, longer than two hours | 232 | 54% | 66% | 57% | 35% | 27% | 45% |
| Lakes (EXP-064), at most three sensors, longer than two hours | 23 | 48% | 70% | 52% | 52% | 39% | 35% |

ESA Mission 1, all 68 anomalies longer than two hours (both halves, used before): 64 with the repair, 63 with the order now. Nothing is lost there. EXP-051 to EXP-053 (wind farms, all failed) were not run again: their data give 10-minute averages.

**Data: Cache la Poudre River, Colorado** (CSU ROSS High-Frequency Water Quality Sensor Dataset, doi 10.4211/hs.63ede02dd7da44a5a3040fd9ad14ab15, CC BY 4.0). Depth, temperature, conductivity, oxygen, pH, ORP, turbidity, chlorophyll and dissolved organic matter, a value
every 15 minutes, as the sensors sent it (`value_raw`). Technicians looked at every value by hand and wrote down what was wrong with it. The test is on 2019 to 2022, 5 to 7 stations, 50 sensors. 2024 and 2025 (16 stations) stay unopened for the next test.

**The troubles:** every mark longer than two hours that says drift, malfunction, fouling, wiper, wrong calibration, oxygen noise or air pressure fault and is not "pass". Marks less than six hours apart are one trouble, and a day without a mark must come before. Not used: marks
that concern the whole instrument (buried, out of the water, frozen, not in use) and marks that say only that something looks odd (suspect data, slope violation). The past is the last 120, 60 or 30 days, the longest in which the sensor sent at least 80%. Of a trouble longer than two weeks the first
two weeks are looked at. Other sensors under a mark at the time are left out.

**Read so far:** the marks and which values are there. 549 troubles can be used, on 46 sensors in 101 weeks, half of them longer than 5.75 hours and a tenth longer than 57 hours, about 25 sensors at a time.

**Question 1, does it name the sensor? Pass (both):** among the first three for at least half; and more often than with every simple method (z of the mean, largest z, BARO), with 95% intervals above zero (whole weeks drawn).

**Question 2, is the repair better? Pass:** more often than with the order now, with a 95% interval above zero.

**Also reported, without a mark:** by length, by kind of sensor, values that must not be used against values to be used with care, and only the first trouble of each sensor and year, since the same sensor can fail again for the same reason.

**Result:**

| | Troubles | With the repair | Order now | First two hours only | Largest z | z of the mean | BARO | Chance |
|---|---|---|---|---|---|---|---|---|
| First three | 549 | **52%** | **45%** | 49% | 28% | 16% | 26% | 13% |
| Up to 8 hours | 358 | 53% | 49% | 52% | 27% | 15% | 25% | 12% |
| 8 hours to 2 days | 128 | 59% | 45% | 52% | 30% | 20% | 27% | 13% |
| Longer than 2 days | 63 | 35% | 24% | 32% | 29% | 19% | 32% | 14% |
| Values that must not be used | 153 | 64% | 58% | 59% | 30% | 22% | 29% | 13% |
| Values to be used with care | 396 | 48% | 40% | 46% | 27% | 14% | 25% | 13% |
| First trouble of each sensor and year | 98 | 58% | 39% | 54% | 32% | 18% | 29% | 12% |

The marked sensor is the first one for 32%; with the order now for 25%.

- **Question 1, PASS:** 52% is above one half. The lead over the largest z-score is 25 points (20 to 30), over BARO 26 (21 to 31), over the z-score of the mean 36 (31 to 42).
- **Question 2, PASS:** the lead over the order now is 7 points (4 to 11). In practice it had been 12 and 22: as always, part of that was luck.
- **Not shown:** that the whole event beats the order for short events on its first two hours. That lead is 3 points (minus 1 to plus 7). It was not a question of the plan.

**By sensor,** with the repair against the order now: temperature 83% and 76% (29), oxygen 68% and 55% (60), conductivity 61% and 49% (74), chlorophyll 57% and 61% (28), depth 53% and 47% (74), ORP 49% and 38% (74), pH 43% and 33% (69), turbidity 40% and 38% (141).

**When it works and when not:** best where the values were so bad that they must not be used, and in troubles of 8 hours to 2 days, where there is most to see after the first hours. Worst on slow fouling of more than two days, which starts with nothing to see and ends
as a small drift, and on turbidity, where storms in the past make a dirty sensor look ordinary; there BARO has 49%.

**In the product:** `pilot rank` orders events longer than two hours by this sum. After the test the built-in form was run on half of these river troubles (268): 51% against 44%; on the lakes 70% against 48%. What is called unusual does not change.

**Limits:** one river and one team; the same 46 sensors fail again and again. The end of the trouble was known. "To be used with care" can be a small error that hardly shows.

**To beat next:** 52% on 2024 and 2025 of the same river (16 stations, more than 100 sensors, not opened), 35% on troubles longer than two days, and turbidity 40%.

## EXP-064: Real sensors fail in three lakes. Does the ranking name the right one?

**Date:** 2026-12-26
**Status:** COMPLETE: question 1 PASS, question 2 FAIL. The sensor that its keepers wrote down is among the first three for 66% of 50 real failures; chance is 7%, the best simple method 48%. The repair is not shown to be better: the order already in use has 64%.
It is not used. Plan and code were pushed (11685f9) before any reading was scored; run once.

**Why:** EXP-063's second question failed. On 201 real sensor failures the right sensor was among the first three for 57%, and BARO was better at single spikes (93% against 66%).

**What was found:** a jump is compared with every earlier stretch of the channel. One storm in the past is enough to make it ordinary: a turbidity sensor that goes from 1 to 11 on a quiet day has done that before, in the rain. Many of the small water level faults have
the same cause. Part of BARO's lead was not skill: at ordinary moments it also puts a turbidity sensor first for 37%, twice its share.

**The repair (`out_of_calm` in `spacecraft/unexplained.py`):** how far does the channel go from its last value before the event, counted in its usual step of the 100 samples before? That number is compared with the same number for every earlier stretch as long as the event.
The order goes by three quarters of the larger and one quarter of the smaller of this score and the order of EXP-059; the scores for a steady difference (EXP-062) and for standing still (EXP-063) can still be larger. The level at which a channel is called unusual does not change.

**Practice, on data used before,** first three, about 45 variants tried, so these numbers are optimistic:

| | Cases | Order now | With the repair |
|---|---|---|---|
| River (EXP-063), real failures, all years | 376 | 62% | 70% |
| of these turbidity | 168 | 68% | 80% |
| of these water level | 80 | 41% | 51% |
| of these pH | 42 | 79% | 69% |
| Greenhouse EDEN ISS, mean of four kinds | 388 | 77% | 76% |
| Test plants HAI, mean of two | 109 | 91% | 93% |
| Simulated drones | 60 | 83% | 83% |
| Real drones, mean of four kinds | 326 | 74% | 74% |
| Solar wind, quiet day, mean of four kinds | 336 | 73% | 72% |
| Solar wind, stormy day, mean of four kinds | 336 | 62% | 67% |

Two groups lose about one point, and inside the groups shifted sensors in the greenhouse (90% to 84%) and pH lose more. Rejected: this score alone (river 76%, but 25 to 48% on most other data).

**Data: three drinking water reservoirs in Virginia** (Falling Creek, Beaverdam, Carvins Cove; github.com/FLARE-forecast: FCRE-data, BVRE-data, CCRE-data; published with the Environmental Data Initiative as edi.271, edi.725, edi.1069). Temperature, oxygen, conductivity,
chlorophyll, algae pigment, dissolved organic matter, turbidity and pressure at many depths, 79 sensors, a value every 10 minutes since 2018. The files are what the loggers sent, before any correction.

**The failures:** the people who run the sensors keep maintenance logs: from when to when, which sensor, what was wrong. Used is every note that takes values out, calls them questionable or missing (flags 2, 4, 5, 7), names at most three sensors, begins at least a day after
the last one on that sensor, and whose sensor sent values. Short notes are widened to an hour, of longer ones the first two hours are looked at. The 60 days before are the past. Values worked out from another one (saturation, salts) follow their sensor. All three lakes are side by
side. Sensors under any note at the time are left out. Batteries, clocks and wipers are not sensors.

**Read so far:** the logs, the column names, and which values are there. 50 failures can be used, about 62 sensors at a time. 18 notes on a whole instrument are counted by themselves, without a mark: there any of about ten sensors is right.

**Question 1, does ChronoScope name the sensor? Pass (both):** the named sensor is among the first three for at least 64%, the best on troubles nobody staged (EXP-059); and more often than with every simple method (z of the mean, largest z, BARO), with 95% intervals above zero (whole weeks drawn).

**Question 2, is the repair better? Pass:** more often than with the order now, with a 95% interval above zero. With 50 failures this needs a clear gain.

**Result, about 58 sensors at a time:**

| | With the repair | Order now | z of the mean | Largest z | BARO | Chance |
|---|---|---|---|---|---|---|
| First three, 50 failures | **66%** | **64%** | 36% | 48% | 26% | 7% |
| First | 52% | 50% | 26% | 30% | 14% | 2% |
| Noted for up to 2 hours (33) | 82% | 82% | 45% | 61% | 30% | 8% |
| Noted for longer (17) | 35% | 29% | 18% | 24% | 18% | 6% |
| Whole instrument (18, no mark) | 50% | 61% | 33% | 50% | 61% | 33% |

- **Question 1, PASS:** 66% is above 64%. The lead over the largest z-score is 18 points (4 to 33), over the z-score of the mean 30 (14 to 46), over BARO 40 (24 to 56).
- **Question 2, FAIL:** the lead over the order now is 2 points (minus 6 to plus 11). On whole instruments the repair is behind. The gain of the practice did not carry over: the practice river has many turbidity storms, and most of its gain came from them.

**What it says about `pilot rank` as it is:** the order in use was a side count here, not the question. Its 64% (32 of 50) is the first good result on real sensor failures that people wrote down, after 57% in the river.

**Short troubles and long ones:** a note of up to two hours is right for 82%. Of a longer note only the first two hours are looked at, and there it is 35%. Many of the long notes begin at midnight or describe fouling and spikes that come and go for days, so the first
two hours may hold nothing unusual.

**Limits:** 50 failures are few; one more or less is 2 points. The mark was passed by one failure. The lakes are near each other and run by one team.

**To beat next:** 64% with the order now, above all on troubles that last for days (35%), and whole instruments (61%). The weather station log of the same team (about 50 notes) was read but its data were not opened.

## EXP-063: A real sensor fails by itself, often by standing still. Does the ranking name it?

**Date:** 2026-12-26
**Status:** COMPLETE: question 1 PASS, question 2 FAIL. A stuck sensor is among the first three for 75% instead of 17% (freezes put into real data). On 201 real failures the failed sensor is among the first three for 57%, with and without the repair;
64% were needed. Plan and code were pushed (f199ddd, f209c23) before any result from 2017 on; run once.

**Why:** EXP-062 left one weak kind: a stuck sensor is among the first three for 37% only. And every test of a wrong sensor so far used faults that were put in.

**What was found:** to every score so far a value that does not change is an ordinary value. A stuck sensor was named only when the others predicted a clear movement.

**The repair (`stillness` in `spacecraft/unexplained.py`):** a third look at each channel. The longest run of equal samples in the event is compared with every earlier stretch as long as the event. A channel that often stands still has many such stretches and gets
nothing. The run must be at least half the event and 3 samples. Three looks: it has to be three times as rare, and at least 1.3 after that. The channel's score is the largest of the three. EXP-043's alarm for frozen sensors failed; this is an easier question,
because the trouble is already known and only the sensor is asked for.

**Practice, on data used before,** first three, five allowances tried:

| | Cases | Order now | With the repair |
|---|---|---|---|
| Greenhouse EDEN ISS, stuck | 97 | 38% | 46% |
| Solar wind, quiet day, stuck | 84 | 2% | 35% |
| Solar wind, stormy day, stuck | 84 | 13% | 69% |
| All other kinds there, two test plants, real and simulated drones | 1,290 | | the same in every group |
| Greenhouse, ordinary moments with a flag | 150 | 3.3% | 3.3% |

A smaller allowance finds more stuck sensors (EDEN ISS 57% without any) but loses one case of 51 in a test plant. The form that loses nothing was kept. "The largest of the three" uses the repair of EXP-062 as it was shipped.

**Data: real failures with the failed sensor known.** Logan River Observatory (github.com/AmberSJones/pyhydroqc, BSD 3-Clause; Jones et al. 2022, doi 10.1016/j.envsoft.2022.105364): six stations along a river in Utah, six sensors each (temperature,
conductance, pH, oxygen, turbidity, water level), a value every 15 minutes from 2014 to 2020. Technicians went through every record with their field notes and marked what is wrong, per sensor. The meaning of their codes is not in the files.

**The troubles:** every mark of at least an hour on one sensor of its station only, whose values arrived, and that begins at least a day after the last mark on that sensor. Its first two hours are the event, the 60 days before are its past. All six stations are
side by side, about 34 channels. Channels that are marked or silent at the time are left out.

**One rule was added after the first start.** That start stopped with an error before it gave any result: at one of the drawn ordinary moments no station was sending, as in most of 2020. Cases and ordinary moments now need at least 15 channels, also because
with three channels the first three are always right. Only the number of sending channels was looked at for this. The method and the pass marks are unchanged.

**Freezes put in:** few of the troubles are a sensor that stands still for two hours (6 of 175 in practice). So every sensor also keeps its last value for two hours, five times, at ordinary moments of the same data. That is weaker proof.

**Parts:** 2014 to 2016 for practice, 2017 to 2020 for the test. From the test years only the column names, the number of rows and the technicians' codes were counted.

| 2014 to 2016, first three | Cases | With the repair | Order now | z of the mean | Largest z | BARO | Chance |
|---|---|---|---|---|---|---|---|
| Real troubles | 175 | 67% | 67% | 29% | 35% | 49% | 10% |
| of these stuck for two hours | 6 | 67% | 50% | 50% | 50% | 0% | 11% |
| Freezes put in | 135 | 75% | 20% | 10% | 7% | 0% | 11% |

**Question 1, stuck sensors. Pass (all), on the freezes put in:** among the first three more often than 37% (EXP-062); more often than with the order now, and than with every simple method, with 95% intervals above zero (whole weeks drawn).

**Question 2, real failures. Pass (all), on the troubles:** among the first three for at least 64%, the best on troubles nobody staged (EXP-059); the interval of the difference to the order now stays above minus 2 points; more often than with every simple
method, with 95% intervals above zero; and at most 2 points more ordinary moments get a flag.

Also reported, no pass mark: the real stuck ones, and whether the troubles reach the 73% of EXP-062.

**Result, 2017 to 2020, about 35 channels at a time:**

| First three | Cases | With the repair | Order now | z of the mean | Largest z | BARO | Chance |
|---|---|---|---|---|---|---|---|
| Freezes put in | 175 | **75%** | 17% | 8% | 6% | 0% | 9% |
| Real troubles | 201 | **57%** | 57% | 31% | 38% | 48% | 9% |
| of these stuck for two hours | 4 | 3 of 4 | 2 of 4 | 1 of 4 | 1 of 4 | 0 of 4 | 8% |

The right sensor comes first for 64% of the freezes (order now 7%) and 40% of the real troubles (order now 40%, BARO 40%).

- **Question 1, PASS:** 75% against 37% before; lead over the order now 58 points (51 to 64), over the best simple method 67 (60 to 73).
- **Question 2, FAIL:** 57% is below 64%, and the lead over BARO, 10 points, has an interval from 0 to 20 that just touches zero. The other two marks hold: the difference to the order now is 0 points (minus 1 to plus 2), and no ordinary moment
  got a flag, before or after (294 moments). The 73% of EXP-062 is not reached either.

**Why question 2 failed (looked at afterwards):** what counts is whether the failure shows. Where the sensor makes a jump of at least three times its usual step the right one is among the first three for 86% of 90, otherwise for 34% of 111. 44 of those 111
are small marks on the water level, most of them at one station. BARO finds single spikes in turbidity (93% of 87, here 66%) and almost nothing else. The repair neither caused nor cured this.

**Why pH does not gain:** frozen pH sensors are found for 7%. A healthy pH sensor there shows the same value for two hours in 11% of all stretches (rounded values), the others in at most 1.5%. A sensor that often rests cannot be caught by resting.

**What it does not show:** only 4 real failures were a full two-hour standstill, so the proof for stuck sensors is from freezes that were put in. The marks themselves are not perfect; the authors of the data say that it is often unclear why one point was
marked and the next was not.

**Found while building it in:** a sensor that sends nothing in the middle of an event keeps its last value in the table and seemed to stand still. `pilot rank` therefore gives no such score to a channel with a hole in the event. The test data had no such holes.

**To beat next:** 57% on real failures of sensors, above all the small ones, and 93% on single spikes, where BARO is better.

## EXP-062: A sensor that is wrong but steady. Does the ranking name it?

**Date:** 2026-12-26
**Status:** COMPLETE: PASS, both questions. The broken sensor is among the first three for 73%, with the order now 70%. A small gain, 3 points (1 to 5). Plan and code were pushed (fab758d) before any fault was put into the test months; run once.

**Why:** the practice of EXP-061 showed a weak spot. When one of three instruments that measure the same thing shows a shifted or slowly drifting value, the order of short events names the right spacecraft for 81% and 39% on a quiet day, a simple
two-against-one vote for 94% and 75%.

**What was found:** the order (EXP-059) predicts each channel from the others and from its own past. A value that is wrong but steady is new to it for one sample. After that the channel's own past explains it. A slow drift is never new.

**The repair (`levels` in `spacecraft/unexplained.py`):** a second look at each channel, from the other channels at the same moment only. The mean difference over half the event is compared with every earlier stretch as long as the event.
- It counts only where the others explain at least 90% of the channel. Otherwise a difference says nothing about the sensor.
- It has to be twice as rare as the first score to win, since there are now two looks, and at least 1.3 after that.
- The spread is measured by the median, so that a stormy past does not hide a small shift.
- The channel's score is the larger of the two.

**Practice, on data used before,** first three, about 60 variants tried, so these numbers are optimistic:

| | Cases | Order now | With the repair |
|---|---|---|---|
| Solar wind, quiet day | 336 | 60% | 65% |
| Solar wind, stormy day | 336 | 44% | 48% |
| Real drones (EXP-059), four kinds counted the same | 326 | 67% | 74% |
| of these GPS | 40 | 80% | 80% |
| Simulated drones (EXP-060) | 60 | 80% | 83% |
| Test plant HAI 22.04 | 58 | 93% | 90% |
| Test plant HAI 23.05 | 51 | 92% | 92% |

Without the 90% rule the solar wind gets 74% and 54%, but GPS falls to about 55% and the plant loses more. The careful form was kept.

**The planned test set cannot be used.** WDSEventDB (zenodo 17547955), a real water system with 7 sensor failures, does not say which sensor failed, neither in its files nor in its description. Its column names, labels and first rows without trouble were read, no event.

**Test data, once:** EDEN ISS 2020 (zenodo 11485183, CC BY 4.0, German Aerospace Center): a greenhouse for long space missions, run in Antarctica. 97 sensors (temperatures, humidity, light, pressures, tanks, valves), a value every 5 minutes for a year. Many
measure nearly the same: 38 lamp temperatures, two or three for most air and tank values.

**The faults:** every sensor is broken for two hours in four ways (shifted, drifting away, stuck, noisy), twice each, at random moments from July to December: 776 faults. Size: one standard deviation of the sensor in the 60 days before, which are also its past.
Everything else stays as recorded.

**Read so far:** March to June, as practice for the size of the faults only. The method was not changed after it. The file was loaded as a whole, but no value or result after June was printed.

| March to June, 388 faults, first three | With the repair | Order now | Before 0.3.0 | z of the mean | Largest z | BARO |
|---|---|---|---|---|---|---|
| Size 1 | 73% | 70% | 52% | 9% | 21% | 12% |
| Size 0.5 | 67% | 65% | 43% | 4% | 7% | 6% |

**Question 1, does the ranking carry over? Pass:** the broken sensor is among the first three for at least 64%, the best result on real machines so far (EXP-059). In practice the order now passes this too, so it says nothing about the repair.

**Question 2, is the repair worth having? Pass (all):**
1. more often in the first three than with the order now, with a 95% interval above zero (whole days drawn);
2. more often than with each simple method (z of the mean, largest z, BARO), the same way;
3. at 200 ordinary moments, a channel is called unusual at most 5 points more often than now.

**Said in advance:**
- The gain in practice is small, 3 points, and all from drifting and stuck sensors.
- The faults are staged. Staged faults are easier than real ones (EXP-058).
- EXP-061 keeps the method written down there and is not touched by this.
- The greenhouse may have had real sensor failures in 2020. They are not marked and count against every method.

**FREEZE RECORD, 2026-12-26:** `src/chronoscope/spacecraft/wrong_sensor.py`, `src/chronoscope/spacecraft/unexplained.py`; the command is `python -m src.chronoscope.spacecraft.wrong_sensor --root edeniss2020 --part test --json exp062.json`.

### Result, run once

776 faults, none left out.

| First three | With the repair | Order now | Before 0.3.0 | z of the mean | Largest z | BARO |
|---|---|---|---|---|---|---|
| Shifted | 88% | **91%** | 71% | 20% | 21% | 10% |
| Drifting away | **74%** | 66% | 53% | 8% | 13% | 6% |
| Stuck | **37%** | 30% | 0% | 7% | 3% | 0% |
| Noisy | 93% | 94% | 95% | 4% | 65% | 31% |
| **All** | **73%** | 70% | 55% | 10% | 25% | 12% |
| First channel, all | 59% | 56% | 44% | 4% | 11% | 6% |

| Lead of the repair, first three | Points (95%) |
|---|---|
| Order now | 3 (1 to 5) |
| z of the mean | 64 (60 to 67) |
| Largest z | 48 (44 to 52) |
| BARO | 62 (58 to 65) |

- **Question 1: PASS.** 73%, 64% were needed. The order now would have passed too.
- **Question 2: PASS.** All three marks. At 200 ordinary moments a channel is called unusual in 3.5%, now 3%.

**What it means:** the repair does what it was made for, on drifting and stuck sensors, and costs a little on shifted ones. Most of the 73% was there before it. The simple methods fail because a wrong value of one standard deviation lies inside the usual
range, and only the other sensors show that it is wrong.

**What affects it:** how many sensors measure nearly the same. Lamp temperatures (38 of them) reach 86%, tanks and pipes 62%. A sensor that is alone cannot be checked this way.

**What to beat:** 73% on these faults, and 64% on troubles that nobody staged. Not shown: real sensor failures with a known sensor. The gain on real drones (67% to 74%) is on used data.

---

## EXP-061: Three spacecraft measure the same solar wind. Which one is wrong?

**Date:** 2026-12-26
**Status:** COMPLETE: FAIL, both questions. The broken channel is among the first three for 43%, 64% were needed; the right spacecraft comes first for 49%, as with a simple vote of two against one. Plan and code were pushed (068bc71) on
2026-12-26, before any of the test days happened; run once on 2027-01-01. Nothing in the product changes.

**Why:** the best results so far come from recordings of machines. This is a live source, about 5 minutes old, and the first in which the same thing is measured three times, so a wrong channel can be told from a real change: a real change
reaches all three.

**Data:** NOAA's real-time solar wind (services.swpc.noaa.gov/json/rtsw, public): SOLAR1, ACE and IMAP, seven quantities each (magnetic field and its three parts, speed, density, temperature), 21 channels, one value a minute. NOAA keeps the last 24
hours only. `scripts/solar_wind_feed.py` saves them to the branch `solar-wind-data`, by itself every few hours (`.github/workflows/solar-wind.yml`). Recorded without a longer hole from 2026-12-25 04:46 UTC, and one earlier day.

**Test days:** 2026-12-29 06:00 to 2027-01-01 06:00 UTC, so that every event has at least four days before it, which is what `pilot rank` asks for. If all three spacecraft send at fewer than 40 of the drawn moments, the end moves by whole days until there are 40.

**Part A, faults put into the new data (decides).** One channel is broken for 30 minutes: shifted, drifting away, stuck at its last value, or noisy, 5 times the usual distance between the spacecraft. 3 spacecraft, 7 quantities, 4 kinds, four times each: 336 faults at
random moments at which all three send. Everything else in the data stays as NOAA sent it. Scored as `pilot rank` does it, with the data up to the end of the 30 minutes.

**Part B, real disagreements (counted, no pass mark).** One spacecraft's middle value over 30 minutes is at least 5 usual distances away, and at least 3 times as far as the other two are from each other. Nobody knows here who is right, only who is alone.

**Compared with:** the order used up to version 0.2.0, z of the mean, largest z, and the vote: how far each spacecraft is from the mean of the other two, in its own usual distances. The vote is made for this one question and is told which channels measure the
same thing. ChronoScope is not told. Chance: 1 of 3 for the spacecraft, 14% for the channel among the first three. Side count: the new order without the repair of EXP-060.

**Question 1, does it carry over to this source? Pass (both):**
1. the broken channel is among the first three for at least 64%, the best result on real machines so far (EXP-059);
2. the first channel belongs to the broken spacecraft more often than with either z-score, with 95% intervals above zero (whole 6-hour blocks drawn).

**Question 2, is it better than the rule made for this? Pass:** the first channel belongs to the broken spacecraft more often than with the vote, with a 95% interval above zero.

**Practice, on 23 and 25 December (2 days, at most 2 days of past), faults of size 5:**

| | ChronoScope | Up to 0.2.0 | z of the mean | Largest z | Vote |
|---|---|---|---|---|---|
| 25 December, a quiet day: right spacecraft first | 60% | 61% | 36% | 53% | 60% |
| Broken channel among the first three | 58% | 60% | 24% | 37% | 60% |
| 23 December, a stormy day: right spacecraft first | 51% | 45% | 38% | 47% | 40% |
| Broken channel among the first three | 40% | 40% | 20% | 31% | 37% |

By kind on the quiet day, right spacecraft first, ChronoScope and the vote: noise 98% and 42%, shift 68% and 88%, drift 49% and 79%, stuck 25% and 33%. At size 10 ChronoScope has 71%, at size 2 46%.

**Said in advance:**
- On this practice both questions would have failed. More history should help, since a rare event needs many ordinary ones to compare with; how much is not known.
- A value that is stuck for half an hour while the wind is steady cannot be seen by anybody.
- The faults are staged. Staged faults are easier than real ones (EXP-058).
- The three are not at the same place. ACE saw the wind of 23 December about 10 minutes after SOLAR1, and all 10 real disagreements of the practice days are ACE's. So a disagreement in part B can be the wind and not the instrument.
- ACE's density hardly follows that of the other two (correlation 0.1). That is in the past as well, so it does not count as a fault.
- IMAP is silent for about 6 hours a day, and none of the drawn moments lie there.
- NOAA may correct values later. The last value seen counts.

**What follows:** nothing in the product changes with this test. It says what the next improvement has to beat.

**FREEZE RECORD, 2026-12-26:** `src/chronoscope/spacecraft/solar_wind.py`; the command is `python -m src.chronoscope.spacecraft.solar_wind --feed feed.csv --since 2026-12-29T06:00 --until 2027-01-01T06:00 --json exp061.json`.

### Result, run once on 2027-01-01

336 faults at 200 different moments. The recording has no hole since 2026-12-25 04:46 UTC.

| Faults put in | ChronoScope | Up to 0.2.0 | z of the mean | Largest z | Vote | Chance |
|---|---|---|---|---|---|---|
| Broken channel among the first three | **43%** | 47% | 22% | 39% | 52% | 14% |
| Right spacecraft first | **49%** | 54% | 40% | 48% | 49% | 33% |
| Lead of ChronoScope, right spacecraft (95%) | | -4 points (-8 to -2) | 9 (0.3 to 18) | 1 (-5 to 8) | 1 (-6 to 9) | |

| Right spacecraft first, by kind (84 each) | ChronoScope | Up to 0.2.0 | Largest z | Vote |
|---|---|---|---|---|
| Noisy | 86% | 89% | 65% | 35% |
| Shifted | 52% | 56% | 42% | 65% |
| Drifting | 37% | 48% | 46% | 56% |
| Stuck | 23% | 23% | 39% | 38% |

- **Question 1: FAIL.** 43% where 64% were needed, and not clearly ahead of the largest z.
- **Question 2: FAIL.** Level with the vote, not better.
- **Part B:** 32 real disagreements, 27 of them ACE's. The first channel was of the spacecraft that stood alone in 14 (ChronoScope), 17 (up to 0.2.0), 24 (largest z), 13 (vote). Chance gives about 11.

### Looked at afterwards (not a test)

- **The wind decides.** Where the quantity itself moved little during the event, the right spacecraft comes first for 59%; where it moved most, for 38%. The test days were windier than the quiet practice day: a field of up to 18 nT on 29 December.
- **The size decides.** Five usual distances are often less than what the wind does by itself in half an hour. With faults of 10 the channel is among the first three for 52%, with 20 for 60%. The vote has 65% and 74%.
- **More history did not make up for it.** Practice had at most 2 days of past, the test about 5 to 8. The channel result (43%) is between the two practice days (58% and 40%), the spacecraft result (49%) just below both (60% and 51%).
- **The order of DEC-057 costs something here.** The version before it is ahead at every size: 47% against 43%, 60% against 52%, 71% against 60%. It finds 37 faults that the new order loses, and misses 22 that the new one finds. The obvious reason, that a healthy
  channel of the same quantity is blamed, holds for only 4 of the 37. The reason is not known.
- **Today's `pilot rank` is level:** with DEC-060, DEC-061 and DEC-068 the same faults give 46% for the channel and 50% for the spacecraft, at size 10 57% and 57%, at size 20 64% and 68%. Those changes were made without looking at the test days.
- **The code of the test and `pilot rank` of that day** name the same first three channels in the same order for 95% of the faults, and the shares differ by less than one point.

**When it works:** a noisy instrument, a calm wind, a large fault. **When it does not:** a slow drift or a small shift while the wind itself moves, and a stuck value, which only 2% of the time is among the first three.

**What it means:** with three instruments for the same thing, ChronoScope does not use the best clue it could have, because nobody tells it which channels belong together. A simple rule that knows this finds the channel more often.

**What to beat:** 52% for the channel (the vote) and 54% for the spacecraft (the order up to 0.2.0), on solar wind recorded after 2027-01-01 06:00 UTC. The first thing to try: a team names the channels that measure the same, and the comparison within that
group counts as a score of its own.

---

## EXP-060: No loss on GPS: the repaired order on six kinds of sensor failure

**Date:** 2026-12-24
**Status:** COMPLETE: PASS, both questions. GPS 10 of 10, like the shipped order. All six sensors together 80% in the first three, the shipped order has 25%. The repair goes into `pilot rank` with the new order (DEC-057). Plan and code were
pushed (6c98208) before any failure was ranked or looked at; run once. Simulated flights.

**Why:** in EXP-059 the new order found fewer GPS troubles than the one before, 67% against 83% of 21. A gain elsewhere should not cost this.

**What was found on the used flights (161 troubles, all 40 with GPS):**
- The loss is smaller than it looked: 75% against 82% on 40 troubles. The new order gains 4 of them and loses 7.
- The explanation given in EXP-059, that GPS values hide each other, does not hold. Leaving out channels that measure the same thing brings GPS to 78% at most and costs mechanical troubles.
- Most of the lost ones are troubles in which no channel is unusual by itself (scores near or below 1). Then there is nothing to explain, and the new order goes by noise.

**The repair:** if no channel reaches 1.3 by itself (what a channel does in 1 of 20 ordinary stretches), the order stays as shipped. Practice, first three: GPS 82%, external position 64%, altitude 61%, mechanical 83%, as before the repair except for GPS. Any level
from 1.0 to 1.6 gives nearly the same. Unchanged on both sets of plant attacks (54 of 58, 47 of 51).

**Test data, once:** BASiC (zenodo 8195068, CC BY 4.0): 70 flights of ArduCopter in its simulator, ten in each group: GPS, remote control, accelerometer, gyroscope, compass and barometer failure, and no failure. Real autopilot code, **simulated drone and sensors.**

**Read so far:** the settings of the simulator with their times, and the channel names. One flight without a failure was read as a table. No failure was looked at.

**How it is counted:** the event is the first 30 seconds after the simulator was first told to fail a sensor. A channel of that sensor is among the first three. In the gyroscope flights an accelerometer is made to fail too, 5 to 18 seconds earlier, so both count there.
The six sensors count the same. The past is up to 20 earlier flights, each up to its own failure, then the same flight up to the failure. Ten samples a second, 104 channels. The simulator's settings are not among the channels.

**Compared with:** the shipped order (version 0.2.0), the new order without the repair, z of the mean, largest z, BARO and chance.

**Question 1, GPS. Pass:** the repaired order finds at least as many GPS failures as the shipped one.

**Question 2, all six sensors. Pass:** the repaired order is at least as often right as the shipped one.

Both have to pass before the new order goes into `pilot rank`.

**Said in advance:**
- Ten GPS failures are few. This can show a clear loss, not a small one.
- These failures are staged, in a simulator. Real troubles are harder (EXP-058).
- This drone has two inertial units, three compasses and two barometers, so channels that measure the same thing are common here. That is a hard case for the new order.

**FREEZE RECORD, 2026-12-24:** `src/chronoscope/spacecraft/drone_sensors.py`, `src/chronoscope/spacecraft/unexplained.py`.

### Result, run once

60 failures, none left out.

| First three | Failures | Repaired | Without the repair | Shipped | z of the mean | Largest z | BARO | Chance |
|---|---|---|---|---|---|---|---|---|
| GPS | 10 | **100%** | 100% | 100% | 100% | 100% | 60% | 24% |
| Accelerometer | 10 | 100% | 100% | 0% | 80% | 0% | 0% | 16% |
| Gyroscope (and accelerometer) | 10 | 100% | 100% | 0% | 70% | 0% | 10% | 31% |
| Barometer | 10 | 100% | 100% | 40% | 0% | 0% | 20% | 22% |
| Compass | 10 | 80% | 90% | 10% | 80% | 0% | 0% | 24% |
| Remote control | 10 | 0% | 0% | 0% | 0% | 0% | 0% | 22% |
| **All six, counted the same** | 60 | **80%** | 82% | 25% | 55% | 17% | 15% | 23% |

First channel right: repaired 63%, shipped 18%, z of the mean 27%.

- **Question 1: PASS.** No GPS failure is lost. All ten are easy ones, every order but BARO finds them all, so this test cannot show a small loss.
- **Question 2: PASS.** 80% against 25%.

### Looked at afterwards (not a test)

- **Why the shipped order fails here:** a broken sensor reports a constant value, which is not unusual by itself. The autopilot's own estimates jump and take the first places. The new order sees that the value does not fit the others.
- **The remote control cannot be found by anybody.** In the logs looked at its channels keep their values when it fails; only the flight mode changes.
- **The repair on all 40 real GPS troubles of EXP-059 (used data):** 80%, like the shipped order; 75% without it. On the 21 of its test days it is 74%, 67% without the repair and 84% shipped; on the 19 practice days 87%, 84% and 77%. So level overall, and too
  few to be sure. All 326 troubles, the four kinds counted the same: 67%, shipped 52%.

**What it means:** the gain of EXP-059 comes back on another autopilot and other kinds of failure, in a simulator. GPS is level with the version before.

**What to beat:** 80% on these six sensors, on real flights. A signal that keeps its value although it should not is only found when others show it.

---

## EXP-059: The cause, or a part that only reacts to it? Real drone flights

**Date:** 2026-12-24
**Status:** COMPLETE: PASS, both questions. A channel of the system that failed is among the first three for 64%, the shipped score has 52%. The whole gain is in mechanical and electrical troubles. Built into `pilot rank` for events of at most
2 hours (DEC-057). Plan and code were pushed (9fac001) before any flight of the test days was ranked; run once.

**Why:** in a controlled machine everything reacts to a trouble, and the reactions can be larger than the cause. On a real plant (EXP-058) this hid the right place. A team that is sent to a part that only reacted loses time.

**Under test:** `spacecraft/unexplained.py`. In normal operation every channel is predicted from the other channels now and from all channels 1, 5 and 30 samples earlier (a ridge regression). The shipped short-event score then runs on what is left over. A
reaction is explained by the others; its cause is not.

**Test data, once:** UAV-SEAD (arXiv 2602.13900, huggingface.co aykutkabaoglu/uav-flight-anomaly-dataset, CC BY 4.0): logs of real PX4 drones. Experts marked the troubles and sorted them by the system that failed. Nobody staged them.
Flights with one kind of trouble, a marked stretch and a date: 343 on 90 days. Every third day with troubles is for practice (132 flights, 30 days), the rest is the test (211 flights, 60 days).

**Read so far:** the labels of all flights, and values of flights without trouble and of the practice days. No flight of the test days has been ranked or looked at.

**How it is counted:** a channel of the system that failed is among the first three.

| System that failed | Its channels |
|---|---|
| External position | visual odometry, vision position, optical flow |
| Global position | GPS |
| Altitude | distance sensor, barometer |
| Mechanical or electrical | accelerometers, gyroscopes, motor outputs, battery |

Position and attitude estimates, set points, controls, the pilot's sticks and the compass belong to none of them, so naming one is a miss. The four kinds count the same, however often they came. The trouble is the first marked stretch, at least one second.
The past is up to 20 earlier flights without trouble of the same drone, then the same flight up to the trouble; at least five times as long as the trouble. Ten samples a second.

**Compared with:** the score as shipped (DEC-052), the z-score of the mean, the largest z-score and BARO's score. Side count without a mark: the prediction from the past alone.

**Question 1, is it better than today's version? Pass:** more often right than the shipped score, with a 95% interval above zero (whole flight days drawn). Only then does it go into `pilot rank`.

**Question 2, is it worth more than simple methods? Pass:** more often right than each of the three others, with 95% intervals above zero.

**Practice, first three:**

| | New | Shipped | Past alone | z of the mean | Largest z | BARO | Chance |
|---|---|---|---|---|---|---|---|
| Practice days, 128 troubles | 68% | 52% | 59% | 35% | 23% | 22% | 40% |
| Attacks on a plant, HAI 22.04, the attacked point | 76% | 47% | 76% | | | | |
| Faults of a test plant, CATS, the root cause | 96% | 88% | 98% | | | | |
| Troubles of a real plant, EXP-058 | 23% | 19% | 23% | | | | |

The three plants are used data. There "new" ran with 1, 3 and 10 samples.

**Counted before, at 60 moments of flights without trouble:** a channel of external position, altitude or the mechanical system is named by luck for 33% (new), 36% (shipped), 28% (z of the mean), 31% (largest z) and 28% (BARO). Hardly any of
these flights has GPS.

**Said in advance:**
- The plan was first to predict from the past alone. The other channels' values now were added after the practice days.
- The marks are "not intended to define exact anomaly onset or offset times", say the authors.
- The label names a system, not a part. Motors, gyroscopes and accelerometers are about a quarter of all channels, so for mechanical troubles luck is worth a lot (chance 77%).
- A label rests on people looking at the same logs. A hit means "names the system that the experts named".
- 25 mechanical and 21 GPS troubles are few.

**FREEZE RECORD, 2026-12-24:** `src/chronoscope/spacecraft/unexplained.py`, `src/chronoscope/spacecraft/drone_troubles.py`.

### Result, run once

198 troubles on 58 flight days. 13 were left out: too little before the trouble (12), no channel of the system (1).

| The four kinds count the same | First | First three | Lead of the new score, first three (95%) |
|---|---|---|---|
| **New** | 40% | **64%** (54 to 72) | |
| Shipped | 29% | 52% | 12 points (2 to 21) |
| Past alone | 32% | 54% | 10 (4 to 16) |
| z of the mean | 14% | 41% | 23 (10 to 38) |
| Largest z | 16% | 36% | 28 (14 to 38) |
| BARO | 19% | 28% | 36 (25 to 44) |
| Chance | 18% | 41% | 22 (12 to 31) |

- **Question 1: PASS.** Better than the shipped score, and the interval is above zero.
- **Question 2: PASS.** Better than each of the three simple methods.

| First three, by kind | Troubles | New | Shipped | z of the mean | Largest z | BARO | Chance |
|---|---|---|---|---|---|---|---|
| Mechanical or electrical | 25 | 88% | 30% | 28% | 40% | 4% | 77% |
| Global position | 21 | 67% | 83% | 52% | 67% | 57% | 46% |
| Altitude | 42 | 55% | 53% | 40% | 14% | 17% | 12% |
| External position | 110 | 45% | 41% | 42% | 22% | 35% | 30% |

### Looked at afterwards (not a test)

- **The gain rests on 25 mechanical troubles.** Without them the shipped score is slightly ahead, 59% against 56%. Counting every trouble the same, the new score has 55%, the shipped one 47%.
- **It does not simply name motors all the time.** A mechanical channel is among its first three for 88% of the mechanical troubles and for 19 to 38% of the others. The shipped score has 32% and 23 to 31%: it cannot tell them apart.
- **GPS got worse,** 14 of 21 instead of 17 or 18. The first explanation, that GPS values explain each other, did not hold; EXP-060 has the reason and the repair.
- **For external position it is 45%, not much above chance.** The position estimate is calculated from these sensors and often comes first.
- **No harm on data used before:** on the test plant (HAI 22.04) the right loop is among the first three for 54 of 58 as before, on the newer attacks (HAI 23.05) for 47 of 51 instead of 43. On 130 computer faults it is 104 instead of 106.
- **Through `pilot rank`, 21 plant attacks:** the attacked point itself is among the first three for 13 instead of 9, and a channel is marked unusual in 18 instead of 11. At 16 ordinary moments both mark one in 2.
- **The note "perhaps only a reaction"** (unusual alone, and at least 1 lower and no longer unusual once the others are taken out) came up 27 times on all drone troubles, practice included. 5 of the 27 were channels of the system that failed after all, so it is a hint and no more.
- **The healthy twin of a broken sensor can look broken too,** because the two no longer agree. `pilot rank` then says that it is as usual by itself but does not fit the other channels.

**What it means:** taking out what the other channels explain helps on real troubles that nobody staged, most where a part pulls many others along. It names the system that failed, not the reason. One kind of machine.

**What to beat:** 64% on another machine with natural troubles, without losing on GPS (EXP-060).

---

## EXP-058: Troubles of a real plant that nobody put there

**Date:** 2026-12-23
**Status:** COMPLETE: FAIL, both questions. The place that the plant's experts named is among the first three for 23%, 60% were needed; the largest z-score has 47%. Nothing changes in the product. Plan and code were pushed (0b76963) before any
recording with trouble was opened; run once.

**Why:** the short-event score was tested on staged attacks (HAI) and on faults put in on purpose. A customer has troubles that happen by themselves, and people who know where they were. This is the first set found with real sensors, natural
troubles of minutes to hours, and the place written down for each by the plant's own experts.

**Under test:** the score that `pilot rank` uses for events of up to 2 hours, as shipped (DEC-052). Nothing is tuned.

**Test data, once:** a continuous distillation plant, Technical University of Munich (zenodo 17628963, CC BY 4.0, 2025). Three setups, 28 recordings, a sample every 30 seconds, 41 to 80 columns: temperatures, pressures, levels, flows, valves,
heaters. 17 recordings have trouble. The notes give 37 troubles with begin, end and place, such as "unstable level in reboiler, PDIC201". Most happened by themselves; for a few a hand valve or pipe was changed.

**Read so far:** all notes, the column names and times, and the recordings without trouble. No value of a recording with trouble.

**How it is counted:** a named place is among the first three channels. Left out: longer than 2 hours (6), begin not in the recording (1), less than 10 minutes after the start (2). Two notes for the same minutes count as one. That leaves 27
troubles at 23 places; the same place in the same recording counts once. The past is every recording without trouble from the same setup, for setup A only earlier ones (setups B and C have no dates), then the same recording up to the trouble.

**Compared with:** the z-score of the mean, the largest z-score and BARO's score.

**Question 1, is it good enough? Pass:** at least 60% of the places in the first three.

**Question 2, is it worth more than simple methods? Pass:** more often right than each of the three, with 95% intervals above zero.

**Counted before, without any trouble:** at 740 ordinary moments a named place is among the first three for 25% (shipped), 11% (z of the mean), 20% (largest z) and 20% (BARO). These sensors are lively ones, so luck is worth more than the plain chance.

**Practice, made-up troubles in recordings without trouble, first three:**

| | Shipped | z of the mean | Largest z | BARO |
|---|---|---|---|---|
| 333 with added noise | 71% | 6% | 46% | 48% |
| 333 with a shifted level | 60% | 26% | 28% | 43% |

**Said in advance:**
- The experts found the places by looking at the same data. A hit means "names what the experts named", not "found the cause".
- 23 places are few. An interval will be about 20 points wide on each side.
- 9 of the 27 are the level of one reboiler, so this sensor weighs much.
- The past is put together from recordings with other settings. A side count uses only the same recording where it is long enough. It has no mark.

**FREEZE RECORD, 2026-12-23:** `src/chronoscope/spacecraft/plant_troubles.py`.

### Result, run once

26 troubles at 22 places. One more than planned was left out, because only four hours came before it.

| 22 places | First | First three | Lead of the shipped score (95%) |
|---|---|---|---|
| **Shipped** | 14% | **23%** | |
| z-score of the mean | 11% | 39% | -17 points (-42 to 9) |
| Largest z-score | 15% | 47% | -24 (-50 to 0) |
| BARO | 15% | 23% | 0 (-23 to 23) |
| Shipped, at ordinary moments | 11% | 25% | |
| Random order | | 8% | |

- **Question 1: FAIL.** 23% is no better than at moments without any trouble.
- **Question 2: FAIL.** No simple method is beaten.

| First three, by kind | Troubles | Shipped | z of the mean | Largest z | BARO |
|---|---|---|---|---|---|
| Unstable level in a reboiler | 12 | 8% | 50% | 33% | 42% |
| Noisy or unstable sensor | 10 | 40% | 40% | 50% | 10% |
| Flow in a pipe or the mass balance | 4 | 0% | 0% | 50% | 25% |

**Side count, only the same recording as the past (16 troubles):** shipped 27% instead of 6%, z of the mean 38%, largest z 19%, BARO 6%.

### Looked at afterwards (not a test)

- **A third of the channels in the shipped score's first three are heaters, valves and set points.** The control and the operators react to a trouble, and that looks more unusual than the trouble. With sensors only, the shipped score has 41%, the largest
  z-score 52%, the z-score of the mean 39%, BARO 23%; chance is 18%. That is part of the reason, not all of it, and still below the mark.
- **Little history:** 21 of the 26 have 10 to 15 hours of past, put together from recordings with other settings, and one has 3 hours. `pilot rank` asks for about four days and would not have answered there. But on the 4 with more than ten days it had none
  right.
- **Practice was too easy:** the made-up troubles stood out from the plant's usual changes (71% and 60%), the real ones often do not. The best score for the named channel was below 1 for 11 of the 26: such a value is common in normal operation.

**What it means:** staged faults and attacks are clearer than troubles that grow by themselves. The good results on staged faults must not be read as "finds the place of any trouble in a plant".

**What to beat:** 47% (largest z-score) on natural troubles. Ideas for data not used yet: show settings and heaters in a list of their own, as "what the control did"; compare only with past stretches at the same settings (EXP-047 does so for slow faults).

## EXP-057: The step that should have come and did not

**Date:** 2026-12-23
**Status:** COMPLETE: PASS, both questions. The wrong signal is among the first three for 66% of 54 kinds of fault, the shipped score has it for 25%, simple rules for 33% and 40%. Built in as a hint (DEC-053). Plan and code were pushed
(aca2150, e16b839) before any fault run was opened; run once.

**Why:** in EXP-056 no score found the signal in 34 of 100 lathe faults. Those signals are on or off, both are usual, and only the order or the waiting time is wrong. Stuck sensors, stuck valves and lost commands look like this on any machine
that works in steps, a spacecraft included.

**Method under test** (`spacecraft/missing_step.py`): from normal operation, learn for each change of a signal which other change practically always follows it before it happens again (at least 95% of at least 5 times), and how long that took.
In a fault, a signal scores by how unusual the wait for it is, plus how unusual the wait for an answer to it is. A wait longer than ever counts by how many times longer it is, as in the shipped score. Only signals with up to six values take part.
It would be a list of its own next to `pilot rank`, with the reason: "after YA_p turned on, a1 followed within 1.8 s every time; this time it did not come for 10 s".

**Test data, once:** DAYPSCI v1, Universidad de Burgos (doi 10.71486/2drf-1g53, CC BY 4.0, 2026). A part-marking station with a real Siemens control. **Its sensors and valves are simulated.** 14 on/off signals, every change logged with its
time in milliseconds. One normal run of 25 parts (11.5 minutes) is the only past. Ten more runs of 25 parts have faults in about six parts each: a sensor stuck off, stuck on, late, noisy, with a single glitch or slowly getting later, a valve
that stays off, stays on or is late, and both together.

**Read so far of the test set:** the descriptions, which signal is faulty in which part, and the normal run. No values of a fault run.

**How it is counted:** from the first change of the faulty part to the moment the control reports a fault, or to the next part. Right means: a faulty signal is among the first three of the 14; equal scores in 200 random orders. A fault that
was put into the same signal several times in one run counts once. Intervals: 95%, over those kinds of fault. A random order is right for about 21%.

**Compared with:** the shipped score, the z-score of the mean (the share of time a signal was on), and the longest rest of each signal alone.

**Question 1, does it help? Pass, both:** right for at least 60% of the kinds of fault, and more often than the shipped score with an interval above zero.

**Question 2, is it worth more than a simple rule? Pass, both:** more often right than the z-score of the mean and than the longest rest, with intervals above zero.

**Practice, first three:**

| Data | New | Shipped | z of the mean | Longest rest |
|---|---|---|---|---|
| Lathe, the 34 missed faults | 20 | 0 | not computed | not computed |
| Lathe, the other 66 | 0 | 48 | not computed | not computed |
| 159 made-up faults in the station's normal run | 69% | 24% | 50% | 53% |

Added into one score with the shipped one, it loses up to 4 of the 48. That is why it would be a separate list. Rarely seen pairs of states were tried first: they find 25 of the 34 but only 18% of the made-up station faults, because a machine that
stops makes all pairs rest.

**What follows:** if question 1 passes, the list is built into `pilot rank` and the answers in live mode, for signals with states. If only question 2 fails, it is built in too, and the scoreboard says that a simple rule does as well. If question 1 fails, nothing is
built.

**Said in advance:**
- It says nothing about faults whose signals are not on or off, and nothing about first moves such as "pump ok" on the lathe. The shipped list has those.
- When a sensor does not come, the command that waits for it and signals that change at the same moment look just as wrong. First place will often be missed.
- Late signals and stuck sensors were the weakest kinds in practice, about half right.
- How often it speaks up in normal parts is measured too. It has no mark, because it only explains events and raises no alarm.

**FREEZE RECORD, 2026-12-23:** `src/chronoscope/spacecraft/missing_step.py`.

**After the freeze:** the first start stopped with a division by zero in the side report on normal parts, before any result was shown or saved. Only that line was changed, not the score.

### Result, run once

720 pairs learned from the normal run; 70 faulty parts, 54 kinds of fault.

| 54 kinds of fault | First | First three | Lead of the new list (95%) |
|---|---|---|---|
| **New list** | 28% | **66%** | |
| Shipped score | 9% | 25% | +41 points (27 to 56) |
| z-score of the mean | 9% | 33% | +34 (19 to 47) |
| Longest rest | 15% | 40% | +26 (14 to 39) |
| Random order | about 7% | about 21% | |

- **Question 1: PASS.** 66%, 60% were needed, and the lead over the shipped score is certain.
- **Question 2: PASS.** Both simple rules are beaten, with intervals above zero.

| First three, by fault | New | Shipped | z of the mean | Longest rest |
|---|---|---|---|---|
| Sensor stuck off | 57% | 13% | 43% | 50% |
| Sensor stuck on | 71% | 33% | 0% | 26% |
| Sensor late | 43% | 22% | 43% | 29% |
| Sensor noisy | 57% | 18% | 14% | 2% |
| One glitch | 100% | 29% | 14% | 31% |
| Sensor slowly getting later | 55% | 7% | 64% | 34% |
| Valve stays off | 83% | 37% | 50% | 83% |
| Valve stays on | 67% | 23% | 50% | 67% |
| Valve late | 62% | 37% | 50% | 67% |
| Sensor and valve together | 67% | 21% | 50% | 50% |

**When it works:** a step is missing or an extra one appears (glitch, stuck on, valve stays off). **When it fails:** a late sensor, where the delay is small against the usual spread, and the ejection stage at the end of a part: the window often
closes before that stage shows its fault. For a valve, the longest rest alone does as well.

**In normal parts:** 55 of 120 have some wait longer than ever, but only 6 (5%) one of more than twice the longest before. Some reasons were empty, such as "5 ms late", which is one tick of the clock.

### Looked at afterwards (not a test)

- **Built in with three limits, chosen after the result:** a wait up to one sample counts as no wait, it speaks up only at twice the time that 99% of earlier waits stayed under, and only for steps seen at least 20 times. With them: 68% in the first
  three here, 25 of the 34 missed lathe faults instead of 20. It speaks up in 37 of 59 faulty parts, with a faulty signal among the first three in 35 of them, and in 3 of 120 normal ones.
- **On a real machine:** 184 moments drawn at random from three months of a metro train's compressor (MetroPT2, 20 channels, no labels). The first version spoke up in 23, mostly about waits that had been overdue for days or that ran across a gap in the
  recording. Both are left out now: 2 of 184. This measures quiet, not hits.

**Not shown:** real sensors and valves (only the control was real here), spacecraft, histories of days with many modes, and that the named step is the cause. The past was 11.5 minutes long; `pilot rank` asks for about four days.

**What to beat:** 66% here, on a machine with real sensors and valves, and the late sensors at 43%.

## EXP-056: The first move ever counts as rare, and nothing more

**Date:** 2026-12-23
**Status:** COMPLETE: FAIL. The rule gains nothing on 337 computer faults and loses 7 of 49 hits on a lathe, so it is not used. Plan and code were pushed (1c4cffc) before any measurement of a fault was opened; run once.

**Why:** EXP-055 held a channel that had never moved before at ten times beyond its past, and that was still too high: the first errors a system has ever had show up where the fault is felt. A later look on the same faults favoured a stricter
rule. It needs faults that were not used yet.

**Score under test:** the shipped score (EXP-054), but a channel that never moved before gets only its rarity (`plant_score(..., still=0)`). It never happened before, so it is as rare as the length of the past allows. How big the first move
is says nothing, because there is no usual size to compare it with. Nothing changes for channels that moved before.

**Data, neither used before:**
- **Computers** (zenodo 22942816, CC BY 4.0): Online Boutique and Sock Shop, about eight days each in 2026, one value a second, 300 faults each made on purpose (processor, memory, disk, delay, loss, sockets), the faulty service named. The
  programs are those of RCAEval, but newer, separate installations. Sock Shop also has 100 outages with full packet loss. They are not ranked, only left out of the past. The published Sock Shop file is cut off and is read up to where it ends.
  The third system, Train Ticket, is left out: by its own description five of its eight kinds of value are always zero.
- **A lathe** (causRCA, zenodo 15876410, Apache 2.0): the control of a real vertical lathe. 170 recordings of normal production (27.5 hours), and 100 faults of 19 kinds made with a simulated machine on the original control. The signals that
  were changed are named. Here the cause itself often moves for the first time, so the rule can do harm.

**Read so far:** names, fault times, faulty services and signals, and one five-minute file of Online Boutique from before its first fault, for the layout. No values of any fault.

**How it is counted:**
- *Computers:* the first 120 seconds after the fault, the age of the early answer in live mode. The same faults twice: with only the 15 minutes before it as the past (**short**), and with everything before it, at least a day (**long**). Known
  faults and the five minutes after them are not part of the past. A fault is left out if another one runs or ended less than five minutes before; for the short past also if one falls into the 15 minutes. By the fault times that leaves about
  337 faults for the short past and 389 for the long one. Right means: the faulty service is among the first three services. The 50% latency is left out because the 90% one says the same. Intervals as in EXP-054.
- *Lathe:* from the change of the signal to its diagnosis, 20 to 117 seconds, one value a second. The past is the normal production and the time before the change. Right means: a changed signal is among the first three of 92. Many signals are
  only on or off and tie, so the hits are averaged over 200 random orders of the ties.

**Compared with:** the shipped score, the largest z-score, and on the computers the published method BARO with its own preparation.

**Question 1, better than what is shipped with a short past? Pass:** among the first three more often, with the 95% interval of the lead above zero.

**Question 2, as good as the simple methods with a short past? Pass, both:** right for at least 70%, and neither the z-score nor BARO ahead with an interval that is all on their side.

**Question 3, no harm elsewhere? Pass, both:**
1. computers with a long past: the 95% interval of the lead over the shipped score does not reach below -5 points;
2. lathe: not fewer hits among the first three than with the shipped score.

**What follows:** the rule goes into `pilot rank` only if questions 1 and 3 both pass. If question 2 passes too, `pilot rank` may answer on the first day for short events, with a note that this was shown on computers. Otherwise nothing changes.

**Said in advance:**
- On the lathe the rule may well lose: a first move of the broken signal is then no longer lifted above the others.
- Whether the lathe's normal recordings were made before the simulated faults cannot be seen in the set.
- Faults made on purpose in a computer are not faults of a spacecraft.

**FREEZE RECORD, 2026-12-23:** `src/chronoscope/spacecraft/first_moves.py`, `still` in `short_faults.plant_score`.

**Result, run once** (code of 1c4cffc). 337 faults with the short past, 388 with the long one, 100 lathe faults. A random order has the right service among the first three for 33%.

| Score | Computers, 15 minutes of past: first | first three | at least a day of past: first | first three | Lathe, 100 faults: first | first three |
|---|---|---|---|---|---|---|
| New | 62% | 82% | 67% | 78% | 8 | 42 |
| **Shipped** | 61% | **82%** | **67%** | **78%** | **22** | **49** |
| Largest z-score | 61% | 80% | 55% | 66% | 4 | 25 |
| BARO | 55% | 77% | 48% | 71% | not computed | not computed |

- **Question 1: FAIL.** Among the first three exactly as often as the shipped score (95% interval -0.9 to 0.9 points). The two differ for 17 of 337 faults at all.
- **Question 2: PASS.** 82%, and neither the z-score nor BARO is ahead.
- **Question 3: FAIL.** With a long past nothing changes, but on the lathe 42 hits instead of 49.

By the rule written down before, nothing changes in the product.

**Why, looked at afterwards:**
- *Computers:* a first move is rare here. Only one fault in ten has any channel that moves for the first time after 15 still minutes. The error counters that spoiled RE3 are a matter of that system, not of computers in general.
- *Lathe:* a signal such as "pump ok" that turns off for the first time ever *is* the fault. The new rule puts it level with signals that are merely at the edge of their usual range. So a first move can be the cause (lathe) or the
  effect (RE3), and its size cannot tell which. This idea is closed. Telling them apart needs to know what depends on what.
- *Lathe, 34 of the 100 faults:* the position signal of the probe arm does not fit what the arm was told to do. Both of its states are usual, so no score here finds it. In all 34 the arm's own alarm, which had never come before, is held
  up by the shipped score and shows the right part, but it does not count as the changed signal.
- *Lathe, the other 66:* the shipped score has 49 hits. The broken signal usually ties with the alarms it sets off.
- *Computers, disk faults:* 29 to 36% in the first three with the shipped score. It is the weakest kind, for the other methods too.

**What it does show about the shipped score** (its lead was not a mark of this plan, so it is a good sign and not a pass): on 388 new faults with at least a day of past it has the right service in the first three 12 points more often than
the z-score (95% interval 5 to 20), and 7 points more often than BARO (-1 to 16). It comes first 12 points more often than the z-score (5 to 19) and 19 points more often than BARO (10 to 29).
With 15 minutes of past the three are level.

**Next idea:** signals whose states do not fit each other (told to move, but not arrived in the usual time), learned from normal operation. It needs other data than this lathe.

## EXP-055: A channel that never moved before the fault

**Date:** 2026-12-23
**Status:** COMPLETE: FAIL, narrowly. The right service came first for 69% of 90 faults instead of 53%, but the 95% interval of that lead starts at exactly zero, and it had to be above. Plan and code were pushed (14126d7) before the test sets
were downloaded; run once. The change is taken out again.

**Why:** EXP-054 left one weakness open. A channel that did not move at all before the fault has nothing to compare its first move with, so its score still depends on its unit. 13% of the channels in RCAEval are like that, and they often come
first without belonging to the fault.

**Score under test:** the score of EXP-054, but such a channel is held at ten times beyond its past (`short_faults.STILL`): above every channel that stayed within its past, below one that went much further. Nothing changes for channels that
moved before.

**Data:** RCAEval again (zenodo 14590730, CC BY 4.0), the 60 seconds after the fault, counted as in EXP-054.
- *Practice, used before:* RE1 and RE2, 645 faults, and the test plant HAI 22.04 with 20 minutes of history.
- **Test, once:** RE3, about 90 faults of a new kind: mistakes in the program code. The three systems are those of the practice, so a pass says that it holds for other faults, not for other systems.

**Read so far of the test sets:** the list of file names of RE3-OB. No values.

**Compared with:** the shipped score (EXP-054), the largest z-score, and the published method BARO with its own preparation (memory in megabytes, hardly changing channels left out), all over the same 60 seconds.

**Question 1, better than what is shipped? Pass, both:**
1. the right service comes first more often, with a 95% interval of the lead above zero (over kinds of case, as in EXP-054);
2. it is not less often among the first three.

**Question 2, as good as the simple methods? Pass, all three:** among the first three, neither the z-score nor BARO is ahead with an interval that is all on their side, and it is right at least three times as often as chance.

**Practice** (about 45 variants were looked at, most of them mixtures with the z-score or the shift of the mean; those gained up to 13 points for the first place on computers and lost up to 14 on the plant):

| Score | RCAEval, 645 faults: first | first three | HAI 22.04, 58 attacks, full history: first | first three |
|---|---|---|---|---|
| **New** | 72% | 91% | 46 | 54 |
| Shipped | 64% | 90% | 49 | 54 |
| Largest z-score | 78% | 93% | 10 | 23 |
| BARO | 81% | 94% | not computed | not computed |

**Other data used before, first three, new against shipped:** ESA Mission 1 the same (46 of 46), ship engine the same (13 of 13 with the load allowed for), HAI 23.05 the same first answers (41 of 51).

**Said in advance:**
- On the plant the very first channel is right a little less often: 46 instead of 49 of 58, and 34 instead of 35 of 51. The guide tells people to check the first three, and those stay the same.
- In practice BARO was clearly ahead, so question 2 will probably fail.
- 90 faults are few. A real gain can miss mark 1.

**What follows:** if question 1 passes, the change goes into `pilot rank`. If it fails, it is taken out again. Question 2 changes nothing in the product; it says where the score stands.

**FREEZE RECORD, 2026-12-23 (before RE3 was downloaded):** `src/chronoscope/spacecraft/still_channels.py`, `STILL` in `short_faults.py`.

**Result, run once.** 90 faults of 27 kinds, none left out, 12 to 15 minutes of history. A random order has the right service among the first three for 18%.

| Score | First | First three | First three: OB, 30 | SS, 30 | Train Ticket, 30 |
|---|---|---|---|---|---|
| **New** | 69% | 81% | 97% | 93% | 53% |
| Shipped | 53% | 80% | 100% | 93% | 47% |
| Largest z-score | 78% | **98%** | 100% | 93% | 100% |
| BARO | **83%** | 94% | 90% | 93% | 100% |

- **Question 1: FAIL.** First more often than shipped by 16 points (95% interval 0 to 33). Among the first three: 1 point more.
- **Question 2: FAIL.** The z-score is ahead by 17 points among the first three (2 to 34).

**Why, looked at afterwards:** on Train Ticket nearly all of the wrong channels at the top are error counters that had been zero until then. They belong to the services that *call* the broken one. The first errors a system has ever had
are striking, but they show up where the fault is felt, not where it is. Ten times beyond the past is still too high for them.

**A later look, not a test:** with such channels held at the level of the highest past value (`STILL = 0`) the right service is first for 79% and among the first three for 96% of these 90 faults, about the same as the z-score. On the plant
with 20 minutes of history this gave the same first three as the shipped score. This was seen after the result, so it needs data not used yet; RCAEval is used up.

---

## EXP-054: Which part failed, with a value every second and only minutes of history?

**Date:** 2026-12-23
**Status:** COMPLETE. Question 1 (is the repaired score better than the shipped one?): PASS, the right service was among the first three for 88% of 430 faults, against 57%. Question 2 (good enough to offer an answer with minutes of
history?): FAIL, a plain z-score gets 93%. Plan and code were pushed (b892492) before the test systems were downloaded; run once. The repair goes into the product (DEC-052); the minimum history of about four days stays.

**Why:** `pilot rank` refuses to answer with less than about four days of history. A team that has just connected its system, or has just restarted it, has minutes or hours. The long-event tests (EXP-051 to EXP-053) were
also limited by 10-minute averages; here every channel has one value a second.

**Data:** RCAEval (zenodo 14590730, CC BY 4.0): faults put on purpose into one service of a running computer system (processor, memory, disk, delay, packet loss, sockets), three to five times each, with the faulty service named.
- *Practice:* Online Boutique, RE1-OB, 125 faults, 11 to 14 services, 6 to 35 minutes of history.
- **Test, once:** Sock Shop and Train Ticket, two other systems: RE1-SS, RE1-TT, RE2-SS and RE2-TT, about 430 faults. RE2-OB (about 90 faults) is the system of the practice again, so it is reported and not judged.

**Read so far of the test sets:** the lists of file names in the RE2 archives. No values.

**This is software, not a machine,** and the faults are made on purpose. A pass says that the score works with minutes of history on systems it has not seen. It says nothing about slow wear.

**What practice showed.** The score of EXP-041 (`plant_score`, used by `pilot rank` for events up to 2 hours) was weak here, and the cause is a defect: how far a channel went outside its usual envelope is divided by the largest such
step of the past. With a short history that is often zero. The division then uses a tiny constant, and the result depends on the unit of the channel: memory in bytes comes before delay in seconds.

**Score under test, the repair:** that step is counted in widths of the channel's past range (`by_range`). Nothing else changes.

**Question asked of it:** the first 60 seconds after the fault, against everything before it. Channels in order of their score, services in order of their first channel, counted as the benchmark does. A database counts with its service.

**Compared with, over the same 60 seconds:** the score as shipped; the largest z-score; BARO, the best published method of the benchmark for metrics (largest value above the median, in interquartile ranges). Reported too: BARO over the whole time
after the fault, as published; the shift of the mean in standard deviations of equally long stretches; everything at 30 seconds.

**Question 1, is the repair better than what is shipped? Pass, both:**
1. the right service is among the first three more often, and the 95% interval of the lead is above zero. The interval is over kinds of case (system, service, fault), because repeats of one fault are not independent (lesson of EXP-053);
2. it is not worse in any of the four judged sets.

**Question 2, is it good enough to offer an answer with minutes of history? Pass, all four:**
1. right among the first three for at least 70%;
2. at least three times what a random order gets;
3. and 4. neither the z-score nor BARO is ahead with an interval that is all on their side.

**Practice** (about 45 scores and time spans were looked at):

| Score, 60 seconds | RE1-OB, 125 faults: first | first three | Test plant HAI 22.04, 58 attacks, 20 minutes of history: first | first three |
|---|---|---|---|---|
| **Repaired** | 66% | 89% | **39** | **49** |
| As shipped | 47% | 70% | 40 | 50 |
| Largest z-score | 80% | 93% | 24 | 41 |
| Shift of the mean | **88%** | **98%** | 22 to 27 | 31 to 33 |
| BARO | 47% | 93% | not computed | not computed |

With the full history of days the repair changes nothing on HAI 22.04: 49 and 54 of 58, the same as before.

**Said in advance:**
- On the practice computers the z-score and the shift of the mean are better than the repaired score. On the plant they are far worse. The product has one score for both, so the repaired one is tested. Question 2 can well fail for this reason.
- The test plant data were used before (EXP-042). They are only a check that the repair does no harm.

**What follows:** if question 1 passes, the repair goes into `pilot rank`. If question 2 passes too, `pilot rank` also gives an order for events up to 2 hours when the history is too short for its usual method, and says so. If question 1 fails,
nothing changes.

**FREEZE RECORD, 2026-12-23 (before any test set was downloaded):** `src/chronoscope/spacecraft/short_history.py` and `plant_score(..., by_range=True)` in `short_faults.py`.

**Result, run once.** 430 judged faults in two systems not used before, none left out, 6 to 12 minutes of history. A random order has the right service among the first three for 16%.

| Score, 60 seconds | First | First three | Lead of the repaired score in the first three (95% interval) |
|---|---|---|---|
| **Repaired** | 60% | **88%** | |
| As shipped | 33% | 57% | +31 points (25 to 37) |
| Largest z-score | 76% | 93% | -5 (-8 to -3) |
| Shift of the mean | 76% | 91% | -3 (-6 to -1) |
| BARO, as written in the plan | 48% | 83% | +4 (0 to +9) |
| BARO over the whole time, as written in the plan | 28% | 71% | +17 (11 to 23) |

| First three | RE1-SS, 125 | RE1-TT, 125 | RE2-SS, 90 | RE2-TT, 90 | RE2-OB, 90 (not judged) |
|---|---|---|---|---|---|
| **Repaired** | 97% | 76% | 98% | 81% | 100% |
| As shipped | 70% | 30% | 98% | 34% | 96% |
| Largest z-score | 100% | 87% | 98% | 86% | 94% |

At 30 seconds: repaired 66% and 90%, shipped 38% and 67%, z-score 74% and 91%.

- **Question 1: PASS.** The lead is clear, and the repaired score is not behind in any set. The gain is on RE1-SS and on Train Ticket; on RE2-SS there was nothing to gain in the first three.
- **Question 2: FAIL,** mark 3. 88% is above the 70% that was asked, and more than five times chance, but the z-score is ahead with an interval that is all on its side.

**A correction found after the run:** BARO was recomputed too simply. The published program first turns memory into megabytes and drops channels that hardly ever change. With that, BARO gets 80% and 93% in 60 seconds, and 71% and 89% over the
whole time (on RE2-TT 61% and 79%; 67% and 82% are published). So the published method is ahead of the repaired score too, and mark 4 was met only because of the simpler version. The verdict stays the same. It is the same weakness
as in our score: without its preparation, BARO depends on the units.

**Checked afterwards, on data used before,** repaired against shipped: HAI 22.04 the same (49 and 54 of 58); HAI 23.05 the same with the exact start, and with a start marked a minute late 28 instead of 30 right early answers, first
answers 39 instead of 40 of 51; ship engine the same (13 of 13 with the load allowed for); ESA Mission 1 the same (46 of 46).

**What it means:** with a history of days the repair hardly changes an order. It matters when the store is new and for channels that hardly ever moved before. On computer systems, simple comparisons order better than ours; on the test
plant with 20 minutes of history it is the other way round (first: z-score 24 of 58, ours 39). Why: a computer fault lifts a noisy level and keeps it there, while the plant's channels jump or move in ways the average does not show.

**Next:** a score that knows which of the two kinds of channel it looks at, chosen on the used sets and tested on RCAEval's RE3 (90 faults in the program code, not opened) and on a second plant.

---

## EXP-053: A trouble that keeps coming back: what is unusual just before every return?

**Date:** 2026-12-23
**Status:** COMPLETE: FAIL. The named part was among the first three channels for 8 of 19 problems; 10 were needed. `pilot rank` as it is also gets 8. In practice it was 47 of 70 against 20. Plan and code were pushed (02f80ec) before the
measurements of the test years were opened; run once. Nothing changes in the product.

**Why:** EXP-052 failed because most returning troubles last for minutes and are gone in between. A team often knows the times of all the returns: the same alarm, again and again. `pilot rank` can use only one of them.

**Data:** the two wind farms of EXP-052 (CC BY 4.0, Cubico Sustainable Investments), 10-minute averages.
- *Practice, used before:* Kelmarsh and Penmanshiel, problems that began before 2023.
- **Test, once:** Penmanshiel in 2023 and 2024, published later as a record of its own (zenodo 16807304). 29 problems on 11 turbines in the stop log (20 gear, 5 pitch, 4 wind sensor).

**Same farm, new years.** The turbines, their sensors and their controller are the ones of the practice, so a pass says that it works again there, not that it works on another machine. January 2023 is missing for ten of the turbines, and
2024 for nine.

**A problem:** forced stops of a turbine for the same part, at most 7 days apart, at least two of them half an hour apart. Stops closer than that count as one. The history is the year before the first stop. Only samples with more than
20 kW count. Left out, and reported: problems with less than 60 days of such samples before, or fewer than two returns with such a sample in the last half hour.

**Read so far of the test years:** the stop logs. The measurements are downloaded, not opened. For problems at the start of 2023 the history is in 2022, which was used.

**Score under test, every return:**
1. each channel is predicted from all the others by a ridge regression on the history (ridge 0.01);
2. for each return, the largest error in the half hour that ends with the stop is compared with all half hours of the history: its rarity is -log10 of the share that reaches it;
3. a channel's score is the mean rarity over the half of the returns in which it was rarest, because a trouble does not show every time.

**Compared with:** the same for the last return alone; `pilot rank` as it is, with the half hour before the last return marked as a short event; the first score without the other channels.

**Right:** one of the first three of 47 channels belongs to the part named in the stop log (channels per part as in EXP-052).

**Pass, all five:**
1. right for at least half of the problems;
2. at least 3 more than `pilot rank`;
3. that many by a random order with a probability below 1%;
4. that many with a probability below 1% if the same parts came first as often as at the same pattern of times on healthy stretches (up to 3 per problem);
5. that many with a probability below 1% if they came first as often as at the stops for *another* part. A stop moves many channels by itself, so this is the hardest control.

With fewer than 10 usable problems the result is called inconclusive, whatever it is.

**Practice, 70 usable of 121 problems** (about 45 variants were looked at: five to eight strengths of the ridge, 10, 30 and 60 minutes, four ways to combine the returns; every ridge from 0.0001 to 0.03 gave nearly the same):

| Score | Right, of 70 | On healthy stretches | At stops for another part |
|---|---|---|---|
| **Every return** | **47** | 17.9 | 8.6 |
| The last return alone | 37 | 16.1 | 7.6 |
| `pilot rank`, last return | 20 | 14.8 | 11.5 |
| Every return, each sensor alone | 30 | 13.0 | 9.4 |

**Said in advance:**
- The variant was chosen on these practice years, so expect less than 47 of 70.
- The stop messages come from the turbine's controller, which reads some of the same sensors. Right means that the ranking points at the part that the controller named, from 10-minute averages. It does not prove the cause.
- Problems of one turbine are not independent, so the probabilities are too small by an unknown amount.

**What follows:** if it passes, `pilot rank` gets a way to name several times of the same trouble: a new option, so today's results stay as they are. If not, nothing changes.

**Result, Penmanshiel 2023 and 2024, run once.** 19 of the 29 problems were usable (13 gear, 3 pitch, 3 wind sensor), on 9 turbines, with 57 healthy patterns:

| Score | Right, of 19 | First channel | that many by a random order | On healthy stretches | as many, if it were like them | At stops for another part |
|---|---|---|---|---|---|---|
| **Every return** | **8** | 5 | 15% | 5.3 | 13% | 1.9 |
| The last return alone | 9 | 7 | 6% | 5.4 | 6% | 1.8 |
| `pilot rank`, last return | 8 | 6 | 15% | 3.9 | 3% | 1.4 |
| Every return, each sensor alone | 10 | 7 | 2% | 6.0 | 3% | 3.4 |

Only mark 5 is met: FAIL. By part, every return: gear 5 of 13, pitch 3 of 3, wind sensor 0 of 3. In 7 of the 11 misses the part came fourth to sixth.

**Checked afterwards (later looks on opened data, not the test):** 17 of the 47 right answers in practice came from two turbines (11 of 13 and 6 of 7), where the same fault returned for years. The practice counted one fault many times,
and one variant of about 45 was chosen on it. With more than four returns the practice gave 16 of 22, against 3 for `pilot rank`; the test has 8 such problems, 2 right.

**What it means:** comparing all the returns is not shown to help. The gap between practice and test is the reason for the rule that only unused data count. Three attempts with 10-minute averages (EXP-051 to 053) did not reach half, and
the last two were no better than what is there. More variants on such averages are not worth the time.

**Next to try:** the same question with a sample every second or minute and a repair report instead of the controller's message, and one problem per turbine and part in the count.

**Code:** `src/chronoscope/spacecraft/returning.py`.

---

## EXP-052: Problems that came back over days, seen as a whole: what should each sensor read, given all the others?

**Date:** 2026-12-23
**Status:** COMPLETE: FAIL. The named part was among the first three channels for 9 of 31 problems; 16 were needed. `pilot rank` on the last day also gets 9, and about 6 come up on healthy stretches. Plan and code were pushed (f1b03ba)
before the measurements of the test farm were opened; run once. Nothing changes in the product.

**Why:** `pilot rank` looks at the first day of a long event only, and that pointed at the failed part in 1 of 24 slow failures (EXP-051). The scoreboard asks for an order that is right for at least half, and for at least 3 more than
`pilot rank` on the last day, on failures not used yet.

**Data:** two wind farms with 10-minute averages and the log of every stop, CC BY 4.0, Cubico Sustainable Investments.
- *Practice:* Kelmarsh (zenodo 16807551), 6 turbines, 2016 to 2024: 14 problems.
- **Test, once:** Penmanshiel (zenodo 8253010), 14 turbines, 2016 to 2022: 41 problems (17 wind sensor, 15 gear, 8 pitch, 1 generator bearing), half of them shorter than 3 days.

**A problem:** at least two forced stops of a turbine for the same part, at most 3 days apart, a day or more from the first to the last. The stop message names the part; the event is the time from the first stop to the last. The history is
the year before it. Only samples with more than 20 kW count, before and during the event. A problem with less than 60 days of such samples before it, or less than 6 hours during it, is left out; the number is reported.

**Read so far of the test farm:** the stop logs and the sensor list. Its measurements are downloaded, not opened.

**Score under test, given the others:** each channel is predicted from all the other channels by a ridge regression on the history (ridge 0.1 on standardised channels). The score is the root mean square of what is left over in the whole
event, in standard deviations of the same in the history. It needs no setting. A sensor that scatters without a shift of its average counts too.

**Compared with:** the mean of the whole event as in EXP-051, with and without the load (power, outside temperature) allowed for; `pilot rank` on the first day and on the last day of the event; the largest z-score. All see the same samples.

**Right:** one of the first three of 47 channels belongs to the part that was named (gear oil: 5 channels, pitch: 9, or 3 if the log names one axis, wind sensor: 3, generator bearing: 2).

**Pass, all four:**
1. right for at least half of the problems;
2. at least 3 more than `pilot rank` on the last day;
3. that many by a random order with a probability below 1%;
4. that many with a probability below 1% if the same parts came first as often as on healthy stretches: up to 3 per problem, equally long, from the same turbine before it, at least a week from every stop for a part.

**If it passes:** before it goes into `pilot rank`, the same order is compared with today's on the ESA events longer than a day (used data). It must not lose any there.

**Practice** (about 50 variants were looked at: the mean or the scatter, the whole event, its last half or last day, three strengths of the ridge, with and without the load; the differences between the better ones are small):

| Score | Kelmarsh, 11 usable | EXP-051's farms B and C, 24 | EXP-051's farm A, 12 |
|---|---|---|---|
| Given the others | 3 | 15 | 1 |
| Mean of the whole event | 2 | 12 | 1 |
| `pilot rank`, last day | 0 | 10 | - |

**Said in advance:**
- A pass is unlikely. On Kelmarsh, the farm with the same kind of turbine, it is right for 3 of 11. Most problems there are wind sensors that fail for minutes, which 10-minute averages hide.
- The stop messages come from the turbine's own controller. It reads some of the same sensors, so this is not an independent finding of the cause, and a message can name the part that noticed and not the part that broke.
- The 41 problems are 21 pairs of a turbine and a part: several are the same fault that came back later, so they are not independent, and the two probabilities are too small by an unknown amount.

**Result, Penmanshiel, run once.** 31 of the 41 problems, on 9 turbines, had enough samples (17 wind sensor, 8 gear, 6 pitch), 93 healthy stretches:

| Score | Right, of 31 | First channel | that many by a random order | Expected from healthy stretches | as many, if it were like them |
|---|---|---|---|---|---|
| **Given the others** | **9** | 5 | 41% | 6.4 | 16% |
| Mean of the whole event | 2 | 2 | 99.9% | 4.0 | 93% |
| The same, load allowed for | 3 | 0 | 99.5% | 5.9 | 95% |
| `pilot rank`, first day | 3 | 1 | 99.5% | 5.7 | 95% |
| `pilot rank`, last day | 9 | 5 | 41% | 6.4 | 16% |
| Largest z-score | 2 | 1 | 99.9% | 8.5 | 99.9% |

None of the four marks is met: FAIL. By part, given the others: gear 3 of 8, pitch 2 of 6, wind sensor 4 of 17. No score is better than chance here.

**Checked afterwards (a later look on opened data, not the test):** do the sensors of the named part show anything in the last running hour before a stop? 254 of the 443 stops have such an hour. In 110 of them one of these sensors was
further from what the others say than in 99% of ordinary hours. In 19 of the 31 problems this was so before no stop at all. In the 12 others the named part still came first three only 3 times, so the order is weak there too.

**What it means:** most of these troubles last for minutes (half of the stops are over within 2) and the turbine runs normally in between. An average of 10 minutes hides them, and an average of days hides them more. The 15 of 24 on the farms of EXP-051 were for failures that
grow; they are used data and stay a sign, not a result. The two kinds of long trouble need different answers: growing ones a comparison of the whole time, returning ones a comparison of the moments of trouble with the time between them.

**Next to try, on data not used yet:** put the channels in order by what is unusual at *every* return of a problem and not between the returns (done in EXP-053). The years used here are now for practice only.

**Code:** `src/chronoscope/spacecraft/long_events.py`.

---

## EXP-051: Which part failed? Real failures that built up over days or weeks on wind turbines

**Date:** 2026-12-23
**Status:** COMPLETE: FAIL. The failed part was among the first three channels for 11 of 24 failures; 12 were needed, and allowing for the load was no better than leaving it (12). Both are well above chance. `pilot rank` as it is
got 1 of 24, because it looks at the first day of a long event only. Plan and code were pushed (cfdeb73) before the run; run once.

**Why:** the load allowed for (EXP-047) passed on one ship engine, with faults made on purpose, in windows of half an hour. The scoreboard asks for another machine with real wear, and events longer than 2 hours are not covered at all.

**Data:** CARE to Compare (zenodo 15846963, CC BY-SA 4.0): real wind turbines, about a year of history each, one average every 10 minutes. Each failure has a stretch of days or weeks before it that the authors call the event, and
a short description of what failed.
- *Practice:* farm A, 12 failures, 47 ranked channels.
- **Test, once:** farms B and C. All 6 failures of B (53 ranked channels) and the 18 of 27 in C whose description names a part that has sensors of its own (223 ranked channels). Left out in C: missing covers, communication faults,
  a safety check, an unknown cause.
**These farms are not new:** the alerts of EXP-037 and EXP-038 ran on them. Which channel comes first was never looked at. PRONTO (zenodo 1341583) was considered first and dropped before its fault data were looked at: 7 staged faults
and about 6 hours of history.

**Read so far of the test farms for this question:** failure descriptions, dates and sensor lists. The sensors of each part are written in `PARTS` in `spacecraft/turbine_parts.py`.

**Score under test, load allowed for:** wind speed, power and outside temperature are the operating condition and are not ranked. Each other channel is predicted from them by a quadratic fit on the normal past. The score is the mean of
what is left over in the event, in standard deviations of the same mean over equally long stretches of the past. Only averages are used, no angles or counters, and only samples in normal operation (the turbine's own status); if fewer
than a day of the event is normal, all its samples count.

**Compared with:** the same without the fit; `pilot rank` as it is, which looks at the first day of a long event; the largest z-score.

**Right:** one of the first three channels belongs to the part that failed.

**Pass, all four:**
1. right for at least 12 of 24;
2. that many by a random order with a probability below 1%;
3. that many with a probability below 1% if the same parts came first as often as they do on the 40 healthy recordings of these farms;
4. at least 3 more than each of the three other scores.

**Practice, farm A** (about 40 variants were looked at: windows of a day, three days or the whole event, a memory for slow warming, two ways to scale; none was clearly better than this one):

| Score | Right, of 12 | expected from healthy recordings |
|---|---|---|
| Load allowed for | 3 | 1.4 |
| Without the fit | 1 | 0.5 |
| As shipped | 1 | 1.4 |
| Largest z-score | 0 | 0 |

It found the transformer and both generator bearings, none of the 6 hydraulic and 3 gearbox failures. Farm A has one or two temperatures for those.

**Said in advance:** after this practice a pass is unlikely. The test is run anyway, because farms B and C have more sensors on the failed parts, and because users need to know whether the ranking can be used for slow wear. Some of the
failures in C are broken electronics or cables, which may give no sign days before. The lists of parts are our reading of short descriptions.

**What follows:** if it passes, `channels.operating` works for events longer than 2 hours too. If not, the product keeps its limit, and the guide says that slow wear over weeks is not covered.

**Result, farms B and C, run once:**

| Score | Right, of 24 | First channel | that many by a random order | Expected from the healthy recordings | as many, if it were like them |
|---|---|---|---|---|---|
| **Load allowed for** | **11** | 8 | 0.6% | 4.9 | 0.3% |
| Without the fit | 12 | 9 | 0.1% | 5.0 | under 0.1% |
| As shipped, first day of the event | 1 | 1 | 99.8% | 3.9 | 98.9% |
| Largest z-score | 10 | 6 | 1.9% | 5.0 | 0.8% |

Marks 2 and 3 are met, 1 and 4 are not: FAIL. Right for the converter, the main bearing (2 of 3), a hydraulic pump, the pitch axis and its encoder, a cooling water valve, both battery faults and the current measurement. Wrong for both
gear oil faults with a named pump or valve, two of three hot transformer cells, a motor fan and a slip ring.

**What it means:** over whole weeks the weather evens out, so the fit on the load adds nothing here, unlike in the half hour windows of EXP-047. The simple mean of the whole event was as good.

**Checked afterwards (later looks on opened data, not the test):** the shipped score on the *last* day of the event is right for 10 of 24, the mean of that day alone for 12, the mean of the first day for 5. So the shipped score is not
broken; it looks at a day on which little had happened yet. The report now warns when an event is longer than a day, and the guide says to mark the last day.

**For the next plan:** the mean of the whole event as the order for events longer than a day, on failures not used yet. It has to be right for at least half, and at least 3 more than the shipped score on the last day.

---

## EXP-050: Several channels together, two samples in a row, on 11 years of ESA Mission 1

**Date:** 2026-12-23
**Status:** COMPLETE: FAIL. Very few false alarms (3 in 11 years, where today's alert gives 446), but it found only 12 of 79 anomalies and 32 were needed. Plan and code were pushed (a16ba17) before the run; run once.

**Why:** EXP-049 found the faults but alarmed on lost readings: one frame in which four sensors read 0. So a channel must now lie beyond the threshold for two samples in a row.

**Rule under test:** as in EXP-049 (10.5 standard deviations from the mean of everything before, three channels within 10 minutes, the next alarm after an hour without), plus two samples in a row. `spacecraft/together.py`.
On the data of EXP-049, now used, it found 5 of 5 staged and 4 of 7 real faults, with 0.6 alarms a week in flight.

**Data:** ESA Mission 1, all channels, 2001 to 2013. The first year is history. April 2006 to December 2007 is left out, because the rule was chosen on it (there: 7 of 15 anomalies, 5 of 10 expected operations, no other alarm).
**These data are not new:** they were used for the ranking, for causes and for other live alerts (EXP-012, 015, 025). This rule and its settings have never been run on these years.

**Counting:** an anomaly on ESA's list is found if an alarm comes from 1 minute before its start to its end (at least 1 hour, at most 24 hours after the start). An alarm outside every labelled event is an *other alarm*, also if
it was something real that ESA did not label. An alarm in an operation that ESA expected (a "Rare Event") counts neither way.

**Pass, all five:**
1. at least 40% of the anomalies found;
2. at least 80% of the alarms outside expected operations fall into an anomaly;
3. at most one other alarm a month;
4. as many anomalies by luck with a probability below 1%;
5. at most a tenth of the other alarms of today's live alert.

**Also reported:** one sample instead of two, any single channel, the shipped rule both ways; and the same on ESA Mission 2, where most labelled events are expected operations and only about ten anomalies come after the first year.

**Said in advance:** it will miss anomalies that move one or two channels or move slowly, so a pass means few false alarms and a part of the anomalies, not all of them.

**What follows:** if it passes, live mode gets this alarm next to the alert for single channels.

**Result, run once** (76 channels with data, February 2001 to December 2013 without the left-out months):

| Rule | Anomalies found, of 79 | Other alarms | a month | Alarms that fall into an anomaly | Expected operations noticed, of 47 |
|---|---|---|---|---|---|
| **Two in a row, three channels together** | **12** | **3** | 0.02 | 86% | 21 |
| One sample, three together | 15 | 3 | 0.02 | 87% | 21 |
| Two in a row, any channel | 21 | 24 | 0.18 | 61% | 22 |
| One sample, any channel | 35 | 693 | 5.2 | 7% | 26 |
| Shipped, any channel (today) | 43 | 446 | 3.4 | 14% | 25 |
| Shipped, three together | 8 | 19 | 0.14 | 42% | 20 |

Mark 1 is missed by far (15% found, 40% needed). Marks 2 to 5 are met. It found 9 of the 29 anomalies that ESA lists on ten channels or more, 3 of the 49 on three to nine channels, and not the one on two.
44 of the 79 never take any channel beyond 10.5 standard deviations, and about 14 more do so for a single sample only.

**ESA Mission 2, reported only** (90 channels, 2.5 years after the first): no rule found any of its 10 anomalies, neither this one nor today's. Other alarms: 0 for this rule, 7 for today's. It noticed 136 of 436 expected
operations, today's 95.

**What it means:** few false alarms and many faults found do not come together with these rules. The left-out months (7 of 15) had promised more than the other years gave. Live mode does not get this alarm.

**One more look, planned after this result:** the repaired alert for single channels (EXP-049) is run on the same years with `--repaired`. It goes into live mode in place of today's rule if it finds at least 39 of the 79 anomalies
(today: 43) with at most half of today's 446 other alarms. This is a check before a repair, not a proof that the alert works.

| Rule | Anomalies found, of 79 | Other alarms | a month | Alarms that fall into an anomaly |
|---|---|---|---|---|
| **Repaired, any channel** | **43** | **147** | 1.1 | 31% |
| Shipped, any channel (until now) | 43 | 446 | 3.4 | 14% |
| Repaired, three together | 8 | 19 | 0.14 | 42% |

The condition is met: a third of the other alarms, and as many anomalies (42 are the same ones). 26 of the 43 came within 10 minutes of the labelled start, half within 5. So many by luck is practically impossible if other alarms
are spread evenly over the years, which was not checked. The rule was not chosen on ESA's data, but the question was asked after seeing the first table, so this counts as a good sign and not as a pass.
It is the mark for the next plan: at least 40% of the anomalies with at most one other alarm a month, on a satellite not used yet.

---

## EXP-049: A live alarm for several channels that change together, on a real small satellite (EIRSAT-1)

**Date:** 2026-12-23
**Status:** COMPLETE: FAIL. It found 5 of 7 real faults within a minute, but gave 3.7 alarms a week in flight where 1 was allowed. Plan and code were pushed (8090d95) before the real faults and the flight data were
opened; run once.

**Why:** the live alert has no pass on real machines. It looks at one channel at a time, and one channel out of a hundred does something new on many days. A fault or a restart of a satellite usually moves several channels at once.

**Data:** EIRSAT-1 (zenodo 15256385, CC BY 4.0), Ireland's first satellite, a CubeSat with about 200 housekeeping channels. Three parts:
- *Mission test on the ground*, 20 days, five faults staged to train operators: practice.
- *Thermal vacuum test*, 19 days, real faults: the battery stopped answering (a damaged solder joint) and the radio's data bus failed. Labelled by the satellite's team. **Test.**
- *Flight*, December 2023 to March 2024, no anomaly reported by the team. **Test for false alarms**, on the main housekeeping frames (about 90 channels, a frame every 50 seconds).

**Read so far of the test parts:** column names, clocks, labels, the team's paper, and the first two rows of three files.

**Rule under test:** a channel tells when a sample lies more than 10.5 standard deviations from the mean of all its earlier samples (the threshold of EXP-034, set there on other data; at least 1,000 samples, told once per 250).
An alarm is three channels that tell within 10 minutes; the next one needs an hour without such a moment.

**Faults:** labelled rows less than 2 hours apart are one fault: 7 in the thermal vacuum test. Found: an alarm from 1 minute before the first labelled row to 1 hour after it.

**Pass, all four:**
1. at least 4 of the 7 real faults found;
2. that many by luck with a probability below 1%, given how often the rule alarms in the rest of that recording;
3. at most one alarm a week in flight, after the first 14 days, counting only time with received frames;
4. better than today's live alert: at least as many faults found, and fewer alarms in flight.

**Also reported:** the same with any single channel; the shipped rule both ways; and a repaired version of it (`change_alert.py`), which ignores changes smaller than one step of a sensor and watches counters by how fast they rise.

**Practice:**

| Rule | EIRSAT-1 staged faults, found of 5 | other alarms, 16 days | ESA Mission 1, 2006 to 2007, found of 25 | other alarms, 21 months |
|---|---|---|---|---|
| Threshold, three channels together | 4 | 11 | 14 | 0 |
| Threshold, any channel | 4 | 56 | 14 | 264 |
| Shipped, any channel (today) | 0 | 100 | 14 | 195 |
| Shipped, three together | 4 | 21 | 10 | 6 |
| Repaired, any channel | 2 | 60 | 14 | 39 |
| Repaired, three together | 4 | 17 | 10 | 6 |

The threshold was not the first idea: the repaired rule was written first, and the simple one was better with three channels together. Thresholds of 5 to 10.5 and two to four channels gave similar counts. Most other alarms in the
EIRSAT-1 practice are restarts and mode changes by the test team. The missed staged fault is a battery that ran low slowly.

**Said in advance:** a fault that moves one or two channels, or moves slowly, cannot be found this way. Seven faults of two kinds are few, and they repeat. Several begin right after a pause in the data. In a commissioning
phase the team switches things on for the first time, and every alarm in flight counts as false here even if it was such a moment.

**What follows:** if it passes, live mode gets this alarm. If not, nothing changes. The repaired single-channel rule replaces the shipped one only if it finds at least as many faults here with fewer alarms in flight.

**Result, run once:**

| Rule | Real faults found, of 7 | that many by luck | Other alarms, 17 days on the ground | Alarms a week in flight (8.6 weeks of frames) |
|---|---|---|---|---|
| **Threshold, three channels together** | **5** | under 1 in a million | 9 | **3.7** |
| Threshold, any channel | 4 | 0.5% | 49 | 14.3 |
| Shipped, any channel (today) | 5 | 1.0% | 95 | 11.9 |
| Shipped, three together | 5 | under 1 in 100,000 | 20 | 2.6 |
| Repaired, any channel | 5 | 0.1% | 62 | 11.8 |
| Repaired, three together | 5 | under 1 in 100,000 | 22 | 2.6 |

Marks 1, 2 and 4 are met, mark 3 is not: FAIL. All five alarms came within a minute of the first labelled row. The two missed faults are the radio bus in one of its repeats, and the battery and radio bus together in a stretch
where similar faults had come before.

**Why the false alarms:** 26 of the 32 alarms in flight come from the same four solar panel temperature sensors. In a single frame all four read 0, and the next frame is normal again: a lost reading, not a change of the satellite.
Of the other six, three are restarts of a payload, one a payload's settings changed, one the power currents and one the radio and attitude modes.

**The repaired rule** met its own condition, but narrowly in flight (101 alarms against 102). On the ground it gave 62 other alarms against 95, on ESA Mission 1 39 against 195, with the same faults found.

---

## EXP-048: Two real satellites followed live, NOAA's GOES-18 and GOES-19

**Date:** 2026-12-23
**Status:** Part 1, the delay: PASS on all three marks. Part 2, a week of solar flares: FAIL, 18 of 48 in the first three where 24 and more than the z-score's 23 were needed. Plan and code were pushed before the live run and before any of the flares that count.

**Why:** every test so far replayed recordings. Nothing measured how old real data are when they arrive, or tried the ranking on events that had not happened yet.

**Data:** NOAA publishes about 114 channels of two satellites (X-rays, extreme ultraviolet, magnetic field, particles), one sample every 1 or 5 minutes, free and without a login. `scripts/goes_feed.py` appends
every new sample to a CSV that `pilot watch` reads. NOAA also lists the solar flares it sees, with their start.

**Part 1, the delay (one live run of 40 minutes, `goes_feed.py` and `pilot watch --interval 15` side by side, three times marked by hand).** Pass (all three):
1. channels with a sample every minute: a sample is at most 5 minutes old when it arrives here, in 95% of cases;
2. from the moment the data of a marked time are in the feed file to the written report: at most 60 seconds, for all three;
3. every sample older than 10 minutes is in the store with the same value: none missing, none different.

**Part 2, solar flares that have not happened yet.** All flares on NOAA's list that begin between 2026-12-23 06:00 and 2026-12-30 04:00 UTC. A flare is a real event on real satellites that nobody staged. Right: one of
the first three channels is an X-ray channel (4 of 114). Score: as `pilot rank` orders short events, with the data up to 10 minutes after the start that NOAA gives; the past is everything since 16 December. Pass (all
three, with at least 8 flares): right for at least half; chance below 1%; more often right than a z-score. Also reported: 2, 5 and 30 minutes, and how often 100 ordinary moments would bring an early answer.

**Practice, the 13 flares of 18 to 22 December (each with only 2 to 7 days of past):** right after 10 minutes 9, z-score 5; after 5 minutes 4 and 3; after 30 minutes 4 and 6. These are weak flares, class B.
So half is not a safe bar.

**Said in advance:** NOAA's list is made from the same X-ray sensors, so this asks whether ChronoScope finds the channel that the experts used, among 114. NOAA knows a flare's start only some minutes later; the
delay of its list is not counted. Quick-look values can be corrected later, and the last value is used.

**What follows:** the feed and its mapping file stay as an example of live use whatever the result. Nothing in the ranking changes.

**Result of part 1 (2026-12-23, 05:04 to 05:45 UTC, one run): PASS.**

| Mark | Needed | Measured |
|---|---|---|
| 1. Age of a sample on arrival, 1-minute channels | at most 5 minutes in 95% of cases | 95% within 4 min 5 s; middle 3 min 15 s, from 2 min 7 s to 4 min 50 s (1,170 samples) |
| 2. From the data in the feed file to the report | at most 60 s, three times | 9, 11 and 12 s |
| 3. Samples lost or changed on the way into the store | none | 0 missing, 0 different, of 442,151 |

The 5-minute channels were older: middle 7 min 57 s, longest 8 min 56 s (670 samples). So a report came about 3 to 4 minutes after the end of the marked time, and nearly all of that wait is before the data
reach ChronoScope. Mark 2 counts from the first sample at or after the end of the marked time; channels that arrive later are added by an update of the report.

**What the live run showed that replayed files had not:** the channels arrive minutes apart, so every report was updated again and again, and each update would have been sent as a message: 18 for three marked times.
A message about late data is now sent only when the first channel changes, or which of the first three stand out (DEC-050). On the same answers that gives 5 messages. Counted afterwards from the recorded answers.

**Also seen:** one of the three marked times brought an early answer at 3.53, just above the 3.29 level, for a proton channel. Nothing is known to have happened then. Four minutes after the end the channel's next
sample was in and the score was below the level again, 3.23. Three marks are too few for a rate; part 2 counts early answers at 100 ordinary moments.

**Result of part 2 (2026-12-30, run once): FAIL.** 48 flares, 33 of class B and 15 of class C. 114 channels, 888,681 samples since 16 December. The run used the code that was pushed with the plan (123509b).

| X-ray channel among the first three, of 48 | After 2 min | 5 min | **10 min (the mark)** | 30 min |
|---|---|---|---|---|
| Short-event score of the plan | 13 | 19 | **18** | 15 |
| z-score | 6 | 13 | **23** | 21 |

| Mark | Needed | Measured | |
|---|---|---|---|
| Right after 10 minutes | at least 24 of 48 | 18 | missed |
| Chance of doing as well by luck | below 1% | below 0.001% (luck finds about 5) | met |
| Against the z-score | more often right | 18 against 23 | missed |

At 23 of 100 ordinary moments a channel reached the level of an early answer. On the test plant it was 3 (EXP-046).

The feed has no gap in the week. NOAA itself gave no extreme-ultraviolet values of GOES-19 for 20 hours on 22 December. NOAA's list holds only 7 days, so the saved lists were joined.

**Looked at afterwards (not a test; these flares are used up):**

- **Weak flares are missed.** Class C 11 of 15, class B 7 of 33; z-score 13 and 10. Of the 32 flares stronger than two thirds of the earlier ones 16 were right (z-score 22), of the 16 weaker ones 2 (z-score 1).
  The score asks how rare a move is, and the past already held 19 to 66 other flares.
- **The missed ones are often still on the Sun.** In 36 of 48 one of the first three is an X-ray or an extreme-ultraviolet channel, both of which look at the Sun; z-score 28, luck about 21. The plan counted X-ray channels only.
- **Today's `pilot rank`,** which takes out what the other channels explain (DEC-057, decided during this week): 26 of 48, class C 13 of 15, class B 13 of 33. The z-score has 23. The two differ on only 5 flares, so this is no proof of being better.

**What it means:** as shipped before 24 December, the ranking was worse than a z-score at this job. Today's version is about level with it. Early answers are not reliable on a source like this one, where particle and ultraviolet
channels are restless.

**What to beat:** 26 of 48, and more than the z-score, on flares that have not happened yet; at most 10 of 100 ordinary moments with an early answer.

---

## EXP-047: Slowly growing faults on a real ship engine, with and without allowing for its load

**Date:** 2026-12-23
**Status:** COMPLETE. Question 1: FAIL, the shipped score is right for 6 of 13 runs. Question 2: PASS, with the load allowed for it is right for 13 of 13. Plan pushed (6d68f6e) and code frozen (bedddf3) before
the fault recordings were opened; run once. A team can now name its operating condition channels (DEC-049).

**Why:** EXP-046 ended with slow, small faults as the weak spot, and all plant data so far came from one plant. A machine whose load changes adds a second problem: every channel moves with the load, so the
past is full of large moves and a slow fault looks small beside them.

**Data:** Marine Engine Fault Dataset (zenodo 19857425, CC BY 4.0): a real marine diesel on a test bench, about 70 channels, one sample every 2 seconds, faults made physically and growing gradually. 13 runs at
fixed load have a normal part (28 to 111 minutes) and a labelled faulty part (66 to 129 minutes): air filter clogging (4), air cooler fouling (4), cooling-water pump cavitation (2), turbine degradation (3). The two
nozzle recordings have no normal part and are left out. **Read so far:** the README, the file index, the channel list, the clock and label columns, and the normal reference recording (14 hours of changing load).

**Scores.** The two channels that the authors file under "operating / load", Engine Speed and Water Brake Weight, are the operating condition and are not ranked.
- **A, as shipped:** `short_faults.plant_score` on the channels as they are.
- **B, load allowed for:** each channel is predicted from the operating condition by a quadratic least-squares fit on the past. On what is left over, B is the larger of `plant_score` and the *late shift*: the
  mean of the second half of the window minus the mean of the 30 minutes before the start, as a rarity among equally long stretches of the past.
- **Z:** largest z-score of the channel in the window. Also reported: the late shift alone, and A with the late shift added but without the load fit.

**Past of a run:** the reference recording, the normal parts of the other 12 runs, then the run's own normal part. Stretches that touch the join between two recordings are left out. The dates of the runs are not
published, so parts of this past may have been recorded after the fault. No sample after the end of the window is used from the run itself.

**Window:** from the first sample labelled as faulty to 30 minutes later, what `pilot rank` does when no end is given. Also reported: 10 and 60 minutes.

**Right:** one of the first three channels belongs to the faulty part. The lists were written from the README's description of how each fault was made:
- *Air filter:* Compressor Filter Loss, Charge Air Press., Charge Air IC Air Temp. In.
- *Air cooler:* Charge Air IC Air Temp. Out, Charge Air IC Cooling Water Temp. In and Out, Charge Air IC Cooling water flow, Loss in Charge Air IC.
- *Cooling-water pump:* Fresh Cooling Water Press., Sea Cooling Water Press., and the four cooling water flows (Engine, LO, Charge Air IC, TCH LO).
- *Turbine:* Turbine Back Pressure, Exh.Gas Temp. Turbine In and Out, TCH Power.

**Question 1, the shipped score on another machine:** passes if A is right for at least 9 of 13 runs and chance gives that many with a probability below 1%.
**Question 2, allowing for the load:** passes if B is right for at least 9 of 13 runs, with chance below 1%, and for at least 3 runs more than A.

**Chosen on:** the reference recording with invented faults (a slow rise over 30 minutes in one channel, 720 per size). The channel was among the first three for A 10%, 26% and 44% at sizes of 2, 4 and 8 times
the spread left after the fit; for B 52%, 84% and 100%. Invented faults touch one channel only and are easier than real ones. The late shift without the load fit did not help on HAI 21.03, 22.04 and 23.05,
where faults are sudden, and is not proposed for general use.

**What follows:** if question 2 passes, a team can name its operating condition channels in the mapping file and `pilot rank` allows for them. If not, nothing is added. Question 1 changes nothing in the product;
its result is reported either way.

**Said in advance:** 13 runs are few, and runs of one fault at several loads are not independent: there are four kinds of fault on one engine.

**FREEZE RECORD, 2026-12-23 (before any fault recording was opened):** `src/chronoscope/spacecraft/operating.py` and `ship_engine.py`. They repeat the practice figures: A 10%, 26%, 44%; B 52%, 85%, 100%. The first
250 samples after a join between two recordings are left out of the past, because the scores look back that far.

**Result, 13 runs, run once. Runs with the faulty part among the first three channels:**

| Score | 10 min | **30 min** | 60 min | First channel, 30 min |
|---|---|---|---|---|
| A, as shipped | 9 | **6** | 5 | 2 |
| B, load allowed for | 12 | **13** | 11 | 9 |
| Z, z-score | 6 | **4** | 3 | 1 |
| Late shift alone, load allowed for | 12 | **13** | 13 | 12 |
| A with the late shift, no load fit | 8 | **8** | 9 | 5 |

Chance gives A's 6 with a probability of 1.8%, B's 13 with less than one in a billion. Question 1 needed 9: FAIL. Question 2 needed 9, and 3 more than A: PASS.

**Checked afterwards (later looks, not the test):**
- Equal scores are put in random order. Over 2,000 orders B is right for 12 or 13 runs (12.3 on average) and A always for 6. The run that depends on it is the turbine at 40% load.
- With only the reference and the run's own normal part as the past, so nothing from other fault days: B 11, A 3 to 6 depending on the order of equal scores (4.8 on average), the late shift alone 13.
- No score reached the 3.29 level in any run, with or without the load, because the past holds only about 27 hours. So there was no early answer either, and none at 100 ordinary moments of the reference
  recording. The report used to say "Nothing stands out" in such a case, which would have been wrong here. It now says that the history is short and that the order still counts.
- `pilot rank` gives the same scores as the experiment on three of the runs. It needs about 4 days of history, more than this set holds, so the reference was repeated to fill the store.

**What this does not show:** the faults were made on purpose, on one engine, at a steady load during the fault. The lists of faulty parts are our reading of the README. The late shift alone did better than B here, but
B was the planned score and also covers sudden faults.

---

## EXP-046: How soon after a fault starts is the ranking right? Tested once on newer attacks at the test plant (HAI 23.05)

(EXP-044 and EXP-045 are the numbers of a separate research study that is not in this file yet.)

**Date:** 2026-12-23
**Status:** COMPLETE: PASS on all four conditions. After 2 minutes 32 of 51 attacks had an answer, 31 of them right. Plan pushed (fd5d4f3) and code frozen (699e213) before the recordings were
downloaded; run once. Live mode now gives this early answer (DEC-048).

**Why:** live mode answers 30 minutes after a marked time when no end is given. By then the operator has often looked already, and in a fault that spreads the first channel is no longer the only odd one.
An answer has to be causal: only samples that exist at that moment may be used.

**Rule E:** after a mark at time T, rank the channels with the data from T to T + 2, 5 and 10 minutes, each when those data are in, with the score `pilot rank` uses for short events (DEC-046). Give a
first answer as soon as the highest score reaches 3.29, the level that already marks a channel as unusual. If that never happens, the answer comes at 30 minutes as now.

**Chosen on data used before.** First answers, "right" = the tampered loop, or a channel ESA labelled, is among the first three:

| Practice | Early answers | Of them right | First answer right, all | At 30 minutes, as now |
|---|---|---|---|---|
| HAI 21.03, 50 attacks | 49 | 48 | 49 | 46 |
| HAI 22.04, 58 attacks | 37 | 33 | 47 | 48 |

At 2 minutes alone, on spacecraft: ESA Mission 1, 118 anomalies: 58 had a channel over the level, 56 of them right. Mission 2, 31 anomalies: 17, all right. At ordinary times an early answer came for 11 of 180 moments
on HAI and 12 of 120 on ESA. When the mark is 10 minutes too early the level keeps most wrong answers back on HAI 22.04 (1 of 58), less so on 21.03 (11 of 50).

**Data:** HAI 23.05 (August 2022), not opened before: 52 attacks in two files, four files of normal operation (249 hours). Read so far: the manual. One attack (A221, on the heater) has no channel of its own in these
files and is left out, so 51 count. Eight attacks change values inside the controller, a kind that no earlier version has; seven of them count. Loops, matching and order of equal scores as in EXP-042.

**Pass (all four):**
1. an early answer for at least half of the attacks;
2. at least 80% of the early answers are right;
3. the first answer is not worse than the one at 30 minutes: 95% CI of the difference in the share right above -0.15 (10,000 resamples of attacks, seed 46);
4. at 100 random ordinary moments (50 per file, no attack within 30 minutes before or after) at most 10 early answers.

**Also reported:** the time of the first answer; right with the first channel; a z-score at 2 minutes; a mark 60 seconds late; the attacks inside the controller apart.

**What follows:** if it passes, live mode writes a first answer by rule E, says that it is early and may change, and writes the 30-minute answer as now. If it does not pass, nothing changes.

**Said in advance:** the same plant a fourth time, so this tests new faults, not a new machine. T is the true start; a person marks later, which the late mark only partly covers. The delay counted is from the
fault to the data being enough; the time until the data arrive comes on top.

**FREEZE RECORD, 2026-12-23 (before any recording of HAI 23.05 was downloaded):** `src/chronoscope/spacecraft/early_answer.py`. Its scores equal `short_faults.plant_score` (unit test). On HAI 21.03 it gives 49 early
answers, 48 right, and 14 early answers at 250 ordinary moments. At 30 minutes it finds 47 right, not 46: the draft behind the table above compared with stretches on a fixed grid.

**Result, HAI 23.05, 51 attacks, run once:**

| Condition | Needed | Got | |
|---|---|---|---|
| Attacks with an early answer | at least half | 32 of 51 (63%), all from the first 2 minutes | met |
| Early answers right | at least 80% | 31 of 32 (97%) | met |
| First answer against the one at 30 minutes | CI above -0.15 | 41 against 42 right; difference -0.02, CI -0.06 to 0.00 | met |
| Early answers at 100 ordinary moments | at most 10 | 3 | met |

Also: the first channel alone was right in 35 first answers, 33 at 30 minutes. A z-score at 2 minutes finds 23 of 51. With the mark 60 seconds late: 30 early answers, all right, 40 right in total.
Inside the controller: 2 of 7 got an early answer, 5 of 7 first answers were right.

**What it does not do:** 19 attacks got no early answer, and only 10 of those were right at 30 minutes. Most of the misses are slow or small changes in the cooling and temperature loops (P1-CC, P1-TC).

**Found afterwards:** the four files of normal operation were not all recorded before the attacks; some are from days after them. So the past that a score was compared with was not strictly the past, although no sample after
the 2 minutes of an attack's own file was used. The plan did not say this, and the earlier HAI tests have the same layout. Repeated with only the recordings made before each test file (a later look, not the test):
30 early answers, 29 right; 41 right against 41 at 30 minutes; 4 of 100 ordinary moments. All four conditions still hold. `pilot rank` gives the same scores as the experiment on the five attacks compared.

---

## EXP-043: An alert for a frozen channel, tested once on ESA Mission 2 and on a metro train's compressor (MetroPT2)

**Date:** 2026-12-23
**Status:** COMPLETE: FAIL on both tests. On ESA Mission 2 only 4 of 13 incidents matched an ESA label on the same channel, and half were needed. On the metro compressor there were few
false alerts, but only 41% of the invented freezes were announced. The rule is not in live mode. Plan pushed (c8c344b) and code frozen (fd6d149) before the test data were opened; each test run once.

**Why:** the live alert cannot see a fault that stays inside the usual range. The plainest such fault is a channel that keeps sending the same number. On a real spacecraft a working
sensor almost never does that for long, because noise moves its last digit. How long is normal differs from channel to channel, so one time limit for all cannot work.

**Rule F, per numeric channel:** count how many samples in a row have exactly the same value. Alert when that count passes 3 times the longest such run in the channel's past, and 10
samples. A run that raised an alert does not join the past. Silent until the channel has 20,000 samples, 30 days and 1,000 changes of value behind it. No labels are used.

**Chosen on data used before:** ESA Mission 1 (14 years, 76 channels). There F raised 76 alerts in 58 incidents (alerts within one hour of each other are one); in 40 of them ESA's engineers
had labelled an anomaly or rare event on that channel at that time, against 0.6% by chance, and 1.3 incidents a year were not labelled. A single limit for all channels gives 34 labelled
incidents and more than 23,000 others at 6 hours, and 5 and more than 4,700 at one day. A channel frozen for a day would have been announced on 56 of 76 channels. On real wind turbines the rule
gives about 0.2 alerts per channel and year without the 30-day condition; a machine that stands still holds its values honestly.

**Test A, spacecraft:** ESA Mission 2, all numeric channels, every sample. It was used before for ranking and causes, never for this question, and nobody has looked at its runs of equal values.
An incident is right when one of its alerts falls inside an ESA label on the same channel. **Pass (all four):**
1. at least 5 incidents, otherwise there is too little to judge and it does not pass;
2. at least half of the incidents are right, and that share is above the 95th percentile of the same incidents moved to random times (1,000 times, seed 43);
3. at most 4 incidents a year that ESA did not label;
4. invented freezes: at 20 random times per channel the value is held for 24 hours; at least half of them are announced within that time.

**Test B, another machine:** MetroPT2, the air compressor of a metro train (one sample a second, April to July 2022), not opened before. It has no labels for frozen sensors, so every incident counts as false.
**Pass (both):** at most one incident a week; at least half of the invented freezes of one hour are announced.

**Also reported:** a single limit for all channels (6 hours, 1 day) on Mission 2; the incidents one by one.

**What follows:** if A passes, live mode gets the rule as an option for spacecraft telemetry, with its numbers. If B fails, the guide says that it is not for machines that stop and start. If A fails,
nothing is added.

**Said in advance:** ESA's labels say that something was wrong, not that the channel froze. An incident without a label can still be a real freeze. Most labels on Mission 2 are expected
operations. The freezes of rule 4 are invented; only rules 1 to 3 rest on real events.

**FREEZE RECORD, 2026-12-23 (before any file of Mission 2 or MetroPT2 was opened):** `src/chronoscope/spacecraft/frozen.py` (the rule) and `frozen_test.py` (the test). The rule is the one
above, but the Mission 1 numbers above came from a quick draft that left runs of up to 10 equal samples out of the past. With the rule as written, Mission 1 gives 46 alerts in 28
incidents, 26 of them right (chance 1%), so one incident in 7 years without a label; 77% of the invented one-day freezes are announced. The pass marks stay as they were.

**RESULTS (run once each, 2026-12-23; both files match their published checksums):**

| Test A, ESA Mission 2 (3.5 years, 90 numeric channels, 69 with enough history) | Result | Needed | |
|---|---|---|---|
| 1. Incidents | 13 (44 alerts) | 5 | met |
| 2. Right, against ESA's labels | **4 (31%)**; at random times 0.3% | half | **not met** |
| 3. Not labelled, per year | 2.6 | at most 4 | met |
| 4. Invented one-day freezes announced | 1,167 of 1,380 (85%) | half | met |

One limit for all channels: 1,673 incidents with 1 right at 6 hours, 634 with 1 right at one day.

| Test B, MetroPT2 (13 weeks, 20 channels, 17 with enough history) | Result | Needed | |
|---|---|---|---|
| Incidents | 2, both on the pressure switch | at most 1 a week | met |
| Invented one-hour freezes announced | 140 of 340 (41%) | half | **not met** |

On the metro train the seven analogue sensors (pressures, oil temperature, motor current) had every freeze announced, the flow meter, the switches and the GPS channels none: those hold one value for hours anyway.

**Afterwards (not part of the test):** ESA put no label on any of the 53 Mission 2 channels that it does not list as targets, and an incident there cannot count as right. The plan did not
know this. Six of the nine incidents counted as wrong are on such channels. On target channels alone it is 4 of 7 on Mission 2 and 26 of 26 on Mission 1 (used data). The nine really are stretches of
exactly equal values, 11 hours to 12 days long in eight cases, each over three times longer than anything on that channel before it except earlier alerts. Whether anyone would have wanted to know, the data do not say. This does not change the verdict, and
seven incidents are too few to lean on.

**What follows:** the rule stays out of live mode, as planned. A team can set its own longest time per channel instead (`channels.unchanged`, DEC-047); that is the team's rule, not a tested detector.

---

## EXP-042: Is the tampered loop among the first three channels? The same score on newer attacks (HAI 22.04), run once

**Date:** 2026-12-22
**Status:** COMPLETE: PASS. The tampered loop was among the first three channels for 54 of 58 attacks, against 35 for `rank` as shipped and 23 for a z-score. Plan pushed (13b4deb)
and code frozen (5ca38cd) before the recordings were downloaded; run once. EXP-041, the first try with a stricter measure, failed.

**Why:** in EXP-041 the new score did not put the tampered loop first often enough, but had it among the first three for 48 of 50 attacks. That was seen afterwards, so it proves
nothing by itself. The report and the alerts show three channels, and EXP-012 was judged on the first three as well.

**Data:** HAI 22.04 (same plant, July 2021): 58 attacks in four files, 86 channels, six files of normal operation (279 hours). Its authors call these attacks much harder to detect than the earlier
ones. Read so far: the manual, and the summary text of the first test file (its attack times and lengths). HAI 23.05 stays unopened.

**Unchanged from EXP-041:** the new score, S and B, to the letter; end-to-end time with the normal files first; earlier attacks in the file as known events; matching; random order of equal scores; seed 41.

**The loops** from the manual's drawings and attack table, by the same rule as before:
- P1-PC, P1-LC, P1-FC: as in EXP-041.
- P1-TC: B4022, B4002, FCV01D/Z, FCV02D/Z, TIT01, FT02, FT02Z. P1-CC: PP04, PP04SP, TIT03.
- P2-SC: AutoSD, ManualSD, SCO, SIT01. P2-TC: VTR01 to VTR04, RTR, Emerg, TripEx, SIT01, VIBTR01 to VIBTR04.
- P3-LC: LH01, LL01, LCP01D, LCV01D, LIT01.
- The timetable mixes up some points (A304 with A305, and in A302 and A306), so the loop is taken from its controller column.

**Measure:** at least one of the first three channels belongs to a tampered loop. Also reported: the first channel does; attacks on one loop only; chance.

**Pass (all three):**
1. new minus S: 95% CI above 0 (10,000 resamples of attacks, seed 41);
2. new minus B: 95% CI above 0;
3. the new score is right for at least 80% of the attacks.

**What follows:** if it passes, `pilot rank` and the report order the channels of an event of at most 2 hours by the new score, and say "check these three first" rather than "start with the
first". Longer events keep the current method. If it does not pass, nothing changes and this score is dropped.

**Said in advance:**
- The measure was changed after seeing EXP-041, and this is the second try. Both results stay on record together.
- Same plant a third time: this tests new faults and new kinds of attack, not a new machine. The check on ESA's spacecraft (46 of 46, used data) is the only sign that it carries over.
- Three tries at the right loop are easier than one; chance is given for that reason.

**FREEZE RECORD, 2026-12-22 (before any recording of HAI 22.04 was downloaded):** `src/chronoscope/spacecraft/plant_attacks.py`, part `test2`. The scoring functions are those of
EXP-041; its two saved results come out the same with this version.

**RESULTS, HAI 22.04 (run once, 2026-12-22): PASS on all three rules.** The files match the checksums in the repository. All 58 attacks were matched.

| | New score | S, `rank` as shipped | B, z-score | Chance |
|---|---|---|---|---|
| **A tampered loop among the first three** | **54** | 35 | 23 | 14 |
| Only attacks on one loop (36) | 33 | 20 | 11 | |
| The first channel is in a tampered loop | 48 | 23 | 10 | 5 |

1. New minus S: 0.33, CI 0.21 to 0.47. **Pass.**
2. New minus B: 0.53, CI 0.41 to 0.66. **Pass.**
3. Right for 93% (80% asked). **Pass.**

**Looked at afterwards:**
- All four misses are attacks on the water treatment loop, by its valve (7 of 11 right there; at every other loop at most one was missed). The shipped method has only one of the four.
- Ordinary half hours of ESA Mission 1 with a channel at 3.29 or more: 4 of 60 (EXP-012's test had 10 of 60 for the 5-minute scores, in other half hours).
- In practice, 0 of 100 ordinary windows and 31 of 38 attacks had one.

**What it means:**
- For faults of minutes the new score names the right part of this plant far more often than the shipped method or a simple rule. It goes into the pilot for events of at most 2 hours
  (DEC-046).
- It was among the first three in 48 of 50 and 54 of 58, but first in 30 of 50 and 48 of 58: a reader should look at three channels, not one.
- Not shown: another plant, a spacecraft with new data, faults nobody staged, or that it finds a fault by itself. HAI 23.05 is still unopened.

---

## EXP-041: Which control loop to check first in a fault of minutes, tested once on a real test plant (HAI 21.03)

**Date:** 2026-12-22
**Status:** COMPLETE: FAIL. The tampered control loop came first for 30 of 50 attacks, against 25 for `rank` as shipped and 23 for a z-score: too close to call. Among
the first three it was there for 48, against 39 and 32, which the plan did not make the measure (EXP-042 tests that). Plan pushed (1fb0e58) and code
frozen (32f81c9) before the test part was opened; run once.

**Why:** `pilot rank` works on 5-minute bins and looks from 2 hours before the given start. It did well on ESA's spacecraft (EXP-012) but lost to a
plain z-score on faults of minutes in simulated telemetry (EXP-032) and trailed two finer scores on servers (EXP-033). A finer score that also holds on
ESA's spacecraft would let the pilot rank short faults better.

**Data:** HAI (ETRI, github.com/icsdataset/hai): a real test plant with a boiler, a turbine and a water treatment unit, joined by a simulated power
grid, one value a second. Staged attacks change a set-point, a valve or a reading. The manual names the tampered control loop and points for
every attack. It is not spacecraft data, and the faults are made on purpose.
- **Practice:** HAI 20.07 (2019): 38 attacks, 59 channels.
- **Test:** HAI 21.03 (2020): 50 attacks, 78 channels. Read so far: the manual, the file sizes, and the header and first row of one file.

**The new score, frozen in practice.** For one channel and the fault from a to b, at the data's own sampling, three sizes:
- jump: largest distance of a sample from the mean of the 10 before it (EXP-033);
- envelope: largest distance outside the range of the 250 before it (EXP-033);
- **moved: highest minus lowest value during the fault (new).**

Each is compared with the same size in every back-to-back stretch of the same length before the fault, known faults left out, at most 1 million samples. The
rarity is -log10 of the share of stretches at least as large, plus log10 of the excess over the largest. The channel's score is the largest of the three.

**Practice** (every number here is optimistic: 62 combinations of six sizes were compared, and the simplest among the best was taken):

| | New score | `rank` as shipped | z-score | Jump and envelope only |
|---|---|---|---|---|
| HAI 20.07: first channel is in a tampered loop (38) | **36** | 26 | 20 | 29 |
| CATS: first channel is the root cause (200) | **73%** | 55% | 66% | 70% |
| SMD, faults of at most 2 h: share of the top places right (268) | 0.78 | 0.62 | 0.79 | 0.77 |
| ESA Mission 1 anomalies of at most 2 h: first channel is a labelled one (46) | **46** | 46 | 45 | 45 |

If the given times are 5 to 15 minutes too wide, the new score still gets 36 of 38; an hour too early and half an hour too late, 33; a start 3 minutes too late, 31.

**Test, once.** The attack times are the runs of the attack label, matched in order with the manual's timetable (starts within 5 minutes; an attack
that cannot be matched is left out and reported). For each of the five test files the past is the three files of normal operation followed by that file up
to the attack, put end to end in time, so that every method has at least 10 days of history. Attacks earlier in the same file count as known events for all methods.
- **New:** the score above. **S:** `pilot rank` as shipped, on a pilot store, with the same start and end. **B:** z-score, the largest distance from the
  mean of the past in its SDs.
- Equal scores in random order, the same for all methods (seed 41).

**The loops**, from the manual's drawings and point table; a position read-back and a converted unit go with their channel:
- P1-PC: B2016, PIT01, PCV01D/Z, PCV02D/Z. P1-LC: B3004, LIT01, LCV01D/Z. P1-FC: B3005, FT03, FT03Z, FCV03D/Z.
- P2-SC: ASD, MSD, CO_rpm, SIT01, SIT02. P2-TC (the trip limits): VTR01 to VTR04, RTR, Emerg, TripEx, SIT01, VXT02, VXT03, VYT02, VYT03.
- P3-LC: LH, LL, LCP01D, LCV01D, LIT01.
- The timetable's "P2_LCV01D" for loop P3-LC is read as P3_LCV01D.

**Measure:** the first channel belongs to a tampered loop (either one, when two were tampered). Also reported: one of the first three does; an exactly named point is
among the first three; attacks on one loop only; chance.

**Pass (all three):**
1. new minus S: 95% CI above 0 (10,000 resamples of attacks, seed 41);
2. new minus B: 95% CI above 0;
3. the new score is right for at least 70% of the attacks.

**What follows:** if it passes, `pilot rank` and the report use the new score for events of at most 2 hours, since it also held on ESA's spacecraft. Longer events keep
the current method. If it does not pass, nothing changes.

**Said in advance:**
- Same plant as in practice, a year later, with 19 more channels, other operating schedules and new kinds of attack. So this tests new faults, not a new machine.
- Attacks often hide the changed set-point from the operator's screen, so the exactly named point may show nothing. That is why loops are scored.
- A tampered loop is a cause in the plant's control sense. On a spacecraft nothing this clear is known.
- The 50 attacks repeat 25 basic ones, so they are not fully independent and the interval is somewhat too narrow.

**Procedure:** push this plan; write the code and unit tests on made-up data; check the practice numbers with it; freeze; open the test part and run once
(the command refuses to run if its output exists); record the result, pass or fail.

**FREEZE RECORD, 2026-12-22 (before the test part was opened):** `src/chronoscope/spacecraft/plant_attacks.py`, with the score in `short_faults.plant_score`. The
practice run with it matches all 38 attacks and gives the numbers above: new 36, S 26, B 20 of 38; new minus S 0.26 (CI 0.11 to 0.42), new minus B
0.42 (0.26 to 0.58).

**Before the result:** the first start of the test ran out of memory and wrote nothing. The runner now loads one recording at a time; the scores, the
matching and the rules are as frozen. One unit test had a wrong expected value at the freeze and was corrected.

**RESULTS, HAI 21.03 (run once, 2026-12-22): FAIL on all three rules.** All 50 attacks were matched.

| | New score | S, `rank` as shipped | B, z-score | Chance |
|---|---|---|---|---|
| **First channel is in a tampered loop** | **30** | 25 | 23 | 5 |
| Only attacks on one loop (28) | 17 | 15 | 10 | |
| One of the first three is | 48 | 39 | 32 | |
| An exactly named point is among the first three | 20 | 15 | 11 | |

1. New minus S: 0.10, CI -0.04 to 0.24. **Fail.**
2. New minus B: 0.14, CI 0.00 to 0.28. **Fail** (the interval touches 0).
3. Right for 60%, under the 70% asked. **Fail.**

**Looked at afterwards (no effect on the verdict):**
- In 8 of the 20 misses the first channel was the flow into the return tank, right behind the level valve; in 5 it was the turbine's own on/off signal after a trip. Neither
  is in the manual's drawing of the loop, so the plan counted them as wrong. They are neighbours, not nonsense, but they are not the tampered loop either.
- Among the first three: new minus S 0.18 (CI 0.06 to 0.30), new minus B 0.32 (0.20 to 0.46).

**What it means:** the step from 36 of 38 in practice to 30 of 50 shows how optimistic practice was. The very first channel is often a neighbour of the cause. `pilot rank` stays as
it is. The report shows three channels, so "among the first three" is the measure that fits it, and it needs its own test on unopened attacks.

---

## EXP-040: Does the most similar fault on another machine name the cause? Tested once on real oil wells (3W)

**Date:** 2026-12-22
**Status:** COMPLETE: FAIL, narrowly. The most similar fault at another well had the right kind in 81% of cases (50 of 64 faults) and close
matches were right 47 of 57 times, but a guess from which channels a well has gets 65%, and the lead over it is not certain (0.16, CI -0.01
to 0.35). Plan pushed (a314380) and code frozen (1e3cfeb) before any test recording was opened; run once.

**Why:** "Seen before?" passed on a satellite's own past events (EXP-036). A team with several satellites would also want to learn from
the others: a fault seen for the first time here may have happened on a sister. Nothing shows yet that this works between machines. A rough look at
the practice half of the heating stations (EXP-039) did not support it: the nearest fault at another station had the same label for 3 of 20.

**Data:** the 3W dataset 2.0.0 (Petrobras, github.com/petrobras/3W, data CC BY 4.0): real faults at 39 offshore oil wells, one value a second, up to 27
channels of which each well has its own part, each fault labelled by the operator's engineers with one of nine kinds, such as a safety valve
that closes by itself, scaling in the choke, or hydrate in the production line. Its simulated and hand-drawn faults are not used. It is not spacecraft data.
- **Halves:** wells sorted by their most frequent kind and then by number, and dealt out in turn. Only file names were used for that. Practice: 20 wells, 346
  faults. Test: 19 wells, 179 faults, none opened.
- **Faults that count:** at least 10 minutes labelled normal before the fault in the same recording, and at least 3 minutes of fault. In practice
  that leaves 40 of 346: severe slugging and flow instability always begin before the recording does.

**Why wells must differ:** 30 of the 39 wells only ever had one kind of fault, so a match at the same well says nothing. Every fault is compared
only with faults at *other* wells.

**Method, frozen in practice:**
- One-minute means. Per channel, the largest distance during the fault from the median of the normal part, in its SDs (at least 0.1% of the median), as
  log10(1 + distance), with its direction. A channel that the well does not have counts as 0.
- Likeness as in EXP-036: per channel the smaller value over the larger if both went the same way, summed over all channels.
- The kind of the most similar fault is the answer. A likeness of 0.4 or more is a close match.

`pilot rank`'s own channel scores need days of history and these recordings have hours, so the scores are simpler here; the likeness is the shipped one.

**Test, once:** every fault that counts at the 19 test wells, compared with all faults that count at other wells of both halves. A fault is *answerable* if
its kind occurs at another well. Compared with:
- the most frequent kind at the other wells (counted once per well);
- the fault at another well with the most similar set of channels, because which channels a well has may give the kind away;
- the fault at another well that lasted most nearly as long, because the kinds differ a lot in length.

**Measure:** the share of right answers, averaged within each well and kind first, so that a well with many faults of one kind counts once. 95% CI: 10,000 resamples of
wells, seed 40.

**Pass (both):**
1. share right minus the best of the three simple answers: CI above 0;
2. close matches: at least 70% have the right kind (one without an example elsewhere counts as wrong), and at least 30% of the faults that count have one.

**In practice** (17 well-kind pairs, 5 kinds): right 0.88; same channels 0.41, same length 0.29; close matches 18 of 18 right, for 18 of 40
faults. 24 versions were compared to choose this one, so the test should come out lower.

**Said in advance:**
- The number of faults that count in the test half is unknown until it is opened; with about 15 to 20 pairs the interval will be wide.
- Other wells' faults may be later in time: this asks whether kinds look alike between machines, not whether the example was known by then.
- Engineers named the kinds partly from the same channels, so this measures agreement with their judgement.
- A pass would support offering a team its other satellites' events. It would not show that it works between satellites.

**FREEZE RECORD, 2026-12-22 (before any recording of a test well was opened):** `src/chronoscope/spacecraft/oil_wells.py`. With the shipped likeness, which
also counts what moved in opposite directions, practice gives: right 0.88 over 17 pairs (31 of 35 faults), same channels 0.41, same
length 0.29, most frequent kind 0; a gain of 0.47 (CI 0.13 to 0.72); close matches 16 of 16 right, for 16 of 40 faults.

**RESULTS, 19 test wells (run once, 2026-12-22): FAIL.** 64 faults count, at 15 wells; all have an example at another well. 17 well-kind pairs.

| | Right, each well and kind equal | Right, every fault equal |
|---|---|---|
| **Most similar fault at another well** | **0.81** | **50 of 64** |
| Well with the most similar set of channels | 0.65 | 32 of 64 |
| Most frequent kind | 0.24 | 4 of 64 |
| Fault of the most similar length | 0.22 | 16 of 64 |

1. Lead over the best simple answer: 0.16, CI -0.01 to 0.35. **Fail**, by a hair.
2. Close matches: 47 of 57 right (82%), for 57 of 64 faults (89%). **Pass.**

By kind: right at every well for both kinds of hydrate (7 pairs) and for the safety valve closure (3), 0.93 for scaling (3). Rapid loss of productivity was
right at one well of two and confused with a sudden rise of water; that rise (1) and the quick choke restriction (1) were missed.

**Looked at afterwards (no effect on the verdict; all wells are used up now):**
- Which channels a well has gives much away here, because wells of one time and field share both their sensors and their troubles. If only wells
  with clearly different channels may answer (less than 70% in common), the fingerprint is right for 0.69 and the channel set for 0.29. So the
  fingerprint does carry something of its own.
- Channels that only one of the two wells has matter: comparing only the shared ones gives 0.48.
- The wrong answers came with likenesses of up to 0.57, so between machines a close match is not as safe as at the same machine.

**What it means:**
- Promising, not proven: faults of one kind do look alike at different machines, but this test cannot rule out that knowing the sensors is nearly as good.
- Nothing changes in the product: "Seen before?" keeps to a satellite's own events.
- A better test needs machines with the same sensors and different troubles, such as satellites of one series.

---

## EXP-039: The live alert and the report as shipped, tested once on real heating stations (PreDist)

**Date:** 2026-12-22
**Status:** COMPLETE. Test A, the live alert: PASS by its written rule, but **not counted as evidence**. The faults it found were mostly at
stations with a few weeks of history, where the alert goes off often anyway; against ordinary weeks with equally short history the
difference is no longer clear. Test B, the report: FAIL, with only 7 faults to judge. Plan pushed (9c1818d) and code frozen (12f2e34)
before any test file was opened; run once.

**Why:** the live alert that ships (EXP-034's rule M) and the channel ranking (EXP-012) were built on spacecraft and testbed data.
Do they work, without any change, on another kind of real machine? And how often does the alert go off in weeks when nothing happened?

**Data:** PreDist (enercity, zenodo 19496480, CC BY 4.0): 93 district heating substations in Germany, one value every 10 minutes for up
to seven years, 10 to 41 channels, with the service team's fault reports: when the customer called, what was wrong and
what was repaired. It is not spacecraft data.
- **Practice:** manufacturer 1 (35 stations, 29 usable faults, 35 healthy weeks picked by the dataset's authors).
- **Test, once:** manufacturer 2 (58 other stations). None of its files has been opened. Known from the dataset paper (arXiv 2511.14791):
  26 usable faults, and the results of the authors' autoencoders on its picked weeks (26 faults: 35%, 42% and 65% found; precision
  0.90, 0.85 and 0.77).

**Seen in practice, on manufacturer 1:**
- The picked healthy weeks are cleaner than ordinary ones. EXP-037's slow-fault alert went off in 1 of the 35 picked weeks (3%), but in 12% of
  617 ordinary weeks without any report or maintenance nearby. So this test counts false alarms on ordinary weeks too.
- About 50 variants of other alerts were tried (days compared with similar days, with the outdoor temperature taken out, with the
  station's own last months, or with its sister stations). At the same rate of alerts in ordinary weeks they find about as many
  faults as each other and as a plain threshold: 8 to 13 of 29 at 5%. None is taken further.
- The shipped alert, unchanged: 9 of 29 faults, 1 of 35 picked weeks, 2.8% of ordinary weeks.
- The shipped ranking, unchanged: right part of the station for 16 of 22 faults.

**Test A, the live alert.** Rule M exactly as in live mode, every channel except the two meter counters.
- *Fault week:* the 7 days up to the report; for a fault the authors saw more than 7 days before the report, its first 7 days. A fault is
  found if any channel alerts in it. Past: the authors' training span, ending at least 14 days before the report.
- *Ordinary week:* every 28 days from day 180 of each station, if no report or maintenance is listed from 14 days before to 14 days after
  it. Past: from day 30, at most two years, ending 7 days before.
- Reported faults in the past are left out with 2 days on both sides.
- **Pass:** (1) the share of faults found minus the share of ordinary weeks with an alert has a 95% CI above 0; (2) alerts in at most 5%
  of ordinary weeks; (3) at least a quarter of the faults found.

**Test B, the report.** `pilot rank`'s method exactly as shipped, on the last 24 hours before the report (of the fault week), with everything
before as history.
- *Answer key:* the customer's complaint. "No hot water" means the hot water part (channels with `dhw` in the name), "no heat" or "not enough
  heat" the heating part (`hc1`). Faults with another or both complaints do not count, nor do faults for which one part has no channel to rank.
- An answer is right if the highest-ranked channel of the two parts belongs to the right one.
- **Pass:** the mean of the two shares of right answers (hot water, heating) has a 95% CI above 0.5, which is what guessing gives.

95% CI: 10,000 resamples of stations (seed 39), faults and weeks of a station together.

**Reported, no effect on the verdict:** the picked healthy weeks and F0.5 next to the published autoencoders; a plain threshold set on
manufacturer 1 (the largest distance from the mean over all channels, in SDs, above 99% of the past, for 6 hours more than not);
how often the report calls a channel unusual on the day of a fault and on ordinary days.

**Said in advance:**
- About 26 faults make wide intervals. Test B may have fewer than 20.
- The complaint is what the customer felt, not where the broken part was. A fault on the network side can cause either.
- Many faults, such as a wrong setting or a small leak, may not be visible in the data at all; the authors rate a third as hard to monitor.
- A pass shows that the methods carry over to another machine, not that they were tested on another spacecraft.

**FREEZE RECORD, 2026-12-22 (before any file of manufacturer 2 was opened):** `src/chronoscope/spacecraft/heating.py`. On manufacturer 1
the final code gives, for the live alert, 9 of 29 faults, 1 of 35 picked weeks and 63 of 1,572 ordinary weeks (4.0%), a difference of 0.27 (CI 0.10
to 0.46). The plain threshold: 10, 0 and 41 (2.6%). The report points at the right part for 6 of 7 hot water and 9 of 14 heating
complaints, balanced 0.75 (CI 0.55 to 0.96), and calls a channel unusual on 9 of 29 fault days and 64 of 486 ordinary days.

**RESULTS, manufacturer 2 (run once, 2026-12-22):**

| | Faults found (26) | Picked healthy weeks with an alert (30) | Ordinary weeks with an alert (880) | F0.5 on picked weeks |
|---|---|---|---|---|
| **Live alert as shipped** | 10 (38%) | 1 | 36 (4.1%) | 0.71 |
| Plain threshold, set on manufacturer 1 | 7 (27%) | 3 | 44 (5.0%) | 0.53 |
| Published autoencoders, three versions | 35%, 42%, 65% | | not published | 0.68, 0.71, 0.75 |

- **Test A: PASS by the written rule.** Faults minus ordinary weeks: 0.34, CI 0.15 to 0.58; 4.1% of ordinary weeks; 38% found.
- **Test B: FAIL.** Right part for 1 of 2 hot water and 3 of 5 heating complaints: balanced 0.55, CI 0.17 to 0.92. Most of these stations
  measure only one of the two parts, so 9 of the 16 complaints could not be judged.
- The report calls a channel unusual on 9 of 26 fault days and 28 of 304 ordinary days.

**Why test A's pass is not counted (looked at afterwards):** all 10 faults found have less than 8 months of history, nine of them less than
5 months. The ordinary weeks had at least 5 months. With a short history almost anything is new, so the plan compared unequal things.
`--matched` repeats the comparison with ordinary weeks at any station of the same manufacturer, with a history as long as the
fault's and at the same time of year:

| | Faults | Found | Expected by chance | Extra share, 95% CI |
|---|---|---|---|---|
| Manufacturer 1 (practice) | 29 | 9 | 3.1 | 0.20 (0.07 to 0.35) |
| **Manufacturer 2 (test)** | 25 | 10 | **6.7** | **0.13 (-0.04 to 0.31)** |
| Plain threshold, manufacturer 1; 2 | 29; 25 | 10; 7 | 1.4; 3.1 | |

With 5 months of history or more, the alert found 1 of 11 faults on manufacturer 2 and 3 of 21 on manufacturer 1.

**How much history the live alert needs (both manufacturers, 18,941 matched ordinary weeks):**

| History | Ordinary weeks with an alert, manufacturer 1; 2 |
|---|---|
| under 6 weeks | 42%; 54% |
| 6 weeks to 3 months | 23%; 41% |
| 3 to 5 months | 26%; 24% |
| 5 to 12 months | 6%; 13% |
| over a year | 2.2%; 2.6% |

**One deviation:** some channels of manufacturer 2 hold words (on, off, day, night). The live alert skips such channels, but `pilot rank`
would have scored them, and the frozen loader dropped them. With them, test B gives 1 of 2 and 3 of 6: still a fail.

**What it means:**
- Not proven: that the live alert finds faults on real machines better than chance does. With a long history it is quiet, and it misses
  most of these faults.
- Useful to know: it needs about a year of history before an alert means much. That is now in the quick start.
- A false alarm rate from hand-picked healthy weeks, or from a longer history than the faults had, says little. Later tests compare
  weeks with the same length of history from the start.
- Both manufacturers are used up now.

---

## EXP-038: What does marking harmless alerts do over a year?

**Date:** 2026-12-22
**Status:** COMPLETE. A measurement on data that was used before, not a test: there was no pass rule.

**Why:** EXP-037 showed that healthy machines raise alerts too. A team can now answer an alert with "harmless" (DEC-045), and what
the channel did then counts as normal for it. How much quieter does that make live mode, and does it hide failures?

**Setup:** all 95 recordings of CARE to Compare, shipped live rule on every channel. The first 20,000 samples (about 140 days of
normal operation) are the history. The rule then runs over the rest of the healthy year and on into the stretch to judge.
Either nobody answers the alerts, or every alert of the healthy year is marked harmless one day after it began. No alert in the
stretch to judge is marked. A recording counts as an alarm as in EXP-037 (`src/chronoscope/spacecraft/harmless_year.py`).

| | Nobody answers | Marked harmless |
|---|---|---|
| Healthy recordings with a false alarm (50) | 20 | **8** |
| Failures found (45) | **23** | 14 |
| Share of the healthy year spent alerting | 21% | 1.7% |
| Incidents per 30 days, all channels together | 1.8 | 1.4 |

**What it means:**
- Marking makes the alerts much quieter: less than half of the false alarms, and a twelfth of the alerting time.
- It is not free. Nine fewer failures are found. Some of the 23 were probably luck, because without answers the rule alerts a fifth of
  the time anyway. An alarm is right in 14 of 22 cases with marks and in 23 of 43 without.
- The simulated operator marks everything in the healthy year, about 41 single-channel alerts per recording, and cannot
  recognise an early sign of trouble. A person who knows the machine may do better or worse; that was not measured.

---

## EXP-037: A live alert for slow faults, tested once on real wind turbines (CARE to Compare)

**Date:** 2026-12-22
**Status:** COMPLETE: FAIL on all three rules. The slow-fault alert found 16 of 33 failures with a false alarm on 16 of 40 healthy
recordings. It is not better than a tuned threshold or the dataset authors' published detector, and it is not offered in live mode.
Plan pushed (fbdab29) and code frozen (0ef9ca0) before farms B and C were opened; run once.

**Why:** the live alerts tested so far (EXP-025, 031, 034, 035) look for a sudden jump. Many real failures build up over days: a
bearing runs a little warm, then warmer. No single sample looks strange. EXP-034 also ended with "stays inside the usual
range" as the main reason for misses.

**Data:** CARE to Compare (Fraunhofer IEE, zenodo 15846963, CC BY-SA 4.0): 95 recordings from 36 real wind turbines at three
wind farms, one value every 10 minutes. Each has about a year of past and then a stretch of days or weeks that either leads up to
a real failure or is healthy. It is not spacecraft data. It was chosen because it has real failures, healthy stretches to
count false alarms on, a long past, and a published score with a published detector to compare with.

- **Development:** farm A (22 recordings, 12 failures). About 500 settings were compared on it before this plan was written.
- **Test, once:** farms B and C (73 recordings, 33 failures), offshore turbines with other sensors.
- **Known before the test:** the dataset authors publish their detector's result for every recording. Those tables show which B and C
  recordings are failures, and they were seen. No measurement, sensor list or event table of B or C was opened.

**Method D ("drift"), frozen:** averages only (no minimum, maximum or spread columns); angles become sine and cosine;
counters are left out; the past is limited to samples the operator marks as normal operation.
1. Relation view: every channel is predicted from the others at the same moment (ridge 0.1, as in EXP-035), but each tenth of the past
   is judged by weights fitted on the other nine tenths. What the prediction leaves over is averaged over 72 samples (12 hours).
2. Level view: the same average of each channel itself.
3. Each view gives one number: the mean over channels of the squared distance from the usual value, in SDs. Each number becomes
   its rank among the past's values, and the higher rank of the two views counts.
4. Alert when that is higher than in 97% of the past.
Samples outside normal operation do not enter the averages; the alert state stays as it was until normal operation returns.

**Compared with:**
- **AE**, the dataset authors' autoencoder: their ten published runs, scored per recording.
- **T**, a tuned threshold: alert when any channel is unusual at one moment. Two versions, both tuned on farm A: a fixed 2.75 SDs, and
  the largest distance compared with 85% of the past. The better one *in the test* counts.
- The shipped live rule (EXP-034's M), reported only.

**Score:** the authors' CARE score, 0 to 1, with the settings of their published code: mean of coverage, earliness, reliability and, counted twice, accuracy. A
recording counts as an alarm when alerts outweigh quiet samples by 72 (12 hours). Farm A gave D 0.655, T 0.661 and 0.652, AE
0.612 (mean of ten runs). AE on B and C together: 0.633, 24.3 of 33 failures found, 21.4 of 40 healthy recordings with a
false alarm.

**Pass rules, on B and C together.** 95% CI: 10,000 resamples of turbines within each farm, seed 37.
1. CARE of D minus the mean CARE of AE's ten runs: CI above 0.
2. CARE of D minus the better T: CI above 0.
3. Useful in practice: D finds at least half of the failures (17 of 33) with a false alarm on at most a fifth of the healthy recordings (8 of 40).

PASS needs all three. The verdict on each is reported.

**What follows:** if rules 2 and 3 hold, D is offered in live mode for channels sampled together. If not, it is not.

**Said in advance:**
- On farm A, D is no better than a tuned threshold. B and C have three to four times more channels, where a threshold on any
  single channel should raise more false alarms; that is the expectation being tested.
- Recordings of one turbine can overlap in time, so turbines, not recordings, are resampled.
- A pass would show the alert works on real machines, not that it works on a spacecraft.

**FREEZE RECORD, 2026-12-22 (before farms B and C were opened):** `src/chronoscope/spacecraft/drift_alert.py` and `turbines.py`. The scoring gives
the same CARE score as the authors' own code on 40 made-up recordings. On farm A the final code gives D 0.656 (7 of 12
failures, no false alarm), T 0.661 (6, none) and 0.652 (5, none), AE 0.612 (3.7, none), M 0.480 (1, none).

**RESULTS, farms B and C (run once, 2026-12-22): FAIL.**

| | CARE | Failures found (33) | Healthy recordings with a false alarm (40) | Coverage | Earliness | Accuracy |
|---|---|---|---|---|---|---|
| **D, slow-fault alert** | **0.582** | 16 | 16 | 0.35 | 0.28 | 0.89 |
| T, 2.75 SDs | 0.346 | 32 | 39 | 0.65 | 0.75 | 0.35 |
| T, 85% of the past | 0.585 | 27 | 31 | 0.57 | 0.49 | 0.68 |
| AE, published detector (mean of ten runs) | 0.633 | 24.3 | 21.4 | 0.49 | 0.46 | 0.83 |
| M, the shipped live rule (reported only) | 0.591 | 13 | 8 | 0.32 | 0.25 | 0.92 |

1. D minus AE: -0.051, CI -0.110 to 0.014. **Fail.**
2. D minus the better T: -0.003, CI -0.067 to 0.066. **Fail.**
3. 16 failures found (17 needed), 16 false alarms (8 allowed). **Fail.**

**A fault in the frozen code:** a channel that never moves can get a tiny SD from rounding instead of 0. It was then kept, turned into 0/0,
and silenced the alert for the whole recording. The verdict stands as run. With the fault fixed (and a test for it) the numbers of
18 recordings change and D scores 0.593: 20 failures found, 21 false alarms, -0.040 to AE (CI -0.090 to 0.013), +0.008 to T
(CI -0.043 to 0.060). All three rules would still fail.

**Looked at afterwards (no effect on the verdict; B and C are used up now):**
- 96 variants of D were tried: comparing with the last two weeks, one month or three months instead of the whole past, only the most unusual
  channels, one view alone, stricter limits. None scores above 0.611 on B and C, and none meets rule 3. Tuning is not what is
  missing.
- The published detector has the same problem: false alarms on about half of the healthy recordings. The likely reason is
  that a machine often changes its behaviour without failing, and measurements alone do not say which change matters.
- The shipped rule M raises the fewest false alarms, but still on one healthy recording in five.

**What it means:** on real machines a live alert is a reason to look, not a verdict. What can separate a harmless change from a
failure is what the team knows. That is what the ranking (which channels) and "Seen before?" (what it was last time) build on; both
passed on spacecraft data (EXP-012, EXP-036). A next step worth testing is to let a team mark an alert as harmless and stay quiet when the
same pattern returns.

---

## EXP-036: "Seen before?": does the most similar past event have the same main cause?

**Date:** 2026-12-22
**Status:** COMPLETE: PASS on both tests. For 47 of the 52 answerable Mission 1 anomalies the most similar past event had the same
main cause (guessing the most common one: 12). Plan pushed (4330954) before the code and before the event classes were
looked at, method frozen (b7138b5) before the tests; each run once.

**Why:** after "which channels", a team asks "why did it happen, and what did we do last time?". ChronoScope cannot name a root
cause (DEC-024). It could show the most similar past events with the cause and fix the team's own engineers wrote down.
That is only useful if similar-looking events tend to have the same cause.

**Answer key:** ESA-AD gives every annotated event a class. The dataset paper (DMLR 2026, appendix A.5) says that classes "relate to
main causes of events", as identified by the spacecraft's operations engineers. The names are anonymised, but whether two
events share one is known. EXP-017 used the classes only to group its resamples and said that ESA publishes no
causes; the paper is more precise than that.

**Method S (one version is frozen after development):**
- An event's fingerprint is the unusualness score of every target channel, exactly as EXP-012 and `pilot rank` compute it. The
  engineers' channel labels are not used.
- Past events are ordered by how similar their fingerprint is. S suggests the class of the nearest one.
- Choices to make in development: scores as they are, cut at the "unusual" level, or yes/no; with or without the direction of
  the change; cosine or shared-channel similarity; with or without the event's length and the rarest command just
  before it (EXP-017's window); and the similarity above which S calls it a close match.

**Data, all used before for other questions:** development is Mission 1 before 2007 and Mission 2 before 2001-10. Tests, each run once:
Mission 1 from 2007 (T1) and Mission 2 from 2001-10 (T2). A test event is compared with every event that ended before it
started, from both halves. Channel scores are calibrated on the first half only, as in EXP-012.

**Which events count:** Anomalies and Rare Events with a known class and a target channel. An event is *answerable* if its class
occurred before.

**Baselines:** F, the most common class so far; L, the class of the latest event that has ended.

**Main measure:** class-balanced accuracy over answerable events (the share of right answers per true class, then the mean over
classes), because a few classes repeat very often. 95% CI: 10,000 resamples of classes, seed 36.

**Pass rule (both, on T1 and on T2):**
1. class-balanced accuracy of S minus the better of F and L: CI above 0;
2. of the events for which S reports a close match, at least 70% have that class (an unanswerable event counts as wrong), and
   close matches are reported for at least 30% of all events that count.

**Also reported, no effect on the verdict:** plain accuracy; "is the class among the three nearest events"; Anomalies alone.

**What follows:** reports get a "Seen before" part either way, because it only shows the team's own notes: the nearest past
events with their written cause and fix. If S passes, the report states the tested hit rate. If it fails, it says that
similar-looking events often had another cause.

**Said in advance:**
- A shared class is a shared cause as the engineers saw it, and they may have used the same channels to decide. The test then
  measures agreement with their judgement, not physics.
- T2 has only 6 anomalies; almost all its events are Rare Events, which are expected operations.
- A new kind of failure has no past example. S can then only say "nothing similar".

**Procedure:** push this plan; write the code; develop on the first halves; push the freeze record; run T1 and T2 once; report everything.
**FREEZE RECORD, 2026-12-22 (before either test was run):** `src/chronoscope/spacecraft/seen_before.py`. The channel scores reproduce
EXP-012 (an affected channel in the top 3 for 51 of 55 Mission 1 anomalies). 48 settings were tried on the first
halves. **Chosen, highest mean class-balanced accuracy:** scores as they are, with the direction of the change;
similarity = the part the two events share (per channel the smaller score over the larger, summed); 70% of it, plus 30% if
the same unusual command, or none, came before both. Close match: similarity 0.6 or more, the only cut that met rule 2 on
both development halves.

| First halves (development, not evidence) | S, class-balanced | Better baseline | S, plain | Close matches: right / share of events |
|---|---|---|---|---|
| Mission 1 (88 answerable, 12 classes) | 0.67 | 0.26 | 0.88 | 88% / 32% |
| Mission 2 (255 answerable, 17 classes) | 0.49 | 0.19 | 0.64 | 71% / 60% |

A second version without the command part, for teams that have no command log, is run next to it and has no effect on the
verdict: close match from 0.45; 0.64 and 0.44 class-balanced on the first halves.

**RESULTS (each test run once, 2026-12-22): PASS on both.**

| | T1: Mission 1 from 2007 | T2: Mission 2 from 2001-10 |
|---|---|---|
| Events that count / answerable / classes | 91 / 87 / 14 | 362 / 354 / 20 |
| S, class-balanced | **0.61** | **0.44** |
| F, most common class; L, latest event | 0.11; 0.07 | 0.05; 0.07 |
| S minus the better one, 95% CI | 0.20 to 0.75 | 0.18 to 0.55 |
| Close matches: right, share of events | **42 of 44 (95%)**, 48% | **226 of 261 (87%)**, 72% |
| Plain accuracy: S, F, L | 85%, 14%, 21% | 80%, 69%, 49% |
| Class among the three nearest | 90% | 91% |
| Anomalies alone, answerable: S, F, L | 47, 12, 15 of 52 | 2, 0, 0 of 5 |
| Without the command part: class-balanced, close matches right | 0.50 (CI 0.10 to 0.65), 35 of 40 | 0.39 (CI 0.15 to 0.51), 218 of 273 |

**Looked at afterwards (no effect on the verdict):**
- It is not only repeats of one episode. With only past events that ended at least a year earlier, S is still right for 47 of 52
  Mission 1 anomalies; on Mission 2 close matches fall from 87% to 71% (134 of 190).
- It is good at causes that repeat. For classes with up to three answerable test events it is right for 6 of 15 (Mission 1) and
  5 of 16 (Mission 2). That is why the class-balanced numbers are far below the plain ones.
- An event with no past example was called a close match 0 of 4 and 2 of 8 times.

**The shipped code on the same 52 answerable Mission 1 anomalies:** 32 close matches, 30 of them right, as in the experiment. The
reference differs (everything before the anomaly, not the first half of the mission), so a few nearest events do too: 42
of 52 right, and for 6 it shows nothing because no channel stood out. Reports show up to three close matches; 67 of
the 75 shown had the right class.

**What it means:**
- This is the first ChronoScope result about causes. If a team writes down what each past anomaly turned out to be, the
  most similar one is a good first thing to check, and a close match is usually right.
- It cannot name a cause that is not in the list, and it is weak on rare ones.
- Mission 2's numbers are about expected operations, not faults: 356 of its 362 events are Rare Events.
- The classes are the engineers' own judgement, on two missions of one agency. Another satellite needs its own check.

---

## EXP-035: A live alert that also watches how channels move together, tested once on a water-pump testbed (SKAB)

**Date:** 2026-12-22
**Status:** COMPLETE: FAIL. With 400 samples of past, R alerted during 95% of the fault-free time, so its 34 of 34 faults found
mean nothing; a plain threshold was far better (F0.5 0.71 vs 0.06). Plan pushed (c4259d0) before the code, code (bf746fe)
before any measurement was read; run once.

**Why:** the range alert of EXP-034 (M) gave no false alert on new data but found only 17% of the faults, because most faults
stay inside each channel's usual range.

**Rule R (new, frozen).** Two views of a system, live, from past samples only. It alerts when either view does.
- **Level:** rule M with a margin of 10% of the past range in place of 20%.
- **Relation:** every channel is predicted from the other channels at the same moment. The weights are a ridge regression
  (0.1, on channels scaled to mean 0 and SD 1 over the past, cut at 20 SD) fitted on the first half of the past. What
  the prediction leaves over is averaged over the last 50 samples, and rule M's range test is applied to it: the range
  comes from the second half of the past, the margin is 20%.
- Everything else is rule M's: new values are learned 1,000 samples late, a change that lasts 5,000 samples becomes
  normal, alerts at most 250 samples apart are one incident.

**Development, on the seven used sets only:** about 1,000 combinations of views (level, relation, spread, frozen signal,
time lags) and margins were tried. R has nearly the highest mean F0.5 and is one of the simplest; margins that each
channel sets from its own past reach 0.61. Found / false incidents / F0.5, all optimistic:

| | SMAP (68) | MSL (36) | SMD (327) | CATS (200) | QAPPD (33) | RCF-Power (228) | PSM (72) | Mean F0.5 | Mean recall |
|---|---|---|---|---|---|---|---|---|---|
| R | 31 / 5 / 0.70 | 20 / 7 / 0.59 | 230 / 201 / 0.33 | 121 / 2 / 0.87 | 3 / 2 / 0.28 | 124 / 2 / 0.85 | 20 / 4 / 0.55 | 0.60 | 0.46 |
| M | 30 / 2 / 0.75 | 18 / 2 / 0.68 | 165 / 139 / 0.46 | 111 / 0 / 0.86 | 0 / 0 / 0 | 101 / 0 / 0.80 | 5 / 0 / 0.27 | 0.54 | 0.36 |
| B, threshold (k = 9) | 26 / 0 / 0.74 | 14 / 0 / 0.66 | 310 / 370 / 0.29 | 77 / 10 / 0.70 | 1 / 1 / 0.12 | 86 / 1 / 0.75 | 29 / 10 / 0.63 | 0.56 | 0.42 |

**Baselines, same data, same incident joining:** M as shipped, and B = more than k SDs from the mean of the past. k was
tried from 3 to 40 in steps of 0.5 on the same seven sets for the highest mean F0.5: k = 9.

**Test data (not used here before; only the README files have been read):** SKAB v0.9 (github.com/waico/SKAB, GPL-3.0; it is
downloaded for the test and not redistributed): 34 separate runs of a real water circuit with a pump, 8 channels (two
vibration sensors, current, pressure, two temperatures, voltage, flow). In each run something is done to the circuit: a valve
closed, a leak, rotor imbalance, cavitation, warmer water. Past: the first 400 samples of a run, the benchmark's own
split; test: the rest. Labelled samples in the past stay in it, and the result says if there are any. A fault is an
unbroken run of samples with `anomaly` = 1. The past ends where the test starts, so alerts count from the first sample.
The separate fault-free file is not used.

**Measures:** corrected event-wise F0.5 (EXP-031's scoring) over the 34 runs together. Confidence intervals: 10,000
resamples (seed 35) of the runs.

**Pass rule (all three):**
1. F0.5 of R minus B: 95% CI above 0;
2. R finds at least half of the faults;
3. at least half of R's incidents are real (found / (found + false)).

**What follows:** if F0.5 of R minus M has a 95% CI above 0, the relation view is built into live mode (off by default, as M
is). Otherwise live mode stays as it is.

**Said in advance:**
- 400 samples is a short past: 200 to learn the relations, 200 for their range. A pump that is still warming up will drift
  out of that range, so false alerts are likely.
- Runs are short. An incident that starts just before a fault and lasts into it counts as finding it, for every rule.
- A water pump is not a spacecraft. A test on a spacecraft-like power system (NASA's ADAPT) is planned next.

**Procedure:** push this plan; write the code and its tests on made-up data; push; download the measurements; run once
(the command refuses to run if its output exists); record the result, pass or fail.
**FREEZE RECORD, 2026-12-22 (no measurement read yet):** `relation_alert.py` and `pump_set.py`. The table above came from a trial
script that left out the first 250 samples of each past and thinned the fit on CATS. The committed rule R gives, on
the same sets: SMAP 31 / 5 / 0.70, MSL 21 / 8 / 0.59, SMD 228 / 199 / 0.34, CATS 138 / 2 / 0.91, QAPPD 4 / 3 / 0.33, RCF-Power
126 / 4 / 0.84, PSM 13 / 3 / 0.45; mean F0.5 0.59.
**After the freeze:** the first attempt stopped before printing any result, because the runs in SKAB's `other` folder are
numbered 1 to 14, not 0 to 13. Only that list was changed.

**Data used:** SKAB at commit b2c0d46, digest `6421618bd08a9b7d4f2e6bd21e6851ee7a7ba30ab1d956f61e28057f6ac22274` (`pump_set digest`).

**RESULT (run once, 2026-12-22), 34 runs with 34 faults:**

| | Found | False incidents | Fault-free time spent alerting | F0.5 |
|---|---|---|---|---|
| R (new rule) | 34 | 0 | 95% | 0.06 |
| M (shipped optional rule) | 33 | 1 | 68% | 0.36 |
| B (threshold, k = 9) | 19 | 4 | 8% | 0.71 |

- Rule 1 (R above B): **fail**, 95% CI of the difference -0.77 to -0.50.
- Rules 2 and 3 are met on paper only: one alert that never stops touches every fault and counts as one incident.
- R minus M: -0.37 to -0.23, so the relation view does not go into live mode.
- 296 of the 13,600 samples in the pasts are labelled as faults.

**Looked at afterwards (no effect on the verdict): how much past does the shipped rule M need?** The four long used sets
again, with only the last part of each past kept. Share of the fault-free time spent alerting:

| Samples of past | 400 | 1,000 | 5,000 | 20,000 | all |
|---|---|---|---|---|---|
| SMD | 74% | 66% | 34% | 20% | 17% |
| PSM | 30% | 27% | 23% | 7% | 7% |
| RCF-Power | 3.3% | 2.9% | 2.8% | 0.3% | 0.0% |
| CATS | 0.4% | 0.4% | 0.5% | 0.3% | 0.0% |

**What it means:**
- "Beyond everything seen before" says little when little has been seen. Live mode started this rule at 1,000 samples; its
  alerts now say so when there are fewer than 20,000.
- The incident counts alone would have looked perfect here. The time spent alerting has to be reported next to them.
- The relation view helped on used sets with long pasts. This test does not show whether it helps on new data with a
  long past; that is still open.

---

## EXP-034: A simpler live alert ("beyond everything seen before"), tested once on three kinds of new data

**Date:** 2026-12-22
**Status:** COMPLETE: FAIL. No false alert on any of the three sets, but M found too few faults (mean recall 0.17), and its
mean F0.5 was below the threshold's (0.36 vs 0.46). It clearly beat the shipped optional rule (0.07), so it replaces it, as
planned. Plan pushed (6845566) before the code, code (d493de9) before any measurement was read; run once.

**Why:** the live alerts tested so far failed on real data: 311 false alerts on SMAP (EXP-031), 45 of 327 faults found on
servers (EXP-033). The first came from a score with a fitted tail, the second from asking for "one in a million" when
the past has only 28,000 samples.

**Rule M (new, frozen).** Per channel, live, from past samples only:
- Take the mean of the last 5 samples. Alert when it lies outside the lowest-to-highest range of its past by more than
  20% of that range.
- New values join the past 1,000 samples later, unless the channel alerted within 1,000 samples of them. So short faults
  never become normal, and a slow start of a fault is not learned while it grows.
- A channel that has been alerting for 5,000 samples has changed for good: the new values become normal.
- A system alerts when any channel does. Alerts at most 250 samples apart are one incident.
- If a channel never moved in its past, 1% of its largest absolute value stands in for the range.

**Development, on used data only (SMAP, MSL, SMD, CATS):** about 1,000 settings of related rules were tried. Chosen: the
highest mean F0.5 over the four sets among settings that find at least half of the faults on average; it was also the
simplest. The baseline was tuned with the same goal. Found / false incidents / F0.5, all optimistic:

| | SMAP (68) | MSL (36) | SMD (327) | CATS (200) | Mean F0.5 |
|---|---|---|---|---|---|
| M | 30 / 2 / 0.75 | 18 / 2 / 0.68 | 165 / 139 / 0.46 | 111 / 0 / 0.86 | 0.69 |
| B, threshold | 26 / 0 / 0.74 | 14 / 0 / 0.66 | 306 / 384 / 0.31 | 65 / 4 / 0.68 | 0.60 |
| O, the shipped optional rule (EXP-032) | 22 / 2 / 0.67 | 12 / 4 / 0.59 | 46 / 27 / 0.37 | 153 / 35 / 0.80 | 0.61 |

Joining alerts into incidents helps all three rules, more than the change of rule does.

**Baselines, same data, same incident joining:** B = more than k SDs from the mean of the reference part, k tuned on the
four used sets (10 so far; the code's own tuning run fixes it before the test data are read). O = EXP-032's jump and
envelope rule at rarity 6, against the reference part.

**Test data (none used here before; only their documentation has been read):**
1. **QAPPD** (zenodo 24590864, CC BY-SA 4.0): a two-axis helicopter testbed, 10 separate runs, 14 channels (motor currents
   and voltages, speeds, attitude and rates) at 100 Hz. Real hardware. Reference: each run's train file.
2. **RCF-Power** (zenodo 20565892, CC BY 4.0): three electricity stations at 1 Hz for 7 days, with 16 types of fault
   physically induced. Channels: voltage, current, power, frequency, power factor (the energy counter always rises, so
   a range rule cannot use it). Reference: day 1 without its labelled samples; test: days 2 to 7. The archive was
   downloaded for its data sheet, and only the documents in it were opened.
3. **PSM** (github.com/eBay/RANSynCoders, CC BY 4.0): pooled measurements of an internet company's servers, 25 channels, one
   a minute. Reference: the train file. Missing values repeat the last one.

A fault is an unbroken run of labelled samples. No alerts in the first 250 samples of a test part.

**Measures:** corrected event-wise F0.5 per set (EXP-031's scoring), then the plain mean over the three sets, so that no
set decides alone. Confidence intervals: 10,000 resamples (seed 34) of units within each set: 10 runs, 18 station days, 10
equal stretches of PSM.

**Pass rule (all three):**
1. mean F0.5 of M minus B: 95% CI above 0;
2. M finds at least half of the faults, as the mean of the three recalls;
3. at least half of M's incidents are real, as the mean of the three precisions (found / (found + false)).

**What follows:** if M passes, it replaces the shipped optional rule and the docs say what was shown. If M does not pass
but M minus O has a 95% CI above 0, M replaces O, still marked unvalidated. Otherwise nothing changes.

**Said in advance:**
- Rule 2 may well fail. On used data M finds 51% on average, chosen to be just above half. Faults that stay inside the
  usual range (a frozen sensor, a wrong shape) are invisible to it, and RCF-Power has such types.
- None of the three is a spacecraft. A pass would show that the rule carries over between kinds of machines.
- Lengths are in samples, so at 100 Hz the rule's memory covers seconds.

**Procedure:** push this plan; write the code and its tests on made-up data; fix k; download the measurements; run each set
once (the command refuses to run if its output exists); record the result, pass or fail.
**FREEZE RECORD, 2026-12-22 (no measurement of the test sets read yet):** `src/chronoscope/spacecraft/range_alert.py` and
`new_sets.py`. The committed functions give M's and O's development numbers above. k was tried from 3 to 40 in steps of
0.5 on the same four sets: **k = 10.5** (mean F0.5 0.60). SMD's 327 faults are 325 unbroken runs of labelled samples.

**Data used:** 34 files, digest `f4f901b2d38fdf7436ae1859cb752b43c62e5b7a9d18c3df1c9a3618113c5857` (SHA-256 over the names and
SHA-256s that `new_sets fetch` lists). QAPPD's and RCF-Power's files match Zenodo's checksums.

**RESULT (run once, 2026-12-22).** Found / false incidents / F0.5:

| | QAPPD (33 faults) | RCF-Power (228) | PSM (72) | Mean F0.5 | Mean recall | Mean precision |
|---|---|---|---|---|---|---|
| M (new rule) | 0 / 0 / 0 | 101 / 0 / 0.80 | 5 / 0 / 0.27 | 0.36 | 0.17 | 0.67 |
| B (threshold, k = 10.5) | 0 / 1 / 0 | 74 / 0 / 0.71 | 28 / 5 / 0.68 | 0.46 | 0.24 | 0.62 |
| O (shipped optional rule) | 0 / 1 / 0 | 13 / 3 / 0.22 | 0 / 0 / 0 | 0.07 | 0.02 | 0.27 |

- Rule 1 (M above B): **fail**, 95% CI of the mean difference -0.17 to -0.04, so B is better here.
- Rule 2 (half of the faults found): **fail**, 0.17.
- Rule 3 (half of the incidents real): met, 0.67. QAPPD, with no incident at all, counts as 0 in that mean.
- M minus O: 0.22 to 0.34, so M replaces O in live mode.

**Looked at afterwards (no effect on the verdict):**
- RCF-Power by type, found by M: every outage (11), voltage sag (15), voltage swell (14) and frequency deviation (9), and 30
  of 33 compound faults; none of the 74 stuck-sensor, dropout, flicker, intermittent and unusual-load faults.
- QAPPD: in 5 of 10 runs no channel leaves its past range during a fault, and in one only does it leave by over 20%.
- PSM: 89% of the threshold's alerting samples lie inside the past range. The train file already holds values as extreme,
  so nothing is "beyond everything seen before".

**What it means:**
- When this rule speaks, it has been right on this data: 106 faults found and no false incident, over 18 station
  days, 61 days of servers and 5 hours of the testbed. When it is silent, that says little.
- **Most missed faults stay inside the usual range.** No rule that looks at one channel's level can find them. The next
  step is a rule that looks at how channels move together.
- ChronoScope has still not shown live detection better than a tuned threshold on real data. All seven sets are now used.

---

## EXP-033: Ranking channels in short faults, and live alerts, on 28 real servers (SMD)

**Date:** 2026-12-21
**Status:** COMPLETE: Test A (ranking) FAIL, a tie with the z-score, though well ahead of the shipped `rank`; Test B (live
alerts) FAIL. Plan pushed (fd13a44) before any code, code (a9c4bcc) before the measurements; each test run once.
When the plan was written, these had been read: the README, the licence and the fault label files
(their number, lengths and channel counts). Of the measurements, only the first 101 bytes of one file have been
requested, to see whether the download works; they were not looked at.

**Why:** EXP-032's ranking test failed: on faults lasting minutes, `rank` (5-minute bins, a window starting 2 h early) put
the root cause first less often than a plain z-score. A finer rule was then built on CATS, which is development data
from here on. EXP-031 and EXP-032 said a fair retest needs a team's own archive; that was too narrow. Labelled
data from outside spaceflight can test the rule too, though not whether it works on a spacecraft.

**Data:** Server Machine Dataset (Su et al., KDD 2019; github.com/NetManAIOps/OmniAnomaly, MIT): 28 servers of an
internet company, 38 measurements each, one a minute for five weeks. The first half of each is the train file, the
second half (test) holds 327 labelled faults, each with the channels that took part in it. Median fault: 12 minutes
and 4 channels; 268 last at most 2 hours. Real data, never used here.

**Rule R (new, frozen):** at the data's own sampling, two errors per channel from past samples only: jump (distance from
the mean of the 10 before) and envelope (distance outside the range of the 250 before), as in EXP-032's alerts. The
largest of each inside the fault is compared with the largest in every back-to-back stretch of the same length in the
channel's past; the score is the larger of the two rarities (-log10 of the share of stretches at least as large, plus
log10 of the excess over the largest one). The past is everything before the fault (train, then test), at most 1
million samples, earlier faults included, since a team may not have listed them.

**Development on CATS (14 scores tried, each with two choices of past, so 28 variants):** with this past, R put the
root cause first in 73% of faults and the root cause or the affected channel in 86%, against 66% and 69% for the
z-score with the same past.

**Baselines, same past:** B = largest |value - mean| / SD inside the fault. S = the pilot's `rank` as shipped.

**Test A, ranking.** Fault times are given; all 38 channels are ranked; equal scores are ordered at random (seed 33, the
same order for all methods). Measure: with n labelled channels, the share of the top n places that hold a labelled
channel, averaged over faults. **The verdict uses the 268 faults of at most 2 hours**, since that is what R is for.
- Pass rule (both): the 95% CI of the difference, resampling the 28 servers 10,000 times (seed 33), is above 0 for
  (1) R minus B and (2) R minus S.
- Always reported: all 327 faults; how often the first place is a labelled channel; chance.

**Test B, live alerts.** EXP-032's alert rule and settings, unchanged (T = 6.0; threshold k = 7.0; merging 10 steps;
reference = the train file; a server alerts when any channel does), run live on the test file with the last train
samples as the first past. Corrected event-wise F0.5 pooled over servers.
- Pass rule (both): (1) the rule's F0.5 minus the threshold's has a 95% CI above 0, resampling servers; (2) the rule
  finds at least half of the 327 faults.

**Said in advance:**
- Test B will probably fail rule 2. Rarity 6 with about 28,000 past samples needs a change some 35 times the largest
  one before. It is run because the rule is offered in live mode, and teams with slow sampling should know.
- These are computers, not spacecraft. A PASS shows the ranking is not tied to one simulated system, no more.
- SMD's labels were made by people looking at the data, and have been criticised as partly doubtful.
- The labels say which channels took part, not which one came first, so root cause is not tested.

**Procedure:** push this plan; write the code and unit tests on made-up data; download the measurements; run each test
once (the command refuses to run if its output exists); record the result, pass or fail. If Test A passes, R goes
into `pilot rank` for short faults; if not, `rank` stays as it is.

**Data used:** 84 files, digest `859472eaa82c43bb698c59a912dc9b84efd63c7b686b775827a904d3a5309a6d` (SHA-256 over the names
and SHA-256s that `smd fetch` lists).

**RESULT, Test A (ranking), FAIL.** Share of the top n places that hold one of the n labelled channels:

| | Faults of at most 2 h (268, the verdict) | A labelled channel first | All 327 faults |
|---|---|---|---|
| R (new rule) | 0.77 | 86% | 0.76 |
| B (z-score) | 0.79 | 90% | 0.79 |
| S (`rank` as shipped) | 0.62 | 71% | 0.63 |
| Chance | 0.17 | | 0.19 |

R minus B: 95% CI -0.07 to 0.03 (rule 1 not met: the test could not separate them). R minus S: 0.10 to 0.21 (rule 2
met). The 268 faults come from 27 of the 28 servers. Not planned, computed afterwards: B minus S is 0.10 to 0.23.

**RESULT, Test B (live alerts), FAIL:**

| | Found (of 327) | False alerts | Unlabelled time alerted | F0.5 |
|---|---|---|---|---|
| EXP-032's rule (T = 6) | 45 | 160 | 0.8% | 0.20 |
| Threshold (k = 7) | 315 | 4,890 | 20% | 0.06 |

The rule's F0.5 is higher (95% CI of the difference 0.05 to 0.31, rule 1 met), but it finds 14% of the faults (rule 2 not
met). Neither is usable here: one misses most faults, the other alerts a fifth of the time.

**What it means:**
- **On CATS and on SMD, the shipped `rank` does worse in faults lasting minutes than a plain z-score** at the data's
  own sampling. The gain comes from the finer sampling, not from the new rarity rule, which only ties the z-score.
- **It does not follow for spacecraft (addendum below), so `rank` stays as it is**, as the plan also says.
- **EXP-032's alert result does not carry over to data with a short past.** With about 28,000 past samples, rarity 6 asks
  for too large a change, as the plan expected. SMD is now used for both questions.

**Addendum, 2026-12-21, not planned: would a z-score in short faults hurt on ESA's spacecraft?** EXP-012 was run again on
ESA Mission 1 with its frozen method (same totals: 51 and 32 of 55), and its events split by length. A labelled channel
in the top 3:

| ESA Mission 1 anomalies | `rank`'s method | z-score (GlobalSTD) |
|---|---|---|
| At most 2 h, before 2007 (method developed here) | 25 of 25 | 22 of 25 |
| At most 2 h, from 2007 | 21 of 21 | 19 of 21 |
| Longer, from 2007 | 30 of 34 | 13 of 34 |

So on real spacecraft telemetry with years of history, the shipped method is at least as good in short faults too, and
switching by length would have been a step back. These events were used before, so this guards a decision; it is not a
new score. CATS and SMD differ in many ways (58 days and 5 weeks of history, simulated and servers), and nothing here
says which difference matters.

---

## EXP-032: Root cause and live alerts on the CATS simulated system (200 labelled faults, root cause channel given)

**Date:** 2026-12-20
**Status:** COMPLETE: Test B (live alerts) PASS, Test A (root cause ranking) FAIL. Plan pushed (c2bf912) before any
code and before the data file was downloaded; each test run once.

**Why:** EXP-031 failed, and SMAP/MSL and ESA Missions 1 to 3 are now all used. CATS is fresh, and unlike the others
it names, for every fault, the channel where it first showed (the root cause). So it tests ranking and cause-finding,
which no earlier test could check against a root cause label.

**Data:** Controlled Anomalies Time Series v2 (Solenix, Zenodo record 8338435, CC BY 4.0): `data.parquet`
(554,563,684 bytes, md5 824309369c26902aa520e4b5209977f7) and `metadata.csv` (md5 cb52d1d73bf4bb54ebbfb466b94618de).
A simulated system, 5 million rows at 1 Hz: 4 commands, 3 external stimuli and 10 telemetry channels; the first
1 million rows are nominal; 200 faults in the rest, no overlaps. Root causes are 7 of the telemetry channels (bed1,
bed2, bfo1, bfo2, bso1, bso2, bso3); each fault also names one affected channel (cfo1, cso1 or ced1). Only the 10
telemetry channels are used.

**Test A, ranking (the pilot's `rank` as shipped):** all 5 million rows of the 10 telemetry channels go into a pilot
store; no events are marked as known. For each fault, `rank(store, start, end, baseline_days=14)` ranks the 10
channels (EXP-012's frozen method on 5-minute bins). Settings are the shipped ones; nothing is tuned.
- Baseline B: rank channels by the largest |value - mean| / SD inside the fault, mean and SD from the first 1 million
  rows (SD at least 1e-6).
- Chance: 1 in 10 for the top channel.
- Pass rule (both): (1) ChronoScope's top channel is the root cause more often than B's: 95% CI of the paired
  difference in hit rate, resampling faults 10,000 times (seed 32), above 0; (2) the root cause is in ChronoScope's top 3
  for at least half of the faults.
- Always reported: top-1 and top-3 rates for root cause, and for root cause or affected channel, for both; by fault
  category; how often ChronoScope flags the root cause at all (score >= 3.29); and, with no effect on the verdict,
  ChronoScope's flagged channels ordered by their first unusual 5-minute bin (its "which moved first" hint).

**Test B, live alerts (settings frozen from development on SMAP and MSL, nothing tuned on CATS):** after EXP-031,
variants were tried on SMAP and MSL, both now development data (594 settings for the method, 59 for the threshold, all
on those two). Frozen: the jump + envelope rarity (no shape score) at **T = 6.0**, against the threshold at **k = 7.0**,
same jump (10 steps), envelope (250 steps), merging (10 steps) as EXP-031. Reference = each channel's first 1 million
rows; the test is rows 1,000,000 to the end, run live (each step sees only the past). The system alerts when any of the
10 channels does.
- Pass rule (both): (1) the method's corrected F0.5 is above the threshold's: 95% CI of the difference, resampling
  calendar days of the test part 10,000 times (seed 32), above 0; (2) the method finds at least half of the 200 faults.

**Said in advance:**
- CATS is simulated and noise-free, and its authors made its faults "obvious" (large spikes, oscillations). A simple
  threshold may do very well, and a tie in Test B is likely.
- ChronoScope's ranking was built to find affected channels, not root causes (EXP-012). Each fault's affected channel
  is a controlled output that may move more than the root cause, so both rankings may point to it. A root cause hit rate
  near the affected-channel rate would say ChronoScope finds where a fault shows, not where it starts.
- The pilot ranks on 5-minute bins; CATS faults are short and spread from root cause to affected channel within
  seconds to minutes, so the "which moved first" hint has coarse timing here.
- A PASS on simulated data is a screening result. It would not replace a team's own labelled archive.

**Procedure:** push this plan; download and check the files; write the code and unit tests on made-up data; run both
tests once (each refuses to run if its output file exists); record the result, pass or fail.

**Run notes:** `data.parquet` matched its md5. The first `rank` run stopped at its first fault with a time zone error
in the test code (the store was built with zone-aware times; `pilot ingest` stores UTC without a zone). Nothing was
scored or written; the store was rebuilt the way ingest does it and the test run once.

**RESULT, Test B (live alerts), PASS:**

| | Found (of 200) | False alerts | Corrected precision | Recall | F0.5 |
|---|---|---|---|---|---|
| ChronoScope (jump + envelope, T = 6) | 153 | 58 | 0.72 | 0.77 | 0.73 |
| Threshold (k = 7) | 101 | 169 | 0.37 | 0.51 | 0.39 |

95% CI of the F0.5 difference, resampling the 47 days: 0.29 to 0.39 (rule 1 met); 153 of 200 found (rule 2 met).
Found by ChronoScope only: 55; by the threshold only: 3. Both alert on about 0.05% of unlabelled time.

**RESULT, Test A (which channel caused it), FAIL:**

| Share of 200 faults | Root cause ranked 1st | Root cause in top 3 | Root cause or affected 1st | Affected channel 1st |
|---|---|---|---|---|
| ChronoScope (`rank` as shipped) | 0.55 | 0.81 | 0.67 | 0.12 |
| Baseline B (largest z inside the fault) | 0.69 | 0.85 | 0.70 | 0.01 |
| ChronoScope's "which moved first" order (reported only) | 0.31 | 0.39 | 0.38 | 0.07 |

Chance for the 1st place: 0.10. 95% CI of ChronoScope minus B for the root cause in 1st place: -0.21 to -0.06
(rule 1 not met); root cause in top 3 for 81% (rule 2 met). ChronoScope flags the root cause (score >= 3.29) in 40% of
faults. By category, ChronoScope ties or beats B only in categories 1, 7, 10, 12 and 13; both miss most of category 12
(3 of 20).

**What it means:**
- **Live alerts:** frozen on two NASA spacecraft and run once on a system it had never seen, ChronoScope's jump +
  envelope alerts found half again as many faults as an equally frozen threshold, with a third of its false alerts. This
  is the first live detection test ChronoScope has passed. It is one simulated, noise-free system, so it is a
  screening result, and the settings came from development after EXP-031 failed (said in the plan).
- **Root cause:** ChronoScope's ranking puts the root cause first far above chance (55% against 10%) but below a plain
  z-score inside the fault (69%). The ranking was built for long events on 5-minute bins with a window that starts 2 h
  early; CATS faults last minutes, so the bins and the early window dilute them. Its "which moved first" order, on
  5-minute bins, is worse than its score order. Ranking short faults needs finer bins than the shipped method uses.

---

## EXP-031: Live one-channel alerts on NASA's SMAP and MSL telemetry, settings frozen on MSL, tested once on SMAP

**Date:** 2026-12-20
**Status:** COMPLETE: FAIL. On SMAP, ChronoScope found more anomalies than the tuned threshold (48 vs 30 of 68) but
raised 311 false alerts against 34, so its F0.5 was lower (0.13 vs 0.45). Plan pushed before any EXP-031 code (commit
959ab69), freeze record pushed before SMAP was scored (a01b232), SMAP run once.

**Question:** run live (each step sees only the past), with every setting frozen on one spacecraft, do ChronoScope's
one-channel alerts find labelled anomalies on a second spacecraft better than a simple threshold tuned the same way?
EXP-025 could not separate ChronoScope from a tuned threshold on ESA-Mission3 (a tie), and ESA Missions 1 to 3 are
used up for detection. This is a fresh test on public data that the method has never seen.

**Data:** NASA's labelled SMAP and MSL telemetry (Hundman et al., KDD 2018, the "telemanom" set): 82 rows in
`labeled_anomalies.csv`, one train and one test array per channel. Column 0 is the telemetry value, scaled to about
-1..1; the other columns are commands sent, encoded 0/1. NASA's own download (s3 `telemanom/data.zip`) now answers
403, so the arrays come from a public copy (github.com/imperial-qore/TranAD, `data/SMAP_MSL/`). All 82 test arrays
have exactly the length the label file gives. The fetch step records a SHA-256 of every file, and the result names them.
- MSL: 27 channels, 36 labelled anomalies. **Development (tuning) data.**
- SMAP: 54 channels, 68 labelled anomalies. **Test data, run once.** The label file lists P-2 twice with two
  overlapping labels; they are joined into one anomaly (steps 5300 to 6575).

**Method M (ChronoScope, one channel, live):** at every step of a channel's test array, three errors computed from
past values of column 0 only:
1. jump: distance of the value from the mean of the 10 steps before it;
2. envelope: how far the value lies outside the min..max of the 250 steps before it (0 inside);
3. shape: EXP-018's eleven shape features of the last S steps, turned into normal scores and scored by the mean
   distance to the 5 nearest train windows (EXP-025's shape score; half of the train windows, chosen with a fixed
   seed, are the basis, the other half give the distance's tail).
Each error becomes a rarity against the same error over that channel's **train** array (taken as normal, as the data's
authors intend); the channel's rarity is the largest of the three; an alert is raised where it reaches T. Alerts at
most 10 steps apart are one alert.

**Baseline B (tuned threshold):** alert where the value is more than k train SDs from the train mean (SD at least
0.01, since some train arrays are constant). Same merging.

**Same for both:** no alerts in the first 250 steps of a test array (no labelled anomaly starts there). Command
columns are not used by either.

**Tuning on MSL (development, so optimistic):** objective = ESA-ADB's corrected event-wise F0.5 (as in EXP-015),
pooled over MSL's channels. M: S in {25, 50, 100}, T from 1.5 to 8 in steps of 0.25. B: k from 1 to 30 in steps of
0.5. Every setting tried is counted in the freeze record. The best setting of each is frozen before SMAP is run.

**Scoring:** an anomaly is found if an alert overlaps it; a false alert overlaps no anomaly; corrected precision =
found / (found + false alerts) x the share of unlabelled steps without an alert; F0.5 from that and recall (share of
anomalies found). Pooled over the spacecraft's channels.

**Pass rule (both, on SMAP):**
1. M's F0.5 is higher than B's: the 95% CI of the difference, resampling SMAP's 54 channels 10,000 times
   (seed 31), lies above 0.
2. M finds at least half of SMAP's 68 anomalies.

**Always reported:** found, false alerts, corrected precision, recall and F0.5 for M and B on SMAP and MSL (MSL
marked as tuned on); anomalies found by M and not by B, and the reverse; results by NASA's two classes (point and
contextual); how many steps before or after the labelled start the first alert came.

**Said in advance:**
- This tests detection on one channel at a time. It does not test cause-finding, and it does not test ChronoScope's
  rule that needs several channels to agree.
- SMAP and MSL are widely used, and widely criticised: Wu and Keogh (2021) argue that many of their anomalies can be
  found by a one-line rule and that some labels are doubtful. A tie with the threshold is quite possible, and a FAIL with
  a tie will be reported as "could not separate them".
- Train arrays may hold unlabelled oddities; both methods are affected the same way.
- Published results on this data use other scoring rules, so they are not compared here.
- A PASS would show that the alerts carry over from one spacecraft to another on this data. It would not replace a
  test on a team's own labelled archive.

**Procedure:** push this plan; write the code and its unit tests; tune on MSL; push the freeze record; then run SMAP
once (the test refuses to run if its output file exists) and record the result, pass or fail.

**FREEZE RECORD, 2026-12-20 (SMAP not scored yet):** `src/chronoscope/spacecraft/nasa_smap.py`. Data checked by
`fetch`: label file SHA-256 `057ce2d6c8875982bf4e5404aefea14efdcbce413d80826d2b737c95b59b7539`; digest of the 162
arrays' SHA-256s `38c908deece892d02726f8d7d3841e1d1dac5f574aad40bec37c84a95a75ecde`. 140 settings tried on MSL
(81 for M, 59 for B), nothing else. Frozen: **M with S = 25 steps, T = 8.0**; **B with k = 6.0**.

MSL (tuned on, so optimistic): M found 27 of 36 anomalies with 21 false alerts (corrected precision 0.47,
F0.5 0.51); B found 19 of 36 with 22 false alerts (precision 0.41, F0.5 0.43).

Said openly: M's best T is the top of the planned grid. F0.5 is flat from 7.5 to 8.0 (27 found, 21 false at both,
for S = 25), and the grid was not widened after seeing this. Alerts cover about 16% of MSL's unlabelled test time for
M and 11% for B, mostly long stretches where a test array sits outside its train range.

**RESULT on SMAP (run once, 2026-12-20, frozen S = 25, T = 8.0, k = 6.0):**

| | Found (of 68) | False alerts | Unlabelled time alerted | Corrected precision | Recall | F0.5 |
|---|---|---|---|---|---|---|
| M (ChronoScope) | 48 | 311 | 17% | 0.11 | 0.71 | 0.13 |
| B (threshold, k = 6) | 30 | 34 | 4% | 0.45 | 0.44 | 0.45 |

- Rule 1 (F0.5 above B, CI above 0): **fail.** 95% CI of F(M) - F(B), resampling channels: -0.71 to -0.03.
- Rule 2 (at least half found): pass, 48 of 68.
- By class: point anomalies M 36, B 28 of 42; contextual M 12, B 2 of 26.
- Found by M and not by B: 19. Found by B and not by M: 1 (G-3, steps 4200 to 4250).

**Where the false alerts came from (looked at after the result; no effect on the verdict):** 295 of the 311 come from
six channels (T-3 85, D-6 54, D-3 50, A-6 40, F-2 36, E-8 30), and on every SMAP channel the alerts at T = 8 came from
the shape score, not from jump or envelope. The shape score's rarity uses an exponential tail fitted to about 1,400
train windows per channel, and on these channels test windows that are merely unlike the short train array get
rarities far above 8. MSL did not show this, so tuning there could not catch it.

**Also after the fact, not a result:** the same rule without the shape score (jump and envelope only, T = 8) finds 17
of 68 on SMAP with 2 false alerts (F0.5 0.59), and 9 of 36 with 9 false alerts on MSL (F0.5 0.41). This was chosen
after seeing SMAP, so it shows nothing; SMAP and MSL are now both used, so it would need fresh labelled data to test.

**What it means:**
- ChronoScope's live one-channel detector, as built for EXP-025, does not carry over from MSL to SMAP. It reaches more
  anomalies than a threshold, the contextual ones especially, but at a false-alert rate no operator would accept.
- The weak part is the shape score's fitted tail on short references. A detector meant for a team's archive should
  not let one score with a fitted tail raise an alert alone, or should need a longer reference before it does.
- Together with EXP-015 and EXP-025, ChronoScope has not shown live detection better than a tuned threshold. Its
  claims stay with ranking, cause hints and the operator tools.

---

## EXP-030: The pilot kit on 11 days of real ISS telemetry recorded by others

**Date:** 2026-12-20
**Status:** COMPLETE. Nothing in the data is labelled, so this is not an accuracy test: it measures how often the
frozen ranking calls something unusual on real station telemetry with a short history, and what stands out most.

**Question:** NASA's feed has sent nothing since recording began (EXP-028). An older recording made by others
covers 6 to 17 August 2025. Does the pilot kit read it, and what does the ranking say, window by window?

**Data:** [iss-dashboard/ISS-Telemetry-Data](https://github.com/iss-dashboard/ISS-Telemetry-Data) at b550dd8 (its
last commit, 2025-08-17), published "to use as you see fit": 41 CSV files without a header row, one row a minute
(Unix time, then values), 165 columns, 2025-08-06 09:01 to 2025-08-17 15:47 UTC, 1,891,687 values. Which ISS Live
item each column holds was not published, so each column is named after its file and position
(`cmg_wheel_speed_1`, `total_mass`). 74% of the minutes are there; the longest gap is 63.8 hours (14 to 16 August).
`iss_feed.py archive` downloads and converts it; `examples/pilot/iss_archive.yaml` reads the result.

**Setup:** `pilot ingest` (6.5 s), then `scripts/iss_archive_scan.py`: `pilot rank` (EXP-012's frozen method) on
every 30-minute window from 10 August 10:00 to 17 August 15:30 UTC. The ranking needs about 4 days of history
before a window and refuses earlier ones. A channel counts as flagged at a score of 3.29 or more.

**Results:**
- The first ingest failed: since the change that reads only the new lines of a growing CSV file (pull request #55),
  `pilot ingest` read a .csv.gz file's compressed bytes as text and stopped ("cannot read ... 'utf-8' codec can't
  decode byte 0x8b"). The ISS recordings were affected too, since `iss_feed.py get` writes .csv.gz. Fixed with this
  experiment: a compressed file is read whole, by name, as before.
- 215 windows ranked; 132 fell in the gaps and were skipped.
- 151 windows (70%) had at least one channel flagged; per window, the median was 1 flagged channel, the 90th
  percentile 11, the most 16.
- The channel most often on top of a flagged window was `solar_beta_angle` (27 windows). It drifts slowly (from
  -35.7 to -33.0 degrees over the 3 days before 12 August), so every day takes it beyond anything in a reference of
  a few days; its whole cycle takes about two months.
- The highest scores, 12 August 14:00 to 18:00 UTC: `ku_band_3` (35.8), then the seven `ssrms_joints` columns
  (Canadarm2's joint angles, up to 33.7). After at least three days without moving (joint 3 at 45 degrees, for
  example), every joint swept through 80 to 300 degrees in those hours: the arm was moved. `ku_band_3` left a value
  it had held for three days (1653.5) in the same hours.
- Next, 11 August 09:00 to 11:00 UTC: `stbd_thermal_radiator_1` (32.5) stopped moving, held at -0.4 after ranging
  from -30 to -0.4 in the 3 days before.
- Crew-10's Dragon left on 8 August 2025 (hatch closed 20:20 UTC, undocked 22:15 UTC, according to NASA's station
  blog); `total_mass` drops by 13,719 (from 485,727) at 20:32 UTC. The ranking could not be asked about it: only
  2.5 days of history come before.

**What it means:**
- The pilot kit handles a real station's telemetry at this size (165 channels, 11 days, ingested in seconds) once
  compressed files are read again.
- The strongest answers point at real operations that the data itself confirms: the robotic arm moved, a radiator
  stopped. They are operations, not faults; telling those apart needs the team's schedule (the known-events list).
- With 4 to 7 days of history the ranking flags something in most half-hour windows, far too often for alerts,
  as its own warning says (it needs months of history). Slowly drifting channels such as orbit geometry are the
  main cause. A team should load months of history before relying on the flags.

**What it does not show:** accuracy (no labels); anything that depends on which item a column is; how the ranking
behaves on this station with months of history.

---

## EXP-029: How long a live round takes once a store holds a year of telemetry

**Date:** 2026-12-19
**Status:** COMPLETE. A software measurement with invented telemetry on one computer, not an accuracy test. No pass
bar was set beforehand: the first run showed the problem, the second measures the change made for it (DEC-038).

**Question:** `pilot watch` reads new data, checks alerts and writes reports every round (default every 60 s). Does
a round stay short when the store holds months of history, as a team's would after a while?

**Setup:** `scripts/store_benchmark.py --channels 20 --step 10 --days 365` (and `--days 30`): a store of 20 numeric
channels with a sample every 10 s for a year (3,153,600 samples each), one anomaly marked a week before the end,
then rounds that each bring one new minute in a new CSV file. Same script, same computer (4 cores), Python 3.13;
main at 8e1752d against the chunked store.

**Results:**

| | One file per channel (main) | Chunks (DEC-038) |
|---|---|---|
| One round with a new minute, a year of history | **39.8 s** (median of 3) | **1.0 s** (median of 5) |
| One round with a new minute, 30 days of history | 4.1 s | 0.8 s |
| First round, which writes the report | 48.4 s | 7.0 s |
| Building the store | 37.0 s | 27.5 s |

Where a year's round went before (measured separately on the same store): rewriting every channel's whole file to
add a minute, 27 s; the alert check reading a year per channel, 6.6 s; the late-data check, 5.6 s per marked
anomaly, each round; finding the latest sample, 1.1 s. A round grew with the history and passed the 60 s interval
at about 30 channels. With chunks a round rewrites one file of at most 100,000 rows per channel and reads the
year's range from meta.json.

**What it does not show:** a team's data or computer; channels with words (status channels read and write
somewhat slower); a single CSV file that grows all the time, which is still read whole each round (one file per
pass or per day is read once). Not run on Windows or macOS, where CI runs the pilot commands but not this script.

**Addendum, 2026-12-19 (one CSV file that grows):** the case left out above, a logger that keeps appending to one
file, after live mode was changed to read only the lines added since the last round once the part read before is
found unchanged (a SHA-256 of it). Same script with `--one-file`: the whole history is one CSV file, which the
first round reads, and each round appends its minute to that file. Same computer.

| One round with a new minute | main (8e1752d) | Chunks (DEC-038) | Chunks, reading only new lines |
|---|---|---|---|
| 30 days of history in one 38 MB file | 11.9 s (median of 3) | 7.6 s (median of 3) | **1.0 s** (median of 3) |
| A year in one 466 MB file | 148.8 s (median of 2) | 96.9 s (median of 3) | **1.3 s** (median of 5) |

Before, every round read and parsed the whole file again and merged all of it into the store. Now a round hashes
the part read before (about 0.4 s for 466 MB here) and reads the new lines. The first round still reads the whole
file once: for the year 121 s on main, 86 s on the chunked store, 88 s with this change.

**Second addendum, 2026-12-19 (many channels):** the runs above had 20 channels; a spacecraft's housekeeping often
has hundreds (NASA's public ISS Live feed has 298) and bigger ones thousands. Same script with `--channels 300` and
`--channels 1000`, a sample every 60 s for 30 days (43,200 samples per channel), one new minute per round. Same
computer. "Before" is commit 6240138 for 300 and 1,000 channels and d2c0b8a for 20 (live alerts that check every
stored sample, then the watch's health note), whose rounds take as long as main's (20 channels, a year: 0.99 s
against 1.03 s).

| One round with a new minute | Before | Small last chunks (DEC-038 amendment) |
|---|---|---|
| 300 channels, 30 days | 7.8 s (median of 3) | **2.0 s** (median of 5) |
| 1,000 channels, 30 days | 27.8 s (median of 3) | **7.0 s** (median of 3; 4.3 to 7.2 s) |
| 20 channels, a year at 10 s | 0.99 s (median of 3) | **0.25 s** (median of 3) |
| First round, which writes the report: 300 / 1,000 channels | 13.4 s / 46.2 s | 12.2 s / 41.3 s |

Before, about two thirds of a round went to rewriting each channel's newest chunk (here 43,200 rows) and reading it
back for the alert check, and splitting one new sample into numbers and words took 1.6 ms per channel. At about
28 ms per channel, a round would have passed the default 60 s interval at about 2,000 channels (extrapolated);
now it takes about 7 ms per channel. Times varied by up to about a sixth between runs on this shared computer. The cost moves to reports, which may read up to about 20 small files per channel at the end of a store:
ranking a 30-minute window in 5 days of 1 Hz data for 40 channels took 2.7 s against 2.4 s with big chunks only.

**What it does not show:** months of live rounds, where the small last chunk is at its largest (5,000 rows) and
chunks are merged every 100,000 rows or so (tested for correctness, not timed over a long run); status channels;
other computers.

---

## EXP-028: Can GitHub's runners record NASA's ISS Live feed?

**Date:** 2026-12-19
**Status:** IN PROGRESS. Connecting, subscribing and stopping on silence work; the feed sent nothing in any run
(2026-12-19 02:26 UTC to 2026-12-20 00:20 UTC). Saving to a published release failed on main and was changed.
GitHub started three of the first six three-hourly scheduled runs (one over two hours late) and none of the first
five hourly ones, so a recording run now starts the next one itself (DEC-037). Rates and volume are still to be
measured.

**Question:** Can a GitHub Actions job hold a connection to ISS Live, subscribe to every public channel and record
every update? How many updates arrive, how big is a three-hour file, and how long after the feed's own time does an
update arrive?

**Setup:** `.github/workflows/iss-live.yml` on pull request #49, then on main; Python 3.12, `lightstreamer-client-lib` 2.2.3;
server `https://push.lightstreamer.com`, adapter set `ISSLIVE`, the fields Lightstreamer's ISS Live demo asks for
(TimeStamp, Value, Status.Class, Status.Indicator, Status.Color, CalibratedData). The channel list, fetched from the
demo's `PUIList.xml` on the runner, has 298 channels.

**Runs (UTC; 2026-12-19 unless marked):**

| Run | Time | What was asked | What came back |
|---|---|---|---|
| 50431593442 | 02:26-02:31 | All 298 channels, MERGE with snapshot, unfiltered | Nothing in 5 minutes |
| 50432302667 | 02:34-02:36 | The same, printing connection events | Connected (WS-STREAMING), subscription added; nothing in 2 minutes |
| 50441379333 | 04:07-04:14 | `check --variants`, 60 s each: the demo's own request (8 channels, one subscription each, "unlimited"); TIME_000001 alone; all channels with 2 fields; all channels "unlimited"; all channels unfiltered | Every subscription added; nothing in any of them |
| 50442400189 | 04:17-04:23 | `check`, then `record` with the silent-feed stop (5 minutes on pull requests) | Nothing; the run stopped itself, passed, and left its summary and the channel list in the draft release (`"feed_silent": true`, dispatching unfiltered, the server's maximum frequency "unlimited") |
| 50443489174 | 04:29-04:35 | The same, on the pull request's last commit | Nothing; same result |
| 50444944182 | 04:44-05:05 | First run on main (started by hand), to the end of the slot | Nothing for 20 minutes, so it stopped; adding its summary to the month's published prerelease failed: HTTP 422, "Cannot upload assets to an immutable release" |
| 50450506527 | 05:45-06:05 | The same after the change to draft releases | Nothing for 20 minutes; summary and channel list saved to the month's draft |
| 50489131059 | 12:46-13:07 | Scheduled (12:41 slot) | Nothing for 20 minutes; saved |
| 50528870910 | 19:18-19:38 | Scheduled (18:41 slot) | Nothing for 20 minutes; saved |
| 50548092501 | 22:30-22:35 | Pull request #59 (hourly triggers), 10 minutes | Nothing for 5 minutes; stopped and saved |
| 50556806945 | 20 Dec, 00:00-00:20 | Scheduled (the 21:41 slot, 2 h 19 min late) | Nothing for 20 minutes; saved |

**Scheduled starts (cron `41 */3 * * *`, on main from 04:44 UTC):** of the six slots from 06:41 to 21:41 UTC, GitHub
started 12:41 (5 minutes late), 18:41 (37 minutes late) and 21:41 (at 00:00 the next day, 2 hours 19 minutes late);
06:41, 09:41, 15:41 and the next day's 00:41 never started. With the hourly cron `41 * * * *` (on main from 03:23
UTC on 2026-12-20), GitHub started none of the five slots from 03:41 to 07:41 (checked at 08:22). GitHub's
documentation says scheduled runs can be delayed or dropped when Actions is busy; other users report scheduled runs
9 to 17 hours late or missing since late August 2026 (GitHub community discussions 215300, 215438 and 215554).

**What it means:**
- The recorder's side works on GitHub's runners: the connection, the subscriptions (unfiltered dispatching was
  accepted), the stop on silence, and uploads to a draft release. A published release in this repository takes no
  files (immutable releases), so the month being recorded is now a draft and is published when the month ends.
- GitHub's scheduler is not dependable enough for a recorder that should run around the clock, with a trigger every
  three hours or every hour. A run that is getting data now starts the next one itself at the end of its slot, so
  once a run hears the feed, recording goes on without the scheduler; the hourly schedule only restarts it after
  the feed has been off, possibly hours late (DEC-037).
- The silence is the feed's: the demo's own request got nothing either, and not even a snapshot came, so the server
  seemed to hold no recent values at all. Another project that reads the feed reports it silent from 2026-07-22 to
  2026-07-28. How long this silence lasts is not known.

**Still to measure, once the feed sends:** updates per hour and per channel, bytes per three-hour file, the share of
time with the station's signal acquired, and the delay from the feed's time to receipt. The first scheduled runs
that hear the feed will give them.

**What it does not show:** anything about ChronoScope's answers on this data.

---

## EXP-027: Do EXP-006's reverse edges (Kp -> Bz) come from how Kp is joined to the hours?

**Date:** 2026-12-18
**Status:** COMPLETE: yes. Joining Kp only after its interval ends removes every reverse edge (board task t12, DEC-035).

**Question:** EXP-006's 6 weak reverse edges (|val| <= 0.074) were blamed on autocorrelation at large N and solar-cycle
common mode. GFZ stamps each Kp at the start of its 3-hour interval and the hourly matrix joined it from there, so
hours inside an interval saw a Kp that also summarises their future. Do the reverse edges go when Kp is joined only
after its interval ends, and does removing a 27-day trailing mean (common mode) matter?

**Checked first on synthetic data** (`tests/unit/test_kp_timing.py`): an AR(1) Bz driving a 3-hour block Kp.
Start-stamping alone makes a reverse edge (lag 1, |r| > 0.3) and a scorecard FAIL; end-stamping removes it (seeds 0-2).

**Data:** NOAA's daily m1m magnetometer files from NASA's SDB mirrors (all 3,355 days, 2016-07-26 to 2026-01-30; 7
downloads failed on the first try and were fetched again when read), through the corpus writer (4,297,579 of
4,831,200 minutes kept). GFZ definitive Kp (28,017
intervals, 2016-07-01 to 2026-02-01). Hourly matrix: 83,400 rows, 73,003 hours with field data. Field-only variables
(bz_min, bt_max, kp), as in EXP-006. EXP-006 used CDAWeb's 1-second field data; these are NOAA's 1-minute averages.

**Method:** PCMCI (ParCorr), tau_max 6, alpha 0.01 (EXP-006's settings), raw and with the 0.1 floor, four runs: Kp
joined from interval start or end, detrend 0 or 27 days. GitHub Actions run 50227143405
(`scripts/kp_timing_experiment.py`, `.github/workflows/causal-experiments.yml`), about 20 s per PCMCI run. Run again
on PR #46 after rebasing onto DEC-034's reader (run 50230703113): the same numbers, with no failed downloads.

**Results:**

| Kp joined from | Detrend | Reverse edges | Largest reverse \|val\| | Raw scorecard | bz_min -> kp (strongest) | corr(bz_min, kp) |
|---|---|---|---|---|---|---|
| Interval start (old) | none | 7 | 0.068 | FAIL | lag 1, -0.195 | -0.50 |
| Interval start (old) | 27 days | 6 | 0.066 | FAIL | lag 1, -0.196 | -0.50 |
| Interval end (new) | none | **0** | - | **PASS** | lag 3, -0.111 | -0.38 |
| Interval end (new) | 27 days | **0** | - | **PASS** | lag 3, -0.113 | -0.38 |

- With the 0.1 floor every run passes; the floored graph is bz_min -> kp alone (lag 1 when start-joined, lag 3 when
  end-joined).
- End-joined, bz_min -> kp is found at lags 1 to 6 (lag 2 -0.074, lag 3 -0.111, lag 4 -0.048).

**What it means:** the reverse edges were made by the Kp timing, not by autocorrelation or common mode: removing the
look-ahead removes all of them, and a 27-day detrend changes nothing either way. EXP-006's interpretation is
corrected here; its PASS with the floor stands. The coupling is still found with the right sign, but weaker and later
(lag 3), because each hour now sees only a Kp whose interval has ended. Results built on start-stamped matrices
(EXP-005 to EXP-007, and saved graphs) carry the look-ahead.

**What it does not show:** plasma variables (speed, density, Ey), which come with DEC-034's corpus; that PCMCI finds
causes in spacecraft telemetry (no labelled causal data exists for that).

---

## EXP-026: NOAA's own DSCOVR files, read by ChronoScope: how much there is and whether it behaves like CDAWeb's

**Date:** 2026-12-18
**Status:** COMPLETE. An engineering check on real data (board task t10), no pass bar. It found and fixed one reader bug.

**Question:** DEC-006 left plasma after 2019-06-27 (where CDAWeb's DSCOVR_H1_FC stops) to NOAA's archive. Where can
ChronoScope still get NOAA's Level 2 one-minute files, how complete are they, and do the rows ChronoScope's new reader
(`ingestion/ncei_dscovr.py`, DEC-034) writes look like the data they extend?

**Data:** NOAA's daily DSCOVR files (f1m = Faraday cup plasma, m1m = magnetometer, netCDF3) from NASA's Solar Data Base
mirrors; NCEI's own listing now redirects to a browser app with no plain listing. GFZ Potsdam's definitive Kp. Run on
GitHub's runners (`.github/workflows/space-weather.yml`, `scripts/space_weather_check.py`): the sandbox reaches neither.

**Method:** (1) every monthly listing from July 2016: days with a file per product, gzipped files, failed downloads;
(2) two days a month with both files (230 days, 460 files) through the corpus writer: NOAA's own flags, then rows kept or
dropped by each gate; an hourly matrix from those days joined with GFZ Kp, compared before and after 2019-06-27;
(3) one f1m day a year: per plasma variable, fill count, NOAA's published valid range, and minutes that range blanks.

**Results** (runs 50228220131 and 50229081086; the second is after the fix below):

| | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Days with files (f1m = m1m) | 159 | 360 | 359 | 365 | 365 | 352 | 365 | 365 | 348 | 288 | 30 |
| Plasma minutes kept, sample days (%) | 92.7 | 98.2 | 95.0 | 49.0 | 78.7 | 96.4 | 94.1 | 92.7 | 90.8 | 59.7 | 22.3 |
| Field minutes kept, sample days (%) | 99.6 | 98.9 | 95.5 | 51.0 | 80.4 | 98.1 | 95.4 | 97.9 | 94.1 | 68.9 | 48.9 |
| f1m minutes NOAA marks "error" (%) | 0 | 0 | 0 | 0 | 0 | 0.7 | 1.2 | 4.8 | 2.9 | 5.0 | 24.7 |

- Files run from 2016-07-26 to 2026-01-30 (3,356 days each product); nothing from February 2026 on. Short months
  include 2021-10 (18 days), 2024-09 (22), 2025-02 (20), 2025-06 (23), 2025-08 (13), 2025-09 (2), 2025-12 (16). No file
  was gzipped. 4 of 460 downloads failed on one mirror; the reader now tries the same file on the others.
- Most dropped minutes are NOAA's fill: 49% in 2019 and 20% in 2020 (DSCOVR's safe hold, 2019-06-27 to early March
  2020), 31 to 35% in 2025. The magnetometer's minutes are almost all marked normal; the plasma's "error" share grows
  from 2021 and is a quarter of January 2026's sample.
- **Reader bug found and fixed.** In the first run the corpus writer kept **0%** of 2016-2018 plasma (all dropped as
  fill). The per-variable check showed why: NOAA's files up to mid-2019 give proton_vx/vy/vz_gse the bulk speed's
  valid range (189 to 1111 km/s; 169 to 1516 in 2016), so every negative vx minute was masked. From mid-2019 the range
  is -1111 to 1111. Vector components are now checked by size when the published range sits above zero (unit tests
  for both layouts); 2016-2018 kept rose to 93-98%.
- Physics check (hourly, sample days, GFZ Kp):

| | Hours with field | Hours with plasma | corr(Bz min, Kp) | corr(Ey, Kp) | Median speed | Median density |
|---|---|---|---|---|---|---|
| Before 2019-06-27 | 1,689 | 1,674 | -0.553 | 0.398 | 416 km/s | 6.9 /cc |
| After 2019-06-27 | 3,136 | 3,089 | -0.499 | 0.459 | 435 km/s | 7.0 /cc |

**What it means:** NOAA's files can fill DEC-006's plasma gap from 2019-06-27 to 2026-01-30, minus the safe hold and a
thin 2025, and the rows behave like the earlier data (same sign and size of the Kp coupling, similar medians).
Without the per-variable check, `--source ncei` would have silently built a corpus with no 2016-2018 plasma.

**What it does not show:** that NOAA's 1-minute averages equal CDAWeb's 1-second H1 samples minute by minute (CDAWeb is
unreachable from the runners, so no side-by-side was possible); anything after January 2026 (no definitive files on
the mirrors; SWPC stopped processing DSCOVR on 2026-06-30, and SOLAR-1's archive location is not known yet).

---

## EXP-025: A "heads-up" feed: does a rolling, shape-aware detector find events a tuned threshold misses, within an alert budget?

**Date:** 2026-12-12
**Status:** COMPLETE: FAIL, "could not separate them" (a tie, as predicted). Plan written before any EXP-025 code. Utsav chose this approach on 2026-12-12 (options 1+2+3 of the
live-detection review). Nothing on Mission3 is scored for detection until the freeze record below is pushed.

**Question:** run live, with settings frozen on other missions, does ChronoScope raise heads-up alerts for events
(anomalies and rare events) that an equally tuned simple threshold misses, while staying within an alert budget an
operator would accept?

**Why it is framed this way (said openly: the framing was chosen after EXP-015 failed).** Operators already have limit
alarms. A second feed is only useful if it catches what those limits miss, with few enough extra alerts to read. EXP-015's
F0.5 weights one false alarm against one found event; here the false alarms are capped by a budget and the score is
events found. EXP-015's F0.5 is still reported for comparison, with no effect on the verdict.

**Three changes to EXP-015's detector (`src/chronoscope/spacecraft/headsup.py`):**
1. **Rolling reference.** Each calendar month, each channel's reference is rebuilt from its own previous R months,
   leaving out bins within 2 h of the detector's own alerts. **No labels are used at any point**, not even past ones,
   so it runs the same way on a team's archive with no labels. A warm-up of 6 months gives no alerts.
2. **Shape score.** Every 15 minutes, a causal window of the last S bins (5-minute bin means) is summarised by EXP-018's
   eleven shape features, turned into normal scores against reference windows of the same channel, and scored by the
   mean distance to its 5 nearest reference windows (a random sample of reference windows, fixed seed). This targets
   EXP-015's weak spot: events touching 1 to 3 channels (5 of 23 found).
3. **Alert budget.** A channel's rarity per bin is the largest of its jump, envelope and shape rarities, each against
   its rolling reference. Alerts use EXP-015's agreement rule (3 channels at T3, 2 at T2, or 1 at T1), alerts up to
   1 h apart are one. The thresholds are set to keep false alerts within budget on development data.

**Alert budget (fixed now):** at most one false alert a week (4.35 a month) on the test. Settings are chosen for at most
2 a month on development data, to leave room for the move to a new spacecraft.

**Baseline B1r, tuned the same way:** GlobalSTD with the same rolling reference (mean and SD of the reference bin
means, own-alert bins left out), alert when a bin's min or max leaves mean +/- k SD on any channel. k is tuned on the
same development data, by the same objective and the same 2-a-month cap. Also reported, no effect on the verdict:
EXP-015's frozen detector with its fixed development reference (B1t at 25 SD, and the method), and the new detector
without the shape score (to show what the shape score adds).

**Development (tuning) data, already used before:** ESA-Mission1 before 2007-01-01 and ESA-Mission2 before
2001-10-01 (their development halves), each run online from its first day. Objective: largest sum, over both missions,
of recall on anomalies plus recall on rare events, with at most 2 false alerts a month on each. Settings tried: S in
{12, 24, 72} bins, R in {6, 12} months, thresholds on a grid; every setting tried is counted in the freeze record.
Test halves of Missions 1 and 2 are not touched (DEC-020).

**Test data, fresh for detection:** ESA-Mission3, whole mission after the 6-month warm-up, run once. It has never been
used for detection. Its 24 target channels hold status words, so each state becomes a 0/1 series as in EXP-016, and a
channel's rarity is the largest over its states. Communication gaps and invalid segments count as labelled, non-event
time (an alert there is neither found nor false), as in EXP-015's scoring.

**Pass rule (all three on Mission3):**
1. Finds more events (anomalies plus rare events) than B1r: the 95% CI of the difference in events found, resampling
   calendar months 10,000 times (seed 24), lies above 0.
2. At most 4.35 false alerts a month (one a week).
3. Finds at least half of the anomalies that start after the warm-up.

**Always reported:** anomalies and rare events found by each; events found by the method and not by B1r, and the
reverse; false alerts per month; lead time (first alert minus labelled start) for found events; how often the
channel with the highest rarity at the first alert is one of the event's labelled channels; EXP-015's F0.5 with its CI.

**Said in advance:**
- Mission3 is a weak test. It has 8 anomalies and 25 rare events; ESA left it out of its benchmark for its gaps,
  corrupted data, long constant signals and few, simple anomalies. On 0/1 data, jump, envelope and shape all mostly mean
  "it flipped, and it rarely flips", which a threshold also sees (EXP-016: 33 of 33 events for both in ranking). **A
  tie is the most likely result**, and a FAIL with a tie will be reported as "could not separate them".
- Mission3's events were seen in EXP-014/016 (ranking, with event times given). Their times were not used to design this.
- The decisive test is a team's own labelled archive, the first one a pilot provides. A PASS here would not show
  that ChronoScope detects better than a tuned threshold in general.
- Development results are tuned on, so optimistic, and will be labelled as such.

**Procedure:** push this plan; build and tune on the development halves; push the freeze record; then copy Mission3 to
the work machine and run once.

**FREEZE RECORD, 2026-12-12 (Mission3 not copied or read for this experiment yet):**
`src/chronoscope/spacecraft/headsup.py`. Frozen settings: rolling reference **R = 12 months**, shape window
**S = 12 bins (1 h)**, agreement rule **3 channels at rarity 6 or more** (the 1- and 2-channel rules came out
switched off), merged when up to 1 h apart, **together with B1r at 80 SD on an all-past reference**. B1r alone uses
the same 80 SD.

**Changes made during development, before anything on Mission3 was scored (each is a change to the plan above):**
1. **The heads-up feed is the tuned limit alarm plus ChronoScope's alerts**, not ChronoScope alone. On Mission2's
   development half, B1r alone found 141 of 150 rare events (large excursions) and the rarity rule could not reach
   them within budget. So pass rule 1 now reads: the feed (B1r + ChronoScope) finds more events than B1r alone, at the
   same B1r level. That is the same question as "do ChronoScope's extra alerts catch events the limit alarm misses?"
2. **Budget loophole closed.** The first search picked settings that kept one alert open for most of the mission:
   zero "false alerts", every event "found". The budget now also requires alerts to cover at most 0.1% of unlabelled
   time (TNR at least 0.999, about 45 minutes a month), on development and test.
3. **B1r may use an all-past reference** (ESA's GlobalSTD learns from all past data). With a 6- or 12-month rolling
   reference it raised 170+ false alerts a month on Mission1 at any level. The all-past reference was chosen; it is
   the stronger opponent.
4. **References are cleaned per score, not by the final alerts:** a bin with rarity 4 or more (B1r: 5 SD or more)
   is kept out of later references, +/- 2 h. This makes the cleaning independent of the thresholds being tuned.
5. **Shape rarity has a fitted tail:** with 10,000 reference windows the empirical rarity stops near 4; above the 99th
   percentile an exponential tail is fitted.
6. **The threshold grid was widened** when the first best setting sat at its edge (rarity 6). It stayed at 6.

**Settings evaluated:** 9,223 in the final search (2 rolling lengths x 4 shape options x 288 rule combinations x the
B1r levels within budget, plus 39 B1r settings), about 5,200 in earlier searches. Within the budget on both missions
only 20 settings with the shape score qualified, so the choice is narrow.

**Development results (tuned on these, so optimistic; online from each mission's first day, 6-month warm-up):**

| Development half | Anomalies | Rare events | False alerts/month | TNR | EXP-015 F0.5 |
|---|---|---|---|---|---|
| Mission1 2000-06: **feed (B1r + ChronoScope)** | **35/53** | **26/37** | 1.27 | 0.9993 | 0.418 |
| Mission1: feed without the shape score | 28/53 | 21/37 | 0.00 | 1.0000 | 0.857 |
| Mission1: B1r alone (80 SD) | 17/53 | 13/37 | 0.00 | 1.0000 | 0.714 |
| Mission2 2000-01 to 2001-09: **feed** | **2/11** | **136/150** | 0.00 | 1.0000 | 0.968 |
| Mission2: feed without the shape score | 1/11 | 133/150 | 0.00 | 1.0000 | 0.961 |
| Mission2: B1r alone | 1/11 | 133/150 | 0.00 | 1.0000 | 0.961 |

Reading it before the test: on development data the feed found twice the anomalies of the limit alarm on Mission1, at
about one extra false alert every three weeks. The shape score added 7 anomalies and 5 rare events and all of the
false alerts. The 1- to 3-channel weak spot is not addressed: the chosen rule needs 3 channels. EXP-015's F0.5 falls
for the feed (0.418 vs 0.714), because that score punishes the false alerts the budget allows.

**Test command (run once):**
`python -m src.chronoscope.spacecraft.headsup cache --root <ESA-Mission3> --status --out <cache>` then
`python -m src.chronoscope.spacecraft.headsup evaluate --mission <cache> --ref 12 --shape 12 --t 99 99 6 --zref all --k 80 --once --json exp024_test.json`

**Results (Mission3, run once, 2026-12-12): FAIL, reported as "could not separate them".** 91 months after the warm-up
(2000-07 to 2008-11), 8 anomalies and 24 rare events.

| Mission3 | Anomalies | Rare events | False alerts (per month) | TNR | EXP-015 F0.5 |
|---|---|---|---|---|---|
| **Feed (B1r + ChronoScope)** | **8/8** | **24/24** | 8 (0.09) | 0.9992 | 0.833 |
| Feed without the shape score | 8/8 | 24/24 | 4 (0.04) | 0.9997 | 0.909 |
| B1r alone (80 SD, all-past reference) | 8/8 | 24/24 | 6 (0.07) | 1.0000 | 0.870 |

1. Finds more events than B1r: **no.** Both found all 32; difference 0 (95% CI 0 to 0).
2. Within budget: yes, 0.09 false alerts a month (budget 4.35) and TNR 0.9992 (at least 0.999).
3. Half of the anomalies: yes, 8 of 8.

**Also reported:** EXP-015's F0.5, feed minus B1r: -0.037 (95% CI -0.173 to +0.087). The alerts start at the labelled
start for most events (median lead 0 minutes; 10 of 32 alerts touch the event before its labelled start, which on
5-minute bins mostly means the same bin or a long alert already open). The channel with the highest rarity at the
first alert was one of the event's labelled channels for 20 of 32 events and 7 of 8 anomalies.

**Reading it:** the result predicted in advance. Mission3's events are status-word flips that a threshold also sees,
so a limit alarm tuned on other missions already found everything, and there was nothing left for ChronoScope to
add. The test could not have shown a gain. What it does show: settings frozen on two other spacecraft moved to a
third with very few false alerts (well inside the budget), and the pointer to an affected channel came for free with
the alert. The development gain (35 vs 17 anomalies on Mission1) is tuned and is NOT confirmed.

**Not claimed:** that the heads-up feed finds more than a tuned threshold. The decisive test is still a team's own
labelled archive with numeric channels. Files: `chronoscope/exp025/` in the project files (development search and test result),
not in git.

---

## EXP-024: The operator pipeline on real ESA spacecraft telemetry

**Date:** 2026-12-12
**Status:** COMPLETE (2026-12-12). Plan written and pushed before the run (commit 1e806de); results below it.

**Question:** Does the pilot kit an operator would use (files -> `pilot ingest` -> `pilot rank`, and
`pilot mark` -> `pilot watch` -> signed webhook answer) work on real spacecraft telemetry, and does it still
point at the affected channels when it is given only **60 days** of history, as a new team might have?
EXP-012/013 called the research code directly with all earlier history.

**Data:** ESA Anomalies Dataset (Zenodo 12528696, md5-checked), Missions 1 and 2, target channels only. Events:
every "Anomaly" in ESA-ADB's test half with a labelled target channel (Mission 1: 55 expected; Mission 2: 6),
the same events as EXP-012/013. Rare nominal events are left out.

**Method:** unchanged (DEC-021 pilot ranking, flag 3.29). Per event: the target channels from 60 days before
the start to 1 day after the end, written as long-layout Parquet files, ingested into a fresh store, ranked
with `baseline_days=60` over [start, min(end, start + 24 h)]. The first 3 events per mission also run the
full mark -> watch -> webhook loop. Script: `scripts/real_esa_pilot.py`; run by `.github/workflows/real-data.yml`.

**Reported:** top-3 hits (a labelled channel among the first three), chance expectation, events that could not
be ranked and why, minutes, and whether each loop answer arrived signed with the same top 3. No new pass bar:
it is a software check on real data plus a reading of how much 60 days of history costs against EXP-012.

**Results** (GitHub Actions run 48922490738, commit 531ecdd; md5 of both zips matched ESA's):

| | Anomalies | Ranked | Top-3 hits | By chance | EXP-012/013 (all history) | Time |
|---|---|---|---|---|---|---|
| Mission 1 (58 target channels) | 55 | 55 | **52** | 18.9 | 51 | 10.6 min, about 3 s per event |
| Mission 2 (47 target channels) | 6 | 6 | **4** | 1.4 | 5 | 3.2 min, about 11 s per event |

- Every event went through `pilot ingest` from Parquet files without an error.
- Misses: Mission 1 id_179, id_156, id_43 (best labelled channel ranked 13, 16 and 49 of 58). Mission 2 id_615
  (5th) and id_635 (28th of 47; 16 labelled channels, none in the top 3).
- Alarm-to-answer loop on 6 real events (3 per mission): every webhook answer arrived signed, with exactly the
  same top 3 as `pilot rank`, 1.9 to 7.2 s after the round started.
- Real CCSDS packets (NASA CTIM, the file shipped with space_packet_parser 6.2.0): ingest worked, but the file
  holds **4 minutes** of data, far too little to rank (the method needs days). It also showed that 1,231,911
  of 1,282,502 decoded values shared a 1-second timestamp with another value of the same channel, and only the
  last was kept, without a word. `pilot ingest` now prints a warning when that happens.

**What it means:** on real ESA telemetry the operator pipeline works end to end, and 60 days of history gave
about the same top-3 rate as all history (52 vs 51 of 55; 4 vs 5 of 6). This is **not** a new or better
accuracy result: these test events were already used once in EXP-012/013 (the method was not tuned on them),
and Mission 1's events repeat: 21 of the 55 label the same three channels and 15 more a block of channels
41 to 52.

**What it does not show:** a team's own satellite; SatNOGS or NOAA data (blocked from the build machine; SatNOGS
telemetry also needs an account token); a fleet with a shared real event (no public data found); ESA's
timelines are anonymised, so nothing can be joined with real space weather.

---

## EXP-023: Grafana dashboard and Open MCT plugin against real Grafana and Open MCT

**Date:** 2026-12-11
**Status:** COMPLETE: PASS. A software check with invented telemetry, not an accuracy test and not a team's own
Grafana or Open MCT. Run locally, then by CI on every push (`tests/live/check_servers.py dashboard|openmct`).

**Setup:** three invented satellites (20 days, 5 channels; c2 and mode changed on two of them), two answers
and a fleet view written by ChronoScope; `pilot listen --fleet` with a write token and a read-only token.
- Grafana 12.3.0 in Docker with Infinity 4.1.9 (zip pinned by SHA-256) and the shipped provisioning files,
  given only the read-only token.
- Open MCT 4.3.1 from npm, `integrations/openmct/example.html` served locally, opened in Chromium by
  Playwright 1.63.0.

**Results:**
- Grafana: the provisioned dashboard's own queries, run through `/api/ds/query`, returned both answers with
  "Look first at" = mode, c2, and the fleet table with exactly the two changed satellites marked as standing
  out. A data source with a wrong token got an error (HTTP 401 from ChronoScope), not an empty table.
- Open MCT: both views showed the same rows (2 answers; fleet with 2 highlighted rows), no page errors.
  Without `--allow-origin` the browser refused the reply ("Failed to fetch"); with a wrong token the view said
  "ChronoScope answered 401 (check the token)".
- The read-only token read both endpoints and was refused by `POST /alarm` and `POST /grafana` (unit tests).

**What it does not show:** a team's own Grafana or Open MCT setup, HTTPS through a reverse proxy, many
thousands of answers, or whether operators find the tables useful.

---

## EXP-022: Fleet view on ten invented satellites, and how often chance flags a satellite

**Date:** 2026-12-11
**Status:** COMPLETE. A software check and a chance-rate measurement on invented data; not an accuracy test,
not a real fleet. The levels it led to (DEC-030) were set on these same windows.

**Setup:** 10 invented satellites, 90 days of 5-minute telemetry each, 30 Gaussian-noise channels plus a
`mode` status channel (803,520 samples per satellite). On SAT-00, SAT-03 and SAT-07 only, at 2026-03-20 12:00
for 20 minutes, ch05 shifts by 8 standard deviations and mode turns SAFE. Script: `scripts/fleet_check.py` (not in CI;
the unit tests in `tests/unit/test_pilot_fleet.py` cover the same logic on smaller stores).

**Chance rate:** 105 one-hour rankings at random times on the 7 satellites without an event:
- 61 of 3,255 channel checks (1.9%) were "unusual" (score at or above 3.29).
- 48 of 105 (46%) satellite-hours had at least one unusual channel; 12 had two or more; 1 had three.
- Highest top score: 6.84 (99th percentile 6.58).
- With the DEC-030 rule (more unusual channels than a 2% rate explains at P < 0.01, or a score of 10 or more):
  **0 of 105** stood out. In-sample: the rule was chosen after seeing these numbers.

**Fleet view:**
- `--time 2026-03-20T12:00Z`: before the rule, 5 of 10 satellites "had unusual channels" (2 by chance). With
  it, **3 of 10 stood out: exactly SAT-00, SAT-03, SAT-07**, with mode and ch05 as their top 2, the
  shared-factor hint, and "ch05 (3 satellites), mode (3 satellites)". 7.9 s for all 10.
- Snapshot (no `--time`, each latest hour, no event there): **0 of 10** stood out. 9.0 s.

**What it does not show:** anything about real fleets (real channels are correlated and less Gaussian, so
the 2% rate may be wrong for them); whether the shared-factor hint helps an operator. The three satellites
stood out because of the mode change (score 30.35); the 8-sigma ch05 shift alone scored about 7.1, which would
not have made a 31-channel satellite stand out.

---

## EXP-021: Alarm to answer, end to end, on real Grafana and Yamcs

**Date:** 2026-12-11
**Status:** COMPLETE: PASS. A software check with invented telemetry, not an accuracy test and not a team's own
systems. Run locally, then by CI on every push (`tests/live/check_servers.py grafana|yamcs`).

**Setup:** Grafana 11.2.0 and Yamcs 5.14 (example simulation) in Docker. ChronoScope: `pilot ingest` of 20
days of invented 5-minute telemetry (5 channels) in which c2 jumps by 30 and mode turns SAFE around "now";
then `pilot listen` and `pilot watch --interval 10`, with notify targets: a signed webhook to a local receiver
and a Grafana annotation (service-account token).

**Steps and results:**
- Grafana's contact-point test fired an alert into `pilot listen`. **8.5 s** later the webhook receiver had the
  answer, top 2 = mode, c2 (the two changed channels), with a valid `X-ChronoScope-Signature` header; the
  Grafana annotation with the same text was readable through Grafana's API; `GET /answers` returned it.
- Yamcs: an answer sent with the yamcs target appeared in Yamcs's event archive with source ChronoScope.

**What it does not show:** Slack and SMTP against real services (stand-ins only); timing under a team's
data volumes or with `--interval 60`; anything about ranking accuracy beyond an obvious invented change.

---

## EXP-020: PostgreSQL/TimescaleDB, Kafka and MQTT readers against real servers

**Date:** 2026-12-11
**Status:** COMPLETE: PASS. A software check on real server software with invented data, not a test of
ranking accuracy and not a team's own server. Run during development, then on every push in CI.

**Setup:** `tests/live/check_servers.py timescale|kafka|mqtt` against TimescaleDB 2.17.2 (PostgreSQL 16.6),
Apache Kafka 3.9.0 (single node, KRaft) and Mosquitto 2.0.20, in Docker. Data: 20 days every 5 minutes (5,761
times), battery voltage drops by 3 V and the mode turns SAFE for the last 5 hours.

**Checks and results (all passed locally on 2026-12-11; CI runs the same checks on every push):**
- TimescaleDB hypertable, wide: all 5,761 samples of each channel stored; ranking at the anomaly put volt and
  mode in the top 2. Long table with two name columns and a filter: only SAT2's 500 rows read. An INSERT on
  ChronoScope's own session was refused (read-only transaction).
- Kafka, JSON with a nested object: 5,761 messages, all samples; top 2 = mode, volt. A second round read only the
  1 new message (offset committed). 20 raw CCSDS packets as messages decoded with the test XTCE file.
- Mosquitto: 11,522 messages on two topics while ChronoScope listened; all stored; top 2 = volt, mode. 100
  messages published while ChronoScope was not connected were waiting at the broker and stored next round.

**Seen on the way:** in a first MQTT attempt ChronoScope stopped listening before the publisher had finished,
and about 1,100 of 5,761 times were lost: the broker kept only what fit its queue for an absent client. This is
the documented MQTT limit (DEC-027), and why `pilot watch` stays connected.

**What it does not show:** speed at operator data rates; TLS or SASL logins (only tested with made-up
settings); anything on a team's own server or data.

---

## EXP-019: Does the CCSDS/XTCE reader decode real packets exactly as an independent decoder does?

**Date:** 2026-12-11
**Status:** COMPLETE: PASS (0 differences). A software correctness check, not an accuracy test of the ranking.
The pass rule (every field equal) was set when the check was written, but the check was run during development,
so it is **not** a frozen, run-once test like EXP-012.

**Question:** does `pilot/ccsds.py` turn real CCSDS packets into the same numbers as a decoder written by
someone else?

**Data:** the public test files shipped with LASP's space_packet_parser, tag 6.2.0 (BSD-3): NASA/LASP CTIM, a
6U CubeSat (`ccsds_2021_155_14_39_51`, 1,499 packets, XTCE with 9,493 parameters and 39 containers), and
JPSS-1 attitude/ephemeris packets (7,200 packets, CDS time, IEEE floats, ContainerRefEntry).

**Method:** `scripts/validate_ccsds.py`: decode every packet with both, compare every field's raw and engineering
value exactly. A check of the check: flipping the lowest bit of every 16-bit integer made it report 50,400
differences and fail.

**Result:** CTIM 1,295,993 field values, JPSS-1 194,400 field values: **0 differences**. Through
`pilot ingest`, the CTIM file became 1.28 million samples in 3,182 channels in 15 seconds (most of it writing the
store; decoding took about 1 second).

**Also checked, with invented packets (tests/unit/test_pilot_ccsds.py):** polynomial and spline calibrators,
enumerations, booleans and signed integers agree with space_packet_parser; sign-magnitude, little-endian fields,
fixed strings, LocationInContainerInBits, skipped and cut-short packets, entity expansion refused.

**Differences found between the two decoders (by design):** space_packet_parser assumes spline order 0 when
the attribute is missing, the XTCE schema says 1 (we follow the schema); it returns booleans as True/False, we
keep the XTCE's own words (e.g. ON/OFF); it does not read sign-magnitude integers or LocationInContainerInBits.

**What it does not show:** that ChronoScope reads *your* XTCE file (each team uses a different subset of XTCE);
the CTIM epoch is not published, so its times are off by a constant; anything about ranking accuracy.

---

## EXP-018: One-channel anomaly detection, tested on OPS-SAT

**Date:** 2026-12-07
**Status:** COMPLETE: PASS on its planned bar, but ours was given normal-only training data and the bar's method was
not (see "The catch" and the 2026-12-14 clarification). Plan written before any
EXP-018 code, when the test data were not on this PC.

**Question:** can a method that learns each channel's normal *shapes* tell abnormal stretches of a single
channel from normal ones? EXP-015's weak spot was anomalies touching 1 to 3 channels (5 of 23 found).

**Test data:** OPS-SAT-AD v1 (Zenodo 12588359, `segments.csv`, 17,970,946 bytes, md5
1f4b6ffd0359efac96a6698ff557e0f9), real telemetry of ESA's OPS-SAT CubeSat: 9 channels cut into about 2,100
segments, each labelled normal or anomalous, with a fixed train/test split (test: 529 segments, 113 anomalous).
v1 because the published scores were computed on it. A new spacecraft, never seen by us.
ESA-Mission3 was considered and dropped: it has status words and 8 anomalies.

**Idea:** summarise a segment by shape features (level, spread, extremes, jumps, roughness, skew, tails,
trend), convert each to its rank among **normal training segments of the same channel**, and score how far
the whole set lies from them. Segment length and duration are not used: they may reflect how people cut
the data.

**Developed on Mission1 before 2007 only:** labelled stretches of target channels against random unlabelled
stretches of the same channel and length. Chosen there by average precision (AUC-PR): the feature list and the
way features are combined (largest rarity, sum of rarities, Mahalanobis distance, distance to nearest
neighbours). Mission1 from 2007, Mission2 and OPS-SAT are not used.

**Test:** reference = OPS-SAT's normal training segments. Anomalous training segments are not used at all.
Every test segment gets one score. Run once.

**Pass rule:** test AUC-PR, with its bootstrap 95% CI (10,000, seed 18, resampling segments), must lie **above
0.779**, the best of the 23 unsupervised methods in the OPS-SAT-AD paper (arXiv 2407.04730, MO-GAAL). And it must
beat GlobalSTD's idea on the same segments (largest distance from the channel's normal training mean, in
SDs): paired bootstrap CI of the difference above 0.

**Also reported, no effect on the verdict:** AUC-ROC; precision, recall and F1 with an alarm level that 5% of normal
training segments exceed (scored leaving each one out); results per channel; the paper's supervised methods (best AUC-PR 0.979).

**Said in advance:**
- We learn from segments known to be normal. If the paper's unsupervised methods were given the mixed training set,
  ours has an advantage; we have not confirmed which they used.
- The segments are already cut out. Passing would NOT mean ChronoScope can watch a live stream with few
  false alarms: that was EXP-015's question, and it stays failed.
- Mission1's channels are sampled differently from OPS-SAT's, so tuning may transfer badly.

**Procedure:** push this plan; develop; push the freeze record; after approval, download, check the md5, run once.

**FREEZE RECORD, 2026-12-07 (OPS-SAT not downloaded yet):** `src/chronoscope/spacecraft/segment_shape.py`. Eleven
features (mean, SD, minimum, maximum, range, largest and mean step, SD of the second difference, skew,
kurtosis, trend), combined by the mean distance to the 5 nearest normal segments, divided by the channel's own
typical distance. On Mission1 before 2007 (tuned on it, not evidence; 598 abnormal and 2,392 normal
stretches): AUC-PR 0.863, and 0.871 on anomalies of 3 channels or fewer; the GlobalSTD idea 0.527 and 0.245.
20 settings were tried (0.72 to 0.863). Nearest-neighbour distance is a standard technique; the paper's own KNN got
0.658 on OPS-SAT with other features, so a pass is far from certain.

**Addendum, 2026-12-07 (before anything was scored):** Approved, and the file's md5 matches. The first start stopped while
reading the file: the 0/1 answer is in the `anomaly` column, while `label` holds other tags (a2, a3, a4). The reader now
uses `anomaly`; the method is unchanged. Segment counts match the paper (test 416 normal and 113 anomalous).
Two channels have almost no normal training segments (CADC0886 5, CADC0890 3; 6 test segments in all): kept as they are.

**Results (run once, 2026-12-07): PASS.** 529 test segments, 113 anomalous.

| Method | AUC-PR | AUC-ROC | Learned from |
|---|---|---|---|
| **ChronoScope** | **0.890** (95% CI 0.843 to 0.931) | 0.959 | segments known to be normal |
| GlobalSTD idea | 0.246 (guessing: 0.214) | - | segments known to be normal |
| Paper: MO-GAAL, its best unsupervised (our bar) | 0.779 | 0.865 | all training segments, unsorted (confirmed 2026-12-14) |
| Paper: OCSVM / the same, normal segments only | 0.659 / 0.762 | 0.787 / 0.815 | all, unsorted / normal only |
| Paper: FCNN, its best supervised | 0.979 | 0.989 | normal and anomalous examples |

1. Above 0.779: yes, the whole CI is. 2. Beats the GlobalSTD idea: yes, by 0.644 (CI 0.569 to 0.701). That is a weak
opponent here: it is barely better than guessing.

At the planned alarm level: 91 of 113 anomalies found, 20 false alarms in 416 normal segments (precision 0.82,
recall 0.81, F1 0.81). Per channel 0.67 to 1.00, weakest on CADC0894 and CADC0892 (5 and 7 anomalies).

**The catch (extra checks after the run; verdict unchanged).** Ours was told which training segments are normal. The
paper's unsupervised methods apparently were not, and it reports that one of them (OCSVM) does better when told.
**Given the unsorted training set, ours drops to 0.541 (CI 0.451 to 0.630), below the paper's KNN at 0.658.** So
this does not show that ours is the better algorithm; it shows that it works well with clean normal data, which an
operator can supply. The closest like-for-like number in the paper is OCSVM on normal segments, 0.762.

**Other limits:** supervised methods do better; the segments are cut out in advance and split at random, so similar
moments may be in training and test; nothing here measures false alarms on a live stream (EXP-015 still stands).

**Clarification, 2026-12-14 (after the results; verdict unchanged).** The published paper settles what "Said in
advance" left open (Ruszczak et al., *Scientific Data* 12, 710, 2025, doi:10.1038/s41597-025-05035-3; it names the
dataset OPSSAT-AD, written OPS-SAT-AD above). All its baselines were trained on the whole training split, anomalous
segments included. The benchmark's public code (github.com/kplabs-pl/OPS-SAT-AD, `modeling_examples.ipynb`) fits
the feature scaler on the normal training segments only and then applies it to every segment. So:
- The PASS is against a bar set by a method trained on unsorted segments (only its scaler used the labels), while
  ours learned from normal segments only. It does not show that ours is the better algorithm.
- The closest like-for-like number stays the paper's OCSVM trained on normal segments only, 0.762. Ours, 0.890 (CI
  0.843 to 0.931), is above it: one method, one dataset.
- Our unsorted run (0.541) learned from all training segments without their labels, while the paper's unsorted
  runs still used the labels to fit the scaler. That comparison leans slightly towards the paper's methods, and
  ours stays below them. We have not measured how much the normal-only scaler helps each method.

Files: `E:/ESA-AD/exp018/` (not in git).

---

## EXP-017: Was it triggered by a command? (first "cause hint")

**Date:** 2026-12-07
**Status:** COMPLETE: PASS by the plan's rule, but the Mission2 part is weaker than its headline number (see "The
catch"). Plan written before any EXP-017 code, before Mission2's telecommands were looked at.

**Question:** does "an unusual telecommand was sent just before" separate ESA's Rare Events (unusual
but expected) from Anomalies? If so, it is a useful first hint about what kind of event it is.

**What this cannot show:** the true cause. ESA publishes no causes in words (its Class names are
anonymised; EXP-036 uses them), and a command just before an event need not have caused it. Only operators'
cause labels, so a pilot, can validate that.

**Not pristine:** EXP-008 already looked at all Mission1 events (a command in the 30 min before:
54 of 74 Rare Events, 19 of 106 Anomalies), so Mission1 is expected to work. **Mission2 is the
real test.** Mission3 has no telecommands.

**Rule:** in the window from W before the event's labelled start to 5 min after, take the
telecommands sent. Each has a base rate: the share of random reference windows of that length
containing it. The window's surprise is the share of those windows whose rarest command is at
least as rare as this window's (no command: 1; a command never seen in them counts as rarest).
**Command-linked** if surprise <= alpha. The reference is 5,000 random windows (seed 17) in the
mission's own first half, at least 2 h from any label; event categories are not used in it.

**Tuned on Mission1 before 2007 only:** W in {5, 15, 30, 60, 120} min, alpha in {0.01, 0.02, 0.05, 0.1,
0.2, 0.5}; best balanced accuracy, ties to the smaller alpha, then the smaller W.

**Test sets, each run once:** (1) Mission1 from 2007 (55 anomalies, 36 rare); (2) Mission2, all events
(31 anomalies, 613 rare), since nothing is tuned there; its reference is its part before
2001-10-01, so for its earlier events the base rates come partly from later data.

**Score:** balanced accuracy of "command-linked means Rare Event, otherwise Anomaly". The base-rate
baseline (always the same answer) scores 0.5 exactly. Plain accuracy is not used: on Mission2 always
saying "Rare Event" is 95% right.

**Pass rule:** on BOTH sets, the 95% CI of balanced accuracy lies above 0.5. The bootstrap (10,000,
seed 17) resamples event Classes within each category, because events of one Class repeat
("unknown" classes count as one Class per event).

**Also reported, no effect on the verdict:** both rates; Fisher's exact test; EXP-008's plain rule (any
command in 30 min); Mission2 by half; plain accuracy next to the majority answer.

**Other hints, outputs only, not validated here:** which affected channels moved first, with an
uncertainty range (EXP-008 and EXP-010 found order no guide to the labelled channel), and grouping by
subsystem. They will be marked unvalidated wherever shown.

**Status channels (checked today, no test):** Mission1 and Mission2 have few-valued or word channels that
earlier tests did not use, but none is a target and none has a single label, so there is no answer
key. A better status-data test needs a pilot's data.

**Procedure:** push this plan; tune; push the freeze record; run each set once; report everything.

**FREEZE RECORD, 2026-12-07 (before either test set was run):** `src/chronoscope/spacecraft/command_hint.py`,
**W = 15 min, alpha = 0.01**. On the tuning data (not evidence): 35 of 42 Rare Events and 1 of 63 Anomalies
command-linked, balanced accuracy 0.909. All 30 settings scored 0.80 to 0.91, so the choice matters little.

**Results (each set run once, 2026-12-07): PASS on both sets.**

| Test set | Rare Events linked | Anomalies linked | **Balanced accuracy** | 95% CI | Any command in 30 min |
|---|---|---|---|---|---|
| Mission1 from 2007 | 31 of 36 | 2 of 55 | **0.912** | 0.762 to 0.969 | 0.844 |
| Mission2, all | 567 of 613 | 3 of 31 | **0.914** | 0.822 to 0.959 | 0.499 |
| -- Mission2 from 2001-10 only | 328 of 356 | 2 of 6 | 0.794 | 0.577 to 0.963 | - |
| -- Mission2 before 2001-10 only | 239 of 257 | 1 of 25 | 0.945 | 0.877 to 0.979 | - |

Always the same answer scores 0.5. Fisher's p < 1e-15 on both sets. Plain accuracy: Mission1 92.3% (always
"Anomaly": 60.4%); Mission2 92.4% (always "Rare Event": 95.2%, so there the hint loses on plain accuracy).

**The catch (found after the run, by an extra check; verdict unchanged).** The reference leaves out labelled
times, as planned. For Mission2's earlier events that means their own times were removed from
"normal", so the commands that go with them look rarer than they are: the 0.945, and so the 0.914, are
too favourable. With nothing left out, Mission1 keeps 0.903 but **Mission2 falls to 0.567 (CI 0.499 to
0.623)**. So:
- the fair Mission2 number is the later half, 0.794, with only 6 anomalies;
- on Mission2 the hint needs the operator's list of past events. On Mission1 it does not.

**Other limits:** engineers may have called an event "rare" partly because they knew a command was sent;
then the hint repeats their reasoning rather than adding to it. A few commands repeat (one is behind 388
Mission2 events). And it is co-occurrence: **not evidence of the cause.**

**Reading it:** when no unusual command came before, an event is more likely a true anomaly: a useful hint, not a
diagnosis. Files: `E:/ESA-AD/exp017/` (not in git).

---

## EXP-016: ESA-Mission3 with its status words turned into 0/1

**Date:** 2026-12-07
**Status:** COMPLETE: FAIL, "could not separate them". Plan pushed before any event was scored. Requested after EXP-014 got no
verdict. A new experiment, not a rerun of EXP-014.

**Question:** on status channels turned into 0/1, does the frozen EXP-012 method still put an
affected channel in its top 3?

**Data:** ESA-Mission3, split 2004-01-01 (EXP-014's rule). Counted beforehand, from labels and
the reference half only: 24 target channels, of which 5 have one state, 15 have two and 4
have six or seven. Test half: **4 anomalies** and 15 rare events; reference half 4 and 10.

**Encoding (one rule for every channel):** each state becomes a series that is 1 while the
channel is in that state and 0 otherwise. The channel's score is the largest over its states.
For a two-state channel both series score the same, so which word is "1" does not matter.

**Method:** EXP-012's, unchanged, on those series (`spacecraft/status_channels.py`).

**Baselines, on the same series:** random (exact chance); usual suspects; GlobalSTD with ESA's
unlabelled-only mean and SD. A state that never changed in the reference half has SD 0.
EXP-012's code would score it 0, which would hand us a win, so its SD is floored: any change
there ranks at the top. That version decides; the unfloored one is reported only.

**Pass rule (EXP-012's, test-half anomalies):** top-3 hits beat chance with one-sided exact
p < 0.01, AND beat GlobalSTD with the paired bootstrap 95% CI (seed 12) above 0. If it beats
chance but not GlobalSTD, the FAIL is reported as "could not separate them".

**Said in advance:**
- With 4 anomalies, beating GlobalSTD needs at least 3 net wins out of 4. A PASS is very
  unlikely however good the method is, and any result is weak evidence.
- On 0/1 data a jump's size means nothing; what is left is "did it flip, and how rarely does
  it normally flip". GlobalSTD sees nearly the same thing, so a tie is the likely outcome.
- A channel that never varied in the reference half cannot be scaled: any flip gets an
  arbitrary, huge score from both. Ties are broken at random (seed 12).

**Secondary, no effect on the verdict:** rare events; reference-half events (their reference
includes later data); channel flags at 3.29; 60 quiet test windows.

**Procedure:** run once, report every number.

**Results (run once, 2026-12-07): FAIL, reported as "could not separate them".** The method found
an affected channel in all 4 test anomalies, and so did GlobalSTD.

| Top-3 hits | Events | Chance | **Method** | GlobalSTD | GlobalSTD, no floor | Usual suspects |
|---|---|---|---|---|---|---|
| **Test anomalies (verdict)** | 4 | 1.3 | **4** | 4 | 4 | 1 |
| Test rare events | 15 | 2.3 | 15 | 13 | 11 | 1 |
| Reference anomalies | 4 | 1.2 | 4 | 4 | 4 | 4 |
| Reference rare events | 10 | 1.6 | 10 | 10 | 8 | 1 |

1. Beats chance: yes, p = 0.0096, just under 0.01 (4 of 4 is the most possible).
2. Beats GlobalSTD: **no**, identical (difference 0). Test rare events: 15 vs 13, 95% CI of the
   difference 0 to +33 points, not conclusive.

**Flags at 3.29:** test anomalies 10 right, 1 wrong, 1 missed; test rare events 15 right, 13
wrong, 0 missed; none in 60 quiet windows.

**Reading it:** 33 of 33 events, so turning states into 0/1 works, but Mission3's events are
easy: a channel that rarely flips, flips. The simple method does that nearly as well.
Not evidence that ChronoScope is better; evidence that it can handle status channels.
File: `E:/ESA-AD/exp016/result.json` (not in git).

---

## EXP-015: Automatic anomaly detection on ESA-Mission1

**Date:** 2026-12-07
**Status:** COMPLETE: FAIL (2 of 3 conditions met). The plan was written before any EXP-015 code was written or run.

**Question:** without being told when anything happened, can ChronoScope raise alarms on
ESA-Mission1 with fewer false alarms than GlobalSTD at useful recall?

**Data and split:** as EXP-012: 58 target channels, development before 2007-01-01, test
2007-01-01 to the end of 2013 (84 months), used once. All tuning on development only.

**Task:** a set of alarm intervals for the mission (union over channels). Online: at time t
only data up to t may be used. Nominal references come from the development half, or
from earlier data without using test labels. Test labels are used for scoring only.

**Scoring (ESA-ADB's corrected event-wise F0.5):**
- An event (all fragments of one ID) is found if any alarm overlaps any of its labelled
  fragments. A false alarm is an alarm interval overlapping no labelled fragment.
- Precision = found / (found + false alarms) x TNR, where TNR is the share of unlabelled
  time with no alarm. Recall = found / events. F0.5 combines them.
- Main score: anomalies + rare events. Also anomalies alone: alarms on rare events are
  ignored. Communication gaps are ignored throughout.

**Baselines:**
- **B1 GlobalSTD**, ESA's version: mean and SD from development nominal data; 3 and 5 SD.
- **B1t tuned GlobalSTD:** the same, with its threshold and alarm merging tuned on the
  development half exactly as the method's are. This is the one that matters: ESA's
  fixed thresholds raise so many alarms that beating them proves little.
- Published ESA-ADB scores: context only (different code and resampling).
- Not run: Telemanom, which needs a deep-learning library this project does not use.

**Candidate method:** EXP-012's two per-channel errors (2 h jump, 3-day envelope), turned
into online alarms; threshold, merging, and any requirement for agreement between
channels are chosen on development data. The final choice goes into a freeze record.

**Pass bar (fixed now).** PASS only if all three hold on the test half:
1. Main F0.5 beats the best of B1 (3 SD), B1 (5 SD) and B1t, with the bootstrap 95% CI of
   the difference above 0 (resample the 84 calendar months, 10,000 times, seed 15;
   an event belongs to the month it starts in, a false alarm likewise).
2. At most 4 false alarms a month on average (about one a week).
3. At least half of the 55 anomalies found.

**Always reported:** recall by category, false alarms per month, TNR, anomalies-only F0.5.

**Procedure:** push this plan; develop; push the freeze record; run the test half once;
report PASS or FAIL. Then, as a secondary check with no effect on the verdict, run the
frozen method once on ESA-Mission2 (with its own development-half reference).

**Known limits:** the test half is not pristine. EXP-012 ran on it, so we know the two errors
rank channels well there and that 10 of 60 quiet windows had a flag. The test is
still fair on false alarms across 84 months, which nothing has measured yet.

**FREEZE RECORD, 2026-12-07 (before the test half was run):** `src/chronoscope/spacecraft/detect.py`.
- Each channel's jump and envelope errors per 5-minute bin become rarities (-log10 of the
  share of nominal development bins with an error as large, plus log10 of the excess
  beyond the largest); the channel's rarity is the larger one. Alarm when 3 channels reach
  4, 2 reach 5, or 1 reaches 7. Alarms up to 1 h apart are one. The reference is the
  development half, never updated.
- B1t: GlobalSTD at 25 SD, no merging. Its development optimum is a plateau (17.5 to 33
  SD); the middle is used so that it is not put at a disadvantage. Extra, not in the
  verdict: GlobalSTD with a 3-channel agreement rule at 3.5 SD.
- Baseline SDs are of 30 s samples; alarms and time are counted in 5-minute bins.

| Development half (tuned on it, so optimistic) | F0.5 | Anomalies | Rare | False alarms/month |
|---|---|---|---|---|
| Method | 0.916 | 49/63 | 34/42 | 0.05 |
| B1 3 SD / 5 SD | 0.005 / 0.007 | 58 / 56 | 39 / 37 | 272 / 190 |
| B1t | 0.836 | 32/63 | 21/42 | 0.00 |
| B1 + agreement (extra) | 0.656 | 20/63 | 9/42 | 0.00 |

Difference from B1t +0.080 (95% CI +0.028 to +0.162). The harder check, each year 2001-06 with
references from earlier years only: F0.5 0.88, 26 of 39 anomalies, 0.04 false alarms a
month (thresholds still tuned on it). The one-channel rule matters almost only in 2000,
when one channel spiked repeatedly. About 60 settings families were tried on development.

**Results (test half, run once, 2026-12-07): FAIL.**

| Test half, 84 months | F0.5 | F0.5, anomalies only | Anomalies | Rare | False alarms/month | TNR |
|---|---|---|---|---|---|---|
| **Method** | **0.707** | 0.646 | **34/55** | **19/36** | 0.21 | 0.9999 |
| B1 3 SD | 0.001 | 0.001 | 54/55 | 29/36 | 764 | 0.620 |
| B1 5 SD | 0.006 | 0.004 | 51/55 | 25/36 | 163 | 0.838 |
| B1t (25 SD) | 0.700 | **0.838** | 28/55 | 1/36 | **0.00** | 1.0000 |
| B1 + agreement (extra) | 0.670 | 0.697 | 34/55 | 10/36 | 0.06 | 0.826 |

1. Beats the best baseline: **NO.** +0.006 over B1t (95% CI -0.120 to +0.146).
2. At most 4 false alarms a month: yes, 0.21 (18 in 7 years).
3. At least half of the anomalies: yes, 34 of 55 (62%).

**Reading it:** a simple threshold, once tuned, is as good on this score, and better on
anomalies alone. The method found everything B1t found plus 24 more events (6 anomalies,
18 rare), at the price of 18 false alarms; F0.5 rewards precision, so they cancel. It is far
better than GlobalSTD at ESA's thresholds, but tuning the threshold explains that. Events
touching 3 channels or fewer remain the weak spot: 5 of 23 anomalies (B1t 1).

**Overfitting:** 0.916 on development, 0.707 on test; false alarms 0.05 to 0.21 a month.

**Secondary, ESA-Mission2 (frozen method, run once): worse than B1t.** F0.5 0.946 vs 0.990
(difference -0.044, 95% CI -0.062 to -0.027); anomalies 2 of 6 vs 1; rare events 356 of 356
vs 343; 1.14 false alarms a month vs 0.

**Not claimed:** that ChronoScope detects anomalies better than a tuned simple threshold.
Deep-learning detectors were not compared. Files: `E:/ESA-AD/exp015/` (not in git).

---

## EXP-014: ESA-Mission3 check of the frozen EXP-012 method

**Date:** 2026-12-07
**Status:** NO VERDICT: the test cannot be run as planned. When planned, everything known about Mission3 came
from the ESA-ADB paper (arXiv 2406.17826, supplement 2.1).

**Question:** does the frozen method also work on a third spacecraft?

**Expect little from it.** Mission3 has 24 target channels, 8 anonymised years and only
**8 anomalies** and 25 rare events, against 397 communication gaps and 156 invalid
segments. ESA left it out of its benchmark mainly for its gaps, corrupted data, long
constant signals and few, trivial anomalies. If the anomalies are trivial, GlobalSTD
may find them too, so the "beats B1" half of the pass rule may be out of reach however
good the method is.

**Data:** ESA-Mission3.zip, Zenodo 12528696 (3.73 GB), md5
34b8a8857e2242fb1f00b368b7421595, checked before any pickle is loaded.

**Split (no official one exists):** midpoint between the first and last sample of the
first target channel, rounded down to the first of the month. Reference = before;
test half = after.

**Method and baselines:** EXP-012's, unchanged: nothing tuned, seed 12, threshold 3.29, B0,
B1, B2 and B3. Communication gaps and invalid segments only count as non-nominal time.

**Pass rule (EXP-012's, test-half anomalies):** top-3 hits beat chance with one-sided exact
p < 0.01, AND beat B1 with the paired bootstrap 95% CI (seed 12) above 0. With fewer
than 3 test-half anomalies: no verdict. If the method ties B1 near the maximum, the
FAIL is reported as "could not separate them".

**Secondary, no effect on the verdict:** test-half rare events; first-half anomalies and
rare events (their reference includes later data).

**Procedure:** run once, report every number.

**Addendum, 2026-12-07 (zip checksum verified, nothing extracted or scored yet):** EXP-012's B1
took its mean and SD from all reference data; ESA's GlobalSTD uses unlabelled data only. To
PASS the method must now beat **both** versions, each with its bootstrap CI above 0. Both
are reported. This can only make the test harder.

**Results, 2026-12-07: NO VERDICT. Not a pass, not a fail; no event was scored.** Checksum
correct; split 2004-01-01 by the planned rule. All 24 target channels hold status words
(`value_0`, `value_1`, ...), not numbers. In the twelve channels looked at (reference half
only), the targets took between one and seven values and some never changed. The method
measures the size of numeric jumps and ranges, and GlobalSTD needs a mean and SD, so
neither applies. The single run stopped at the first channel, before any score.

**Why not number the words (value_k = k) and run anyway:** the order would be arbitrary, and
GlobalSTD would score zero on any channel that never changed in the reference half, so
"beating" it would be an artefact. Leaving Mission3's events unscored also keeps it
clean for a method designed for status channels, with its own plan.

**Limit this exposes:** ChronoScope's channel-finding works on numeric telemetry only. (Later the
same day: EXP-016 tries the words as 0/1.)

---

## Dataset review, 2026-12-07: what else can test "which channel is affected?"

A fair test needs (1) several channels recorded over the same time, (2) labels saying which
of them were affected, and (3) at least days of continuous normal history per channel.

| Dataset | Verdict | Why |
|---|---|---|
| NASA SMAP / MSL (Hundman 2018) | No | Time is anonymised and each channel is a separate file with its own length; nothing documents a shared timeline, so "which of these channels, at this moment?" cannot be asked (1). Its quality is also disputed: Wu & Keogh (arXiv 2009.13807) criticise the NASA data, and the OPS-SAT paper says not to benchmark on it |
| OPS-SAT-AD (Zenodo 15108715) | No | 2,123 short hand-picked fragments of one channel each (9 channels), each labelled on its own (2), with no documented continuous history (3). Timestamps exist, but a score would only say whether a fragment looks odd. May suit roadmap step 2 (detection) |
| ESA-Mission3 | Weak yes | Has the same structure as Missions 1 and 2, but 8 anomalies; see EXP-014 |

So no public dataset reviewed here can make step 1 much stronger than it is now. The best
source of new evidence is a pilot's labelled telemetry (roadmap step 3).

---

## EXP-013: ESA-Mission2 confirmation of the frozen EXP-012 method

**Date:** 2026-12-07
**Status:** COMPLETE -- PASS (small sample). Plan written before any Mission2 telemetry was scored; only label counts,
channel lists and time ranges had been read.

**Question:** does the method frozen in EXP-012 also work on a spacecraft it was never
developed on?

**Data:** ESA-Mission2 (Zenodo 12528696, checksum verified), 47 target channels. Split
(ESA-ADB's): first 21 months, 2000-01-01 to 2001-10-01, give the nominal reference;
the rest is the test half: **6 anomalies** and 356 rare events, by event start.

**Method:** EXP-012's, unchanged: same errors, windows, 1,500 nominal windows, seed 12 and
flag threshold 3.29. Nothing is tuned on Mission2. The code only gains options for the
split date and for skipping baseline B2 (memory, with 362 events). B0, B1 and B3 stay.

**Pass rule (EXP-012's, on the test-half anomalies):** top-3 hits beat chance with
one-sided exact p < 0.01, AND beat B1 with the paired bootstrap 95% CI (seed 12) above 0.

**Known in advance:** EXP-012's plan set no pass bar here because there are so few
anomalies. With 6, even a perfect score passes only if B1 gets at most 3. So a PASS
is meaningful, but a FAIL could be lack of data, and will be read that way if the
method's top-3 count is at least B1's.

**Secondary, better powered, no effect on the verdict:**
1. The same two tests on the 356 test-half rare events (labels cover many channels, so
   chance is already high; many similar events, so not independent).
2. The first 21 months' 25 anomalies and 257 rare events: also never used to develop the
   method, but their nominal reference includes later data. B3 is in-sample there.

**Procedure:** commit and push this plan, then run once. Report every number.

**Results (2026-12-07, run once): PASS, on only 6 anomalies.**

A labelled channel in the top 3:

| Events | N | ChronoScope | Chance | B1 GlobalSTD | B3 usual suspects |
|---|---|---|---|---|---|
| **Test-half anomalies (primary)** | 6 | **5** | 1.4 | 1 | 1 |
| Test-half rare events | 356 | 350 | 265.7 | 340 | 348 |
| First-21-month anomalies | 25 | 19 | 8.3 | 14 | 17 (in-sample) |
| First-21-month rare events | 257 | 252 | 186.2 | 237 | 254 (in-sample) |

Primary: beats chance, p = 0.0003; beats B1 by 66.7 points (95% CI +33.3 to +100).

Secondary, method minus B1 in top-3 rate (95% CI): test rare events +2.8 points (+1.1 to
+4.8), first-21-month anomalies **+20.0 (-8.0 to +48.0, not conclusive)**,
first-21-month rare events +5.8 (+2.7 to +9.3). All four beat chance at p < 0.01.

**Weak points:**
- Weaker than on Mission1: ranked first in 2 of 6 test anomalies (50 of 55 on Mission1),
  and 19 of 25 on the first-21-month anomalies, where B1 is not clearly beaten.
- Flags are poor on the test anomalies: 4 right, 15 wrong, 24 missed (F0.5 0.19; B1 0.00).
  On rare events F0.5 is 0.91 (B1 0.58 at 3 SD). The 3.29 threshold came from Mission1.
- On rare events, telemetry-free B3 does as well (348 vs 350), so that sample says little
  about reading telemetry.
- Quiet test windows with a flag: 8 of 60 (B1: 8 at 3 SD, 0 at 5 SD).

**Reading:** the ranking carries over to a second spacecraft without retuning, which
supports EXP-012, but 6 anomalies cannot say how well. Raw results:
`E:/ESA-AD/exp013/` (not in git).

**Correction check, 2026-12-07 (after the results; verdict unchanged):** ESA's GlobalSTD takes
its mean and SD from nominal data only; ours used the whole development half, as our
plan said. Rerun ESA's way, B1's top-3 counts are:
test anomalies 1 of 6 (unchanged), test rare events 351 of 356 (was 340; method 350),
first-21-month anomalies 17 of 25 (was 14; method 19) and rare events 254 of 257 (was
237; method 252). So the PASS stands, but **the method has no advantage over GlobalSTD
on Mission2 rare events**, and its lead on the 25 anomalies shrinks to +8 points (95% CI
-8 to +24). The secondary comparisons with B1 above are too favourable.

Anomaly counts: the paper lists 9 test anomalies; the released labels have 6, with the
same 644 events in total.

---

## EXP-012: Held-out root-channel test on ESA-Mission1 (the roadmap's "bet")

**Date:** 2026-12-07
**Status:** COMPLETE -- PASS. This plan was written before any EXP-012 code was written
or run. Nothing in it may change after the freeze record (below) is filled in.

**Question:** When an operator knows roughly when an anomaly happened, can
ChronoScope point to the affected channel(s) better than chance and better than
a published baseline, on ESA-Mission1 data it was never tuned on?

**Why:** EXP-008 and EXP-010 showed that the plain "who moved first" z-score rule
picks the labelled channel at chance level. docs/ROADMAP.md bets the next
months on this question.

**Data and split (ESA-ADB's own split, so others can compare):**
- ESA-Mission1 from the ESA Anomalies Dataset (Zenodo 12528696, CC BY 3.0 IGO).
- Development half = ESA-ADB's training part: the first 84 months (its last 3
  months are ESA-ADB's validation part). All method choices, all tuning and any
  look at individual events happen here only.
- Test half = the rest of the mission. In ESA-ADB's full-channel setting it
  holds 55 anomalies and 36 rare nominal events. Used ONCE.
- Channels: the 58 target channels (channels.csv Target = YES). Labelled
  channels that are not targets are dropped; an event left with no labelled
  target channel is excluded, and the count is reported.

**Task:** For each event the method sees the target channels over the window
[label start − 2 h, label end] (capped at label start + 24 h), plus any data
before it, and outputs (1) a ranking of all target channels and (2) a set of
flagged channels.

**Primary outcome:** a top-3 hit — at least one labelled channel is among the
method's top 3 — counted over the test-half Anomalies.

**Secondary outcomes (always reported, no pass bar):**
- top-1 and top-5 hits; mean reciprocal rank of the first labelled channel;
- event-window channel-aware F0.5: ESA-ADB's channel rule applied inside each
  window (labelled and flagged = TP, labelled and not flagged = FN, flagged
  but not labelled = FP);
- the same outcomes for the test-half Rare Events;
- false alarms: channels flagged in 60 random test-half windows at least 12 h
  from any label.

**Comparisons:**
- **B0, chance:** for an event with L labelled channels among N available
  target channels, a random ranking puts one in the top 3 with probability
  1 − C(N−L, 3) / C(N, 3). The chance total is the sum over events; its exact
  (Poisson-binomial) distribution gives the p-value.
- **B1, published baseline:** ESA-ADB's GlobalSTD, reimplemented: mean and SD
  per channel from the development half; rank channels by their largest |z| in
  the window; flag at 3 SD and at 5 SD (the tolerances ESA-ADB lists).
- **B2, EXP-010's calibrated onset rule**, for continuity.

**Candidate method (developed on the development half, frozen before the
test):** learn each channel's normal behaviour from years of nominal data
(outside labelled windows); predict each target channel from its own recent
values, the other channels and recent telecommands; score a channel in the
event window by how rare its largest prediction error is compared with that
channel's own errors over the development half (an empirical tail probability,
so near-constant channels cannot dominate as they did in EXP-010); rank by that
score. The model class and parameters may change during development; the final
choice goes into the freeze record.

**Pass bar (fixed now):** PASS only if, on the test-half Anomalies, both hold:
1. the method's top-3 hits beat chance (B0) with a one-sided exact p < 0.01;
2. the method beats GlobalSTD's ranking (B1) in top-3 hit rate, and the paired
   bootstrap 95% CI of the difference (10,000 resamples of events, seed 12)
   lies entirely above 0.

Anything else is FAIL. Secondary outcomes are reported either way.

**Procedure:**
1. Commit this plan before any EXP-012 code runs on the test half.
2. Develop only on the development half.
3. Freeze: fill in the record below (git commit, parameters, exact split
   timestamp, event counts after filtering) and commit it.
4. Run once on the test half. Report every number, PASS or FAIL. No re-tuning.
5. If FAIL: record why, move to the roadmap's fallback; any new method needs
   fresh data (ESA-Mission2 or ESA-Mission3).

**Known limits, stated up front:**
- EXP-008 and EXP-010 already ran older methods on all 196 events, both halves,
  and their totals were seen. To limit bias, no individual test-half event is
  inspected before the test run.
- Knowing the event time is a simplification (in operations an alarm gives
  it). Finding events is a different task, scored by ESA-ADB's own pipeline, so
  these results are not directly comparable to ESA-ADB's published detection
  scores.
- 55 test anomalies give moderate power; a small real gain may still FAIL.
  That is accepted.

**Optional confirmation:** ESA-Mission2 (ESA-Mission2.zip, 4.1 GB; never used by
ChronoScope): run the frozen method once on its test half and report. It has few
anomalies, so there is no pass bar.

**Addendum 1, 2026-12-07 (before any EXP-012 outcome, development or test):** the plan
and pass bar are unchanged. Two clarifications and one extra baseline:
- Split: development = before 2007-01-01 00:00 (84 months from 2000-01-01), by event
  start. Labels give 63 anomalies + 42 rare events for development and 55 + 36 for the
  test, as the plan says; no event straddles the split or lacks a target channel.
- Channel labels repeat a lot in the development half (e.g. channels 14/21/29, 41-46).
  So a rule that never looks at telemetry could beat chance. Extra baseline, reported
  with no pass bar: **B3, usual suspects** = rank channels by how many development
  anomalies label them. The candidate method must not use label history.

**Freeze record (frozen 2026-12-07, before any test-half outcome):**
- Code commit: bad8ba4, `src/chronoscope/spacecraft/root_channel.py`.
- Method: simpler than the plan's sketch, because own-history errors already worked on
  the development half; other channels and telecommands are NOT used. On 5-min bins,
  per channel: (1) largest distance of a sample from the median of the previous 2 h;
  (2) how far a sample lies outside the previous 3 days' min-max range, relative to
  that range. Each window maximum is compared with 1,500 random nominal
  development windows of at least the same length; score = sum of the two -log10 tail
  probabilities (extended beyond the sample by log10 of the excess). Seed 12.
- Flag threshold: score >= 3.29 (best development F0.5).
- Split: 2007-01-01 00:00. Test events: 55 anomalies / 36 rare events, before the
  run's own check that a labelled channel has data.
- B1 mean and SD: development half, 30 s zero-order hold. B2: onset rule with
  calibration, 6 h of history, 58 target channels, both orderings. Quiet windows: 60,
  30-min pseudo-events plus the 2 h lead.
- Development result (not evidence): top-3 62/63 anomalies vs 20.9 by chance, B1 42,
  B2 26 (time) / 50 (evidence), B3 24; 8 of 60 quiet windows had a flag. Calibrated on
  the first 18 months only, the same rule got 35/36 later anomalies. Windows moved to
  before the event or days earlier gave 23-26/63, close to chance.

**Results (2026-12-07, test half run once): PASS.**

Primary, 55 test anomalies, a labelled channel in the top 3:

| Method | Top 3 | Top 1 | Top 5 | MRR | Top 3, events with <= 3 labelled channels |
|---|---|---|---|---|---|
| **ChronoScope (rarity)** | **51/55** | 50 | 52 | 0.92 | 19/23 |
| B0 chance (expected) | 18.9 | 9.3 | 25.8 | - | - |
| B1 GlobalSTD | 32 | 32 | 35 | 0.62 | 4/23 |
| B2 EXP-010 onset, by time | 25 | 9 | 36 | 0.35 | 11/23 |
| B2 EXP-010 onset, by evidence | 37 | 16 | 43 | 0.49 | 17/23 |
| B3 usual suspects (no telemetry) | 25 | 24 | 50 | 0.57 | **21/23** |

1. Beats chance: one-sided exact p = 9e-24 (bar: < 0.01).
2. Beats B1: top-3 rate +34.5 points, paired bootstrap 95% CI +21.8 to +47.3 (bar: > 0).

Secondary:
- Rare events (36): top 3 in 35 vs 25.6 by chance, B1 21, B3 25.
- Flags, anomalies: F0.5 0.84 (293 TP, 11 FP, 244 FN) vs B1 0.60 (3 SD) and 0.64 (5 SD):
  few wrong channels, but nearly half of the labelled channels are missed. Rare
  events: 0.55 vs 0.26 and 0.18.
- False alarms: 10 of 60 quiet windows had at least one flag (B1: 11 and 10).
- Development to test: 62/63 -> 51/55 (98% -> 93%).

**What it does and does not show:**
- Given the event time, it finds an AFFECTED channel. It does not detect events, and an
  affected channel is not a root cause: ESA's labels mark which channels look wrong,
  not why.
- On events with few labelled channels (<= 3), the telemetry-free usual-suspects rule
  did slightly better in the top 3 (21 vs 19 of 23), because this mission's faults
  repeat. The method's advantage is that it needs no fault history and ranks the
  right channel first (50 vs 24 over all anomalies).
- Anomalies of the same kind recur, so the 55 are not fully independent and the p-value
  and CI are somewhat too optimistic.
- One mission. No cross-channel, telecommand or causal (PCMCI) step is used, so this
  supports the telemetry method, not ChronoScope's causal engine.
- EXP-008/010 asked a harder question (who moved first, 76 channels), so this does not
  overturn them.

Raw results: `E:/ESA-AD/exp012/test_result.json` (not in git). Next: the optional
ESA-Mission2 confirmation with the frozen method.

**Correction check, 2026-12-07 (after the results; verdict unchanged):** ESA's GlobalSTD takes
its mean and SD from nominal data only; ours used the whole development half, as our
plan said. Rerun ESA's way, B1's top-3 counts are:
anomalies 32 of 55 (unchanged), rare events 31 of 36 (was 21; method 35). So the PASS
stands, but the advantage on rare events is much smaller: +11 points (95% CI +3 to +22).

---

## EXP-011: Pooled storm-vs-quiet reset rates over several CubeSats

**Date:** 2026-12-06
**Status:** COMPLETE (8 satellites) -- null result. Plan below committed before any new satellite's storm
results were computed.

**Question:** Pooled over several satellites, do resets happen more often during
geomagnetic storms? EXP-009 alone could not exclude an effect of up to ~3x.

**Plan (fixed in advance):**
- Satellites: 5-10 from SatNOGS DB with a decodable reset counter or uptime clock
  and frames covering 2023-2025. Chosen on counter quality and coverage only,
  sampled on fixed neutral dates. Commissioning reset loops are cut using the
  counter alone, without looking at Kp. GRBAlpha (EXP-009) is included, and the
  pool is also reported without it because its result is already known.
- Primary: Kp >= 5, gaps <= 12 h, one counter per satellite, common rate ratio
  stratified by satellite x month, exact conditional 95% CI (DEC-017).
  (Note added 2026-12-10, not part of the plan: GFZ gives Kp in thirds, and the
  code compared the decimal value with 5.0, so Kp 5- (4.667), which NOAA counts
  as G1, was quiet time. The results below use that reading.)
- Secondary: Kp >= 6; one reset per 24 h; leave-one-satellite-out.
- Reading: CI above 1 = storms raise resets; CI below 1 = fewer; otherwise no
  detectable effect, and the upper limit is the largest effect not ruled out.

**Addendum 2026-12-07 (before any new satellite's storm results):** counter-only
checks (SharjahSat-1 on a partial download) show scheduled reboots: KSU-CubeSat
(`uptime`) after ~24 h (394 of its 865 resets in gaps <= 12 h fall at 23.9-25 h),
SharjahSat-1 (`restart_count`) after ~48 h. Scheduled reboots cannot respond to
storms and pull the ratio towards 1. The primary analysis is unchanged. One extra
secondary analysis: drop resets whose estimated run length (last uptime + time to
the next boot) is 23.5-25 h (KSU) or 47-49 h (SharjahSat-1). Same exposure.

**Addendum 2, 2026-12-07 (still before any new satellite's storm results):** exports
for Orbicraft-Zorkiy (`uptime_uhf`), UWE-4 (`beacon_payload_uptime`, clock 3.62% fast,
corrected) and Alsat-1N (`uptime`) decoded. No commissioning loop to cut.
- Detector fix: a lone corrupt reading, or a new uptime longer than the gap since the
  last reading (impossible for a reboot), no longer counts as a reset. In gaps
  <= 12 h: Zorkiy 88 -> 63, UWE-4 709 -> 621, Alsat-1N 793 -> 752, KSU 865 -> 863
  (the UWE-4 change includes the clock correction).
- More timers: UWE-4 96 h (565 of 621 resets), Alsat-1N 48 h (341 of 752),
  Zorkiy 24 h (13 of 63). Final ranges for the no-timer analysis, in hours on each
  satellite's clock (they replace addendum 1's): KSU 23.5-25, Zorkiy 23.5-25,
  UWE-4 95-97, Alsat-1N and SharjahSat-1 47-49 (SharjahSat-1 from `system_uptime`,
  since `restart_count` carries no run length).

**Addendum 3, 2026-12-07 (still before any new satellite's storm results):** final
first-round set = GRBAlpha, KSU-CubeSat, SharjahSat-1 (from 2023-03-01: 135 restarts
in its first month are a commissioning loop), Zorkiy, UWE-4, Alsat-1N, VZLUSAT-2
(`obc_boot_count`, one corrupt reading dropped) and ENSO (`ttc_resets`, which only
rises, unlike `obdh_nb_of_obdh_resets`; cut at 2025-11-04, when late-stamped frames
make it run backwards). ENSO and VZLUSAT-2 carry no uptime clock, so any timer
reboots there cannot be removed.

**Results (2026-12-07, 8 satellites): no detectable effect of storms on resets.**

Primary (Kp >= 5): **pooled ratio 0.96 (95% CI 0.83-1.11)**; 212 storm resets in
10,596 h vs 219.0 expected; 3,529 quiet resets in 208,345 h; 283 informative strata.

| Satellite | Storm resets / h | Quiet resets / h | Within-month ratio (95% CI) | Kp >= 6 |
|---|---|---|---|---|
| GRBAlpha | 5 / 1,504 | 256 / 33,204 | 0.73 (0.23-1.74) | 0.50 (0.01-2.87) |
| KSU-CubeSat | 54 / 648 | 809 / 11,812 | 0.99 (0.73-1.31) | 0.93 (0.54-1.50) |
| SharjahSat-1 | 45 / 882 | 458 / 9,624 | 1.10 (0.78-1.51) | 1.29 (0.81-1.98) |
| Zorkiy | 1 / 1,011 | 62 / 20,818 | 0.33 (0.01-1.99) | 0.00 (0.00-3.40) |
| UWE-4 | 23 / 2,474 | 598 / 64,880 | 0.88 (0.55-1.34) | 0.98 (0.44-1.91) |
| Alsat-1N | 46 / 1,646 | 704 / 26,260 | 1.06 (0.76-1.43) | 1.05 (0.60-1.71) |
| VZLUSAT-2 | 5 / 1,634 | 163 / 31,538 | 0.68 (0.22-1.64) | 0.00 (0.00-1.90) |
| ENSO | 33 / 799 | 479 / 10,211 | 0.90 (0.60-1.29) | 0.93 (0.46-1.70) |
| **Pooled** | **212 / 10,596** | **3,529 / 208,345** | **0.96 (0.83-1.11)** | **0.99 (0.78-1.24)** |

| Pooled secondary | Kp >= 5 | Kp >= 6 |
|---|---|---|
| One reset per 24 h | 0.97 (0.79-1.17) | 0.98 (0.70-1.34) |
| Without GRBAlpha | 0.97 (0.84-1.12) | 1.00 (0.79-1.26) |
| Leave-one-out, range of ratios | 0.93-0.98 | 0.90-1.02 |
| No timer reboots | 0.93 (0.77-1.11) | 0.99 (0.73-1.30) |
| No timer reboots, one per 24 h | 0.89 (0.66-1.18) | 0.81 (0.46-1.31) |
| Exploratory, NOT planned: gaps <= 3 h only | 1.18 (0.83-1.64) | 1.32 (0.75-2.17) |

Every interval includes 1.

**Largest effect not ruled out:** by the plan, +11% (Kp >= 5) and +24% (Kp >= 6).
That is optimistic: a gap counts as storm time if Kp reached the threshold anywhere
in it, which blurs a real effect towards 1. The unplanned <= 3 h check, with far fewer
resets (41 in storms), allows up to 1.6x and 2.2x. Either way, well below EXP-009's ~3x.

**Why stratify:** the crude ratio over all satellites is 1.18 (1.02-1.36), which looks
like a storm effect. It vanishes within satellite x month, because satellites that
reset often contribute more of their hours in stormy years.

**Limits:** many resets are timer reboots (removable only where there is an uptime
clock); extreme storms are too rare to test; all low-Earth-orbit CubeSats; Kp measures
geomagnetic activity, not radiation dose. Frames are missing while a satellite is
off, so a storm that silences one is not counted. Configs and raw results:
`E:/satnogs/exp011*.json` (not in git). GreenCube and UmKA-1 exports can be added later.

---

## EXP-010: Calibrated onset diagnosis on ESA-Mission1 (re-test of EXP-008)

**Date:** 2026-12-06
**Status:** COMPLETE -- **FAIL** (both success criteria missed)

**Question:** Do per-channel calibrated thresholds and evidence ranking
(DEC-016) find the labelled channel among all 76 better than chance, and do
real events look different from quiet windows?

**Setup:** esa_adb --all --all-channels --calibrate --rank evidence
--search-lead 2h --null 60. 196 events, 60 null windows, no failures.
The time ranking was recomputed from the same JSON. PASS bar, set before the
results were read: first-is-labelled at least ~1.5x chance AND clearly more
deviating channels in events than in null windows.

| Metric | EXP-008 all-ch | EXP-010 evidence | EXP-010 time |
|---|---|---|---|
| First deviation is a labelled channel | 37 / 196 | **20 / 196** | **44 / 196** |
| Chance level | ~38.5 | 41.0 | 41.0 |
| Lift over chance | 0.96x | 0.49x | 1.07x |
| Labelled channel rank (median) | 7 | 5 | 5 |
| Labelled in top 3 / top 5 | 55 / 77 | 52 / 91 | 72 / 91 |
| Median first lead vs label start | -29.7 min | +0.3 min | -116.8 min (edge artefact) |
| Channels deviating per event (median) | 35 | 27 | 27 |

Null windows: 60 / 60 contain a deviation; median 18 channels deviate.

**Verdict: FAIL.**
1. Root channel: time ranking is at chance (44 vs 41); evidence ranking is
   worse than chance (20 vs 41).
2. Events vs quiet: 27 vs 18 channels looks like a difference, but event windows
   are longer (median event 5.4 h vs 30 min). The 60 events of 30 min or less
   show 19 -- the same as quiet time.

**Why it failed:**
- Evidence ranking is dominated by nearly constant channels: their noise scale is
  almost zero, so any change gives a huge z. In 131 / 196 events the winner hit the
  z cap (1e6); channels 3 and 1 alone "won" 85 times. Excluding capped channels
  post hoc does not rescue it (35 vs ~44 chance).
- A few hours of baseline does not cover normal operations (mode changes,
  eclipses, daily cycles), so about 18 channels leave it in any quiet window.
- Moving the search start to -2 h only moved the edge artefact to -2 h. The
  "labels start late" reading in EXP-008 is therefore not supported.

**Consequence:** ChronoScope cannot currently claim root-cause finding on real
spacecraft telemetry. More threshold tuning on these same 196 events risks
overfitting; a next attempt should learn normal behaviour from weeks of data
(including periodic and commanded changes) and be tuned on an early part of the
mission, then tested once on the rest.

---

## EXP-009: Do GRBAlpha's resets cluster in geomagnetic storms?

**Date:** 2026-12-06
**Status:** COMPLETE -- **NULL RESULT** (no detectable storm effect; large effects
not seen, modest ones not excluded)

**Question:** Is GRBAlpha's (NORAD 47959) reset rate higher during geomagnetic
storms than in quiet time, per hour actually observed?

**Data:** Full SatNOGS DB export (3.48 GB): 9,650,141 frames, 100,856 unique
decoded with the grbalpha decoder, 2021-03-22 -> 2025-06-09 (none decoded later).

| Year | Decoded frames | With reset_count | Days with reset_count |
|---|---|---|---|
| 2021 (from 22 Mar) | 10,162 | 4,562 | 283 |
| 2022 | 23,970 | 12,956 | 365 |
| 2023 | 30,744 | 16,579 | 365 |
| 2024 | 24,324 | 12,898 | 366 |
| 2025 (to 9 Jun) | 11,656 | 6,171 | 160 |

Most raw frames do not decode, but beacons are interleaved with them all the way
through. CORRECTION: an earlier note here, based on samples of 200 frames, said
2023-24 could not be tested. That was wrong; solar maximum is well covered.

**Method:** satnogs analyze --start 2021-04-10 --reset-cols reset_count
--uptime-cols none, max gap 12 h. Only reset_count (the radio/COM counter) is
used: auto columns count one reset twice (COM and OBC) and include false uptime
drops from misordered frames. Check: boot time (frame time - uptime) falls inside
the detected gap for all 288 resets.

| | Kp >= 5 | Kp >= 6 |
|---|---|---|
| Observed storm / quiet hours | 1,503 / 33,204 | 528 / 34,179 |
| Resets storm / quiet (27 more in gaps > 12 h, excluded) | 5 / 256 | 1 / 260 |
| Resets per day storm / quiet | 0.080 / 0.185 | 0.045 / 0.183 |
| Rate ratio (95% CI) | 0.43 (0.14-1.02) | 0.25 (0.01-1.40) |

Verdict printed: "No clear difference" for both.

**The raw ratio below 1 is confounded, not protection by storms.** Resets became
rare late in the mission (115 in 2021 after 10 Apr, 96 in 2022, 67 in 2023, 7 in
2024, 3 in 2025) just as solar maximum brought more storms. Checks using exact
boot times (E:\satnogs\exp009_robust.py):
- Kp >= 5 at boot: 4 resets, 3.5 expected from each month's own rate
  (month-stratified ratio 1.13). Kp >= 6: 0, 0.9 expected.
- Kp >= 5 within the previous 24 h: 14 resets, 18.7 expected (ratio 0.73).
- Starting 2021-06-01 instead (skipping a second reset burst on 30 Apr-1 May
  2021) changes nothing: ratio 0.45 (0.15-1.07).

**Gannon storm (10-13 May 2024):** 131 counter frames, reset_count constant at
337 and uptime rising through 51 -> 55 days. GRBAlpha's radio did not reset.
Across all 51 observed hours at Kp >= 8 there were no resets.

**Caveats:**
1. Low power: only 4 resets coincide with storms, so a storm effect of up to
   roughly 3x (Kp >= 5) cannot be excluded.
2. Resets come in bursts (software / power), so the Poisson intervals are too
   narrow. Bursts inside one gap count once.
3. Kp is planetary; LEO dose also depends on the South Atlantic Anomaly and on
   solar protons, which Kp does not measure.
4. One satellite, one counter (COM). The robustness checks were chosen after
   seeing the raw result.

---

## EXP-008: First run on real spacecraft telemetry (ESA Anomalies Dataset)

**Date:** 2026-12-05
**Status:** COMPLETE (2026-12-06) -- labelled-only run PASS on its own terms;
all-channel rerun FAIL (root channel found at chance level). See both tables.

**Question:** On real ESA mission telemetry with engineer-labelled anomalies,
does the earliest-deviating channel match the labelled channels, how often does
it lead the label start, and how often is it preceded by a telecommand?

**Setup:**
- Data: ESA Anomalies Dataset, Mission1 (76 channels, 698 telecommands, ~14
  years, 3.51 GB compressed): https://doi.org/10.5281/zenodo.12528696
- Tool: src/chronoscope/spacecraft/esa_adb.py (DEC-014). Per event: 6 h before /
  1 h after, 30 s zero-order hold, robust z > 4 for 2 samples, telecommands in
  the 30 min before the first deviation.
- Run: python -m src.chronoscope.spacecraft.esa_adb --root <ESA-Mission1> --all --json exp008.json

**Finding before the run (from the dataset paper):** ESA anonymised the
timelines ("channel names, timelines, or types of measured values"), explicitly
so that methods cannot "expect anomalies in specific times, e.g. during
increased solar activity". So ESA-AD can NOT be joined with the DSCOVR corpus;
the planned space-weather cross-check moves to a dataset with real dates
(SatNOGS or a CubeSat pilot).

**Run (2026-12-06):** local machine, default settings, 196 events, 76
channels, 698 TCs, no errors. JSON: data/exp008.json (not committed).

**Results:**

| Metric | Value |
|---|---|
| Diagnosable events (118 Anomaly, 78 Rare Event) | 196 |
| Events with a deviation (robust z > 4) | 180 (92%) |
| First deviation is a labelled channel | 180 / 180 (tautological, see caveat 1) |
| First deviation before the label start | 107 / 180 (59%) |
| Telecommand in the 30 min before the first deviation | 73 / 180 (41%) |
| -- Rare Events / Anomalies (corrected 2026-12-06; first written as 58/74, 21/106) | 54 / 74 (73%) vs 19 / 106 (18%) |
| Multi-channel events / with >= 2 onsets (an ordering) | 164 / 148 |
| First-onset lead vs label start: median (quartiles) | -14.5 min (-26.5, +0.3) |
| First onset within +-30 min of the label start | 175 / 180 |

**What it means:** On real ESA telemetry the onset-order tool finds a clear
deviation in 92% of labelled events, and in most of them it starts a few
minutes to half an hour *before* the engineers' label begins -- i.e. labels
tend to start slightly late, and the tool can point at where the event really
began. Rare Events mostly follow a telecommand (73% have one just before),
while Anomalies mostly do not (18%), so "was it commanded?" is a cheap, useful
first triage question. For 148 multi-channel events the tool gives an explicit
channel ordering an engineer can check.

**Caveats (honest):**
1. Only the labelled channels are scanned (no context channels), so "first
   deviation is labelled" is true by construction. Scanning all 76 channels is
   the real test of whether the tool would find the right channel unaided.
2. "Telecommand before" is co-occurrence in a 30 min window, not causation; no
   baseline rate of TCs in random 30 min windows yet.
3. Onset = robust z > 4 against the 6 h before; slow drifts may be missed or
   dated late. PCMCI was not run (--pcmci off).
4. Timelines are anonymised, so none of this can be tied to space weather.

**All-channel rerun (2026-12-06, `--all --all-channels`, all 76 channels
compete; 196 events, ~2 h, no errors; data/exp008_allch.json, not committed):**

| Metric | Labelled-only | All 76 channels |
|---|---|---|
| Events with a deviation | 180 | 196 |
| First deviation is a labelled channel | 180 (by construction) | **37 / 196 (19%)** |
| Chance level for that (random deviating channel) | -- | ~38.5 / 196 |
| First deviation before the label start | 107 | 196 |
| Median first-onset lead | -14.5 min | -29.7 min (quartiles -29.8 / -28.4) |
| Telecommand in 30 min before first deviation | 73 | 63 |
| Channels deviating per event (median) | -- | 35 of 76 |
| Rank of the first labelled channel (median; top-3 / top-5) | -- | 7th (55 / 77 events) |

**Verdict: FAIL for unaided root-channel finding.** Once all channels compete,
the earliest-deviation rule picks a labelled channel no more often than chance
(37 vs ~38.5 expected). The "leads by ~30 min" number is an artefact: onset
search starts at label start - 30 min (`baseline_end_margin`), and with 76
channels some channel almost always trips z > 4 at the first allowed sample
(median 35 channels "deviate" per event; the same few channels -- 35, 27, 37 --
are "first" again and again). The labelled-only median of -14.5 min is also
floored by the same 30 min margin, so "labels start late" (above) is weaker
than it looked.

**What it means for ChronoScope:** a plain z > 4 "who moved first" rule is not
a usable root-cause finder on a real 76-channel spacecraft. Needed next:
per-channel noise calibration (z threshold chosen so each channel's false-onset
rate in quiet windows is ~1%), a search window that can start earlier than
-30 min, a quiet-window baseline (same rule on random non-event windows) to
report lift over chance, and ranking by evidence (peak z, persistence) rather
than by time alone. Re-test EXP-008 against the 37/196 chance-level baseline.

**Synthetic check (unit test):** planted story -- telecommand at T-15 min,
channel_1 drops at T-10 min, channel_2 follows at T+5 min, channel_3 unrelated.
Recovered: first deviation channel_1 (9.5 min before label), then channel_2
(5.5 min after), channel_3 quiet, TC_A flagged. 11 tests, 522 total passing.

---

## EXP-007: Plasma-era discovery + first causal attribution of the Gannon storm

**Date:** 2026-06-13
**Status:** Complete -- PASS (with documented caveats)

**Question:** (a) Does the richer plasma-era variable set recover more known
drivers? (b) Can the explanation layer attribute the Gannon superstorm to its
causal driver?

**Setup:**
- Discovery over [bz_min, bt_max, sw_speed_mean, density_mean, kp], tau_max 6,
  default 0.1 effect-size floor, 84,960-row matrix.
- Attribution via explanation.py over the top-5 Kp hours, both modes.

**Results -- richer discovery:**
- bz_min -> kp ROBUST: lag 1, val -0.182 (matches the 3-var -0.181) even with the
  bigger set. Scorecard PASS.
- Secondary drivers (sw_speed_mean, density_mean, bt_max) do NOT clear the 0.1
  floor. Honest reasons: plasma 72% missing (effective ~24k rows), and
  conditioning on Bz absorbs their shared variance (fast streams co-occur with
  southward Bz) so their DIRECT effect is weaker. One real cross-link appeared:
  density_mean -> bt_max (0.151).

**Results -- first attribution (Gannon, May 11 2024, Kp 9):**
- The 5 highest-Kp hours in 10 years are all Gannon; each preceded (1 h) by
  EXTREME southward Bz, -35 to -59 nT.
- FULL model (R^2 0.877): persistence-dominated (kp lag-1 coef 0.89); bz_min only
  ~+1.7 vs persistence ~+7.8 -- misleading, since persistence is itself downstream
  of sustained forcing.
- DRIVER model (--exogenous, R^2 0.470): bz_min at lags 1-6, all coefficients
  negative; the Kp-9 attributed to sustained extreme southward Bz summed over 6 h
  (correct causal direction, persistence removed).

**Interpretation:**
- The engine attributes the era's biggest storm to its actual cause: sustained
  extreme southward IMF. Correct sign, timing, dominant driver.
- The driver model OVER-predicts (Kp ~15-16 vs observed 9): physically
  meaningful, because Kp SATURATES at 9 while the linear model extrapolates the
  extraordinary forcing past the ceiling -- the forcing far exceeded what is
  needed to max out the index.
- Caveats: full-model attribution is persistence-confounded; the linear model
  ignores Kp saturation/nonlinearity; speed/density are not Kp parents at the
  conservative floor.

**Implications / next:** First product capability (causal attribution of
geomagnetic events). Next: saturating/nonlinear coupling for the Kp ceiling;
plasma-era refinement for secondary drivers; then spacecraft-anomaly diagnosis
(needs spacecraft telemetry) and the REST API.

**Reproducibility:**
- discovery --vars bz_min,bt_max,sw_speed_mean,density_mean,kp
- explanation --top 5            (full model)
- explanation --top 5 --exogenous (driver model)
- 511 tests (10 explanation: structural fit, event attribution, both modes, guards).

---

## EXP-006: PCMCI recovers southward-Bz -> Kp causation from real data

**Date:** 2026-06-10
**Status:** Complete -- PASS (with documented caveat)

**Question:** On ten years of real DSCOVR data, does PCMCI recover the known
directed coupling (southward IMF -> geomagnetic activity) and reject the
physically impossible reverse?

**Setup:** python -m src.chronoscope.causal.discovery --root <corpus> over
[bz_min, bt_max, kp], tau_max=6, alpha=0.01, on the 84,960-row hourly matrix
(EXP-005). Runtime ~20 s.

**Results (raw, --min-strength 0):**
- Gating link FOUND: bz_min -> kp at lag 1, val = -0.181, p ~ 0 -- negative sign
  (southward field -> higher Kp), the strongest cross-variable edge. Confirmed
  at lag 2 (val -0.055). bt_max -> kp also found.
- 6 forbidden reverse edges appeared (kp -> bz_min, kp -> bt_max), all weak
  (|val| <= 0.074) but flagged significant -> strict scorecard FAIL.

**Results (effect-size floor, default --min-strength 0.1):**
- Graph collapses to 7 edges. The ONLY surviving cross-variable causal edge is
  bz_min -> kp (lag 1, val -0.181); the rest are autocorrelations. ALL reverse
  edges vanish. Scorecard PASS.

**Interpretation:**
- Core known physics recovered from real data: southward IMF causally drives
  geomagnetic activity, 1-hour lag, correct sign, dominant strength -- beating
  the -0.549 contemporaneous correlation with a directed, confounder-conditioned
  edge.
- The reverse edges are NOT causal. They are the textbook artifact of linear
  PCMCI on strongly-autocorrelated geophysical series at very large N: effective
  N is far below 85k, so naive p-values call |corr| ~ 0.01 "p = 1e-90". Their
  disappearance at a 0.1 floor -- while the true driver (0.181) survives -- IS
  the proof they were significance-inflated noise, likely also fed by
  unconditioned solar-cycle/rotation common-mode.
- The evaluation framework did its job: the strict scorecard CAUGHT the
  artifacts instead of rubber-stamping them, forcing the correct effect-size
  analysis rather than a false all-clean.

**Implications / next:** Phase 2 core achieved -- engine recovers known physics
from real data, failure modes understood. Next: condition out common-mode
(solar-cycle/rotation) and/or adopt PCMCI+ to remove reverse artifacts at the
source; extend to plasma-era variables (sw_speed_mean, density_mean) on the
2016-2019 subset; then causal explanation + the diagnosis application (Phase 3).

**Reproducibility:**
- python -m src.chronoscope.causal.discovery --root <corpus> --save  (floored, PASS)
- ... --min-strength 0  (raw, shows the artifacts and a strict FAIL)
- 501 tests (29 causal: graph, scorecard, synthetic PCMCI recovering a known
  lag-2 driver + rejecting the reverse + passing the scorecard).

---

## EXP-005: Labeled training matrix built; Bz-Kp coupling confirmed (correlational)

**Date:** 2026-06-10
**Status:** Complete -- PASS

**Question:** Does the assembled pipeline (corpus + Kp + ICME, resampled and
aligned) produce a sane Phase-2 input, and does it reproduce the known
southward-Bz / geomagnetic-activity coupling at the correlational level?

**Setup:** Built <root>/derived/hourly_features.parquet via build_hourly_features
(DEC-009) on the real corpus. Build time ~45 s.

**Results:**
- 84,960 hourly buckets, 2016-07-27 -> 2026-04-05 (UTC). Complete regular spine.
- MAG coverage 90.7% (77,073 buckets); ~9% NULL gaps = real data outages.
- Kp on 100% of buckets (ASOF fill over the full-span Kp labels).
- Plasma on 23,672 buckets (pre-2019 only) -- matches the H1_FC cutoff.
- 3,837 buckets (4.5%) inside ICME passages -- matches the 1-second-level
  fraction (12.4M / 271M = 4.6%); resampling did not distort the labels.
- corr(bz_min, kp) = -0.549 over the full corpus.

**Interpretation:**
- NEGATIVE (southward field <-> stronger activity: physics holds) and MODERATE,
  which is correct. A same-hour linear correlation between hourly-peak Bz and
  3-hourly Kp cannot approach -1: Kp also depends on solar wind speed, dynamic
  pressure, the DURATION of southward Bz, and magnetospheric preconditioning,
  plus a propagation/response lag the same-hour alignment does not capture.
  Published Bz-Kp/Dst studies land in 0.4-0.7; -0.549 is in band. ~-0.95 would
  suggest leakage; ~0 would mean something broke.
- This is the correlational FLOOR for Phase 2. PCMCI tests LAGGED conditional
  independence (Bz at t -> Kp at t+1,t+2) while conditioning out confounders, so
  the causal analysis should recover a cleaner directed signal. The number is a
  sanity check, explicitly NOT a causal result.

**Implications / next:** Corpus is Phase-2-ready. Next: the evaluation framework
(how causal-diagnosis accuracy is measured), then integrate PCMCI/Tigramite and
run causal discovery, with Bz -> geomagnetic activity as the known-physics gate.

**Reproducibility:**
- python -m src.chronoscope.corpus.training --root <corpus>
- 472 tests (8 training-matrix tests: spine regularity, ASOF Kp fill on gaps,
  interval in_icme + attributes, plasma nulls, negative Bz-Kp corr, guards).

---

## EXP-004: ICME interval labels validated; cross-layer agreement on storms

**Date:** 2026-06-06
**Status:** Complete -- PASS

**Question:** Does the Richardson-Cane ICME catalog parse faithfully, do its
events match known superstorms, and do the ICME labels agree with the
independently-sourced Kp labels?

**Setup:**
- Built src/chronoscope/labels/icme.py: fetch the R&C HTML table, parse the
  18-meaningful-column grid (live table renders 19 cols incl. a trailing empty
  one; LASCO at index 17), write labels/icme/richardson_cane.parquet as an
  INTERVAL table. CorpusReader extended with an `icme` view + interval-join.
- Parsed the live table (revised 2025-11-07) into 619 ICME intervals,
  1996-05-27 -> 2025-09-08. Structure: 233 magnetic clouds, 206 partial,
  180 ejecta. (636 raw rows minus repeated yearly headers.)

**Results:**
- The three most geoeffective ICMEs (by min Dst) are real, documented
  superstorms, correctly ranked:
    1. 2003-11-20: Dst -422 nT (November 2003 superstorm)
    2. 2024-05-10: Dst -406 nT, V_max 960 km/s (Gannon / Mother's Day storm)
    3. 2001-03-31: Dst -387 nT (March 2001 storm)
- Cross-layer check on Gannon (the worst storm within the 2016+ corpus span):
  the ICME labels (Dst -406, V_max 960, magnetic cloud) and the Kp labels
  (max Kp 9.0 = G5 during the same ICME interval) INDEPENDENTLY agree it was
  the era's most extreme storm, with consistent timing.
- 12,375,959 MAG rows (~4.6% of 271M) fall inside ICME passages -- the
  causal-ready "ICME-active" labeled telemetry subset.

**Interpretation:**
- ICME labels are faithful: they rank the catalog era's biggest storms
  correctly, and they agree with a fully independent data source (Kp) on the
  flagship event. When an ICME passes, the geomagnetic response spikes in the
  same window -- exactly the physical coupling the causal engine must recover.
- Honest scope note: the ICME catalog spans 1996-2025 but telemetry + Kp start
  2016 (DSCOVR era). The usable labeled overlap is 2016+. Pre-2016 ICME rows
  simply don't join to telemetry (the Nov 2003 worst-event has no Kp to join,
  which is why a naive "worst ICME" Kp cross-check returns null -- expected,
  not a bug).

**Implications / next:**
- The labeling trio (Kp + derived G-scale + ICME) is complete and
  cross-validated. The corpus is fully labeled for Phase 2 causal discovery.
- Perf note: the BETWEEN interval-join over 271M rows x 619 intervals took
  ~6.5 min (nested scan, no index). For the causal pipeline, materialize an
  `in_icme` flag once rather than recomputing. Tracked, not urgent.

**Reproducibility:**
- python -m src.chronoscope.labels.icme --root <corpus>
- Cross-check: worst ICME since 2016 joined to kp on the interval -> Kp 9 / G5.
- 464 tests (24 ICME parser + reader icme-view tests).

---

## EXP-003: Geomagnetic (Kp) labels validated against ground-truth storms

**Date:** 2026-06-06
**Status:** Complete -- PASS

**Question:** Do the Kp/ap labels fetched from GFZ independently agree with
known geomagnetic storms -- in particular the Sept 2017 G4 event the telemetry
already validated against (EXP-001)?

**Setup:**
- Built src/chronoscope/labels/geomagnetic.py: fetch Kp + ap from the GFZ JSON
  webservice, derive G-scale (rounding Kp to nearest level), write
  labels/geomagnetic/kp_ap.parquet. CorpusReader extended with a `kp` view.
- Fetched the full corpus span (2016-07-26 -> 2026-06-07), ~29k 3-hourly
  intervals, into E:\chronoscope_corpus\labels.

**Results:**
- Sept 7-8 2017 window: max Kp 8.333 (= 8+, Kp level 8) -> g_scale 4 (G4).
  Matches the published G4 classification AND the telemetry signatures from
  EXP-001 (Bz -34 nT, |B| 34.5 nT, speed 860 km/s) for the same days.
- Corpus-wide max Kp: 9.0 on 2024-05-10 -- the Gannon / Mother's Day superstorm,
  the most intense geomagnetic storm in ~20 years (G5, Kp pegged at maximum).
  Surfaced automatically as the single most intense interval in the decade with
  no hinting.

**Interpretation:**
- Two independent data sources (GFZ geomagnetic indices; CDAWeb L1 telemetry)
  agree the Sept 2017 days were G4. The labels are correctly time-aligned and
  the G-scale derivation (round, not floor) is right.
- The labels independently recover the largest documented storm of the era as
  their top value -- strong evidence the fetch/parse/derive pipeline is faithful.
- Because MAG telemetry runs to present (plasma stops 2019), the May 2024 G5 is
  also in the magnetometer corpus -- a future telemetry-vs-label cross-check.

**Implications / next:**
- Geomagnetic labels are trustworthy and joinable (ASOF join on interval start).
- Next label source: Richardson-Cane ICME catalog (interval labels, the
  solar-wind DRIVERS) -- completes the labeling needed for causal validation.

**Reproducibility:**
- python -m src.chronoscope.labels.geomagnetic --root <corpus> --start 2016-07-26 --end 2026-06-07
- Join check: ASOF LEFT JOIN kp ON telemetry.timestamp >= kp.timestamp
- 437 tests (28 new pin the labels + reader views).

---

## EXP-002: Whole-corpus data-quality validation + density cleanup

**Date:** 2026-06-06
**Status:** Complete -- PASS (after remediation)

**Question:** Is the ENTIRE corpus physically trustworthy, not just the one
storm spot-checked in EXP-001? (Precondition for causal work.)

**Setup:**
- Built src/chronoscope/corpus/validation.py: four checks over the full corpus
  -- coverage (per-day rows vs theoretical max), b_field_consistency (stored
  |B| vs sqrt(Bx2+By2+Bz2)), physical_ranges (values vs generous bounds), and
  optional precise cadence on one day. Console + JSON report, CI-style exit code.
- Ran against E:\chronoscope_corpus (271.4M MAG, 1.38M plasma).

**Initial results:**
- coverage PASS -- MAG avg 97.2% (2,711/3,233 days >=95%, 19 days <50%);
  plasma avg 90.6%. Sparse days are real gaps, reported not failed.
- b_field_consistency PASS -- across all 271M MAG rows, only 4,655 (0.0017%)
  exceed tolerance; max discrepancy 13.4 nT on a handful of rows. The DEC-005
  column mapping holds corpus-wide. (Confirms EXP-001's 4-dp agreement at scale.)
- cadence (2017-09-07) PASS -- MAG median 1s / 100% at cadence; plasma median 60s.
- physical_ranges FAIL -- 647 plasma proton_density rows out of bounds.

**Diagnosis of the failure:** 636 negative densities (min -82.3 cm^-3) and 11
absurd highs (max 3.57e10 cm^-3). All non-fill (not -1e31) and all DQF=0, so
they bypassed the fill and DQF gates -- genuine source-level corruption.
Clustered on storm-active days (late May 2018, Oct 2018, May 2019). MAG clean.

**Fix (see DEC-007):** Added a physical-plausibility gate to the storage layer
(third tier alongside fill/DQF) and remediated the existing corpus in place with
scripts/clean_corpus_plausibility.py -- 647 rows removed across 83 files, no
re-fetch. Density valid range [0, 200] cm^-3.

**Result after fix:** Re-ran validation. ALL CHECKS PASSED. Plasma rows
1,382,215 -> 1,381,568. physical_ranges: all quantities within bounds.

**Interpretation:** The corpus is now trustworthy both on disk and
by-construction. The validation layer earned its keep on day one -- it found
647 corrupt, flagged-good, non-fill rows hiding in 1.38M that the EXP-001 spot
check could never have surfaced, and which would have quietly poisoned any
correlation/causal analysis (a single 3.5e10 spike wrecks a covariance).

**Implications / next:**
- Phase 1 data-quality story is closed. Corpus ready for event labeling + PCMCI.
- 409 tests (7 new pin the plausibility gate).

**Reproducibility:**
- python src/chronoscope/corpus/validation.py --root <corpus> --report corpus_validation.json
- python scripts/clean_corpus_plausibility.py --root <corpus> [--dry-run]
- Report artifact: corpus_validation.json (local, not committed).

---

## EXP-001: Corpus validation against the September 2017 G4 storm

**Date:** 2026-06-06
**Status:** Complete — PASS

**Question:** Does the freshly-backfilled 10-year DSCOVR corpus faithfully
reproduce a real, independently-documented space-weather event? (A go/no-go
trust check before any causal work is built on top of this data.)

**Setup:**
- Data: full corpus at data/corpus (271.4M MAG rows, 1.38M plasma rows,
  2016-07-27 -> 2026-06-05), built by scripts/build_dscovr_corpus.py.
- Target event: 7-8 September 2017 G4 severe geomagnetic storm — strongest of
  solar cycle 24, driven by the X9.3 flare CME. Inside the H1_FC plasma window,
  so both MAG and plasma are available.
- Method: DuckDB aggregate query over the 2017-09-07 -> 2017-09-09 window for
  min Bz_GSE, max |B|, max |B| recomputed from components, and plasma extrema;
  plus a quiet-day contrast (2017-09-01).

**Results (measured in corpus vs published DSCOVR record):**
- min Bz_GSE: -33.99 nT   (published ~ -32.9 nT, GSM) — match
- max Bt (|B|): 34.52 nT   (published peak ~ 34 nT) — match
- max |B| from sqrt(Bx²+By²+Bz²): 34.519197 nT vs stored 34.51962 — agree to 4 dp
- max bulk speed: 859.9 km/s   (published ~700+ km/s at first shock; stream
  intensified over the 2-day window) — consistent
- max proton density: 11.1 /cc; max ion temp: 1.55e6 K — shock signatures present
- Quiet day 2017-09-01: max |B| 11.08 nT, no storm signature

**Interpretation:**
- The corpus reproduces a documented G4 storm at the correct time with the
  correct magnitudes. Ingester + parser + storage carry real physics intact,
  end to end. The Bz sign convention is GSE here (published values often GSM);
  the dramatic southward swing and |B| spike are unmistakable in either frame.
- The |B|-vs-components agreement to 4 decimal places confirms the DEC-005
  column mapping is correct (no axis swap, no unit error).
- The quiet-day contrast confirms the storm signature is real signal, not a
  pipeline artifact.

**Implications:**
- The corpus is trustworthy enough to build labeled datasets and run causal
  discovery against (Phase 2). This was the precondition.
- Next: package the ad-hoc |B|/cadence/drop-rate checks into
  src/chronoscope/corpus/validation.py; cross-reference NOAA storm catalogs to
  label events; then PCMCI.

**Reproducibility:**
- Query: ad-hoc CorpusReader.query_df over data/corpus (storm_check.py, not
  committed — trivial to regenerate).
- Corpus build commit: 9d773a2 (scripts/build_dscovr_corpus.py).
- Published reference: SpaceWeatherLive / AGU Space Weather (Redmon et al. 2018)
  and the swsc-journal 07-08 Sep 2017 DSCOVR L1 analysis.

---

## Status: corpus built, first validation done (entering experiment phase)

We are still in the foundation-building phase. No model has trained, no causal
discovery has run. The first experiments will begin once the historical DSCOVR
corpus is persisted to Parquet (see DEC-004).

**Infrastructure milestone (2026-05-26):**

- *Corpus persistence layer built and unit-tested.* `src/chronoscope/corpus/storage.py` writes `TelemetryPacket` streams to year/month-partitioned Parquet with zstd compression and reads them back via DuckDB. Two instruments (`mag`, `plasma`) get separate trees with distinct schemas. HAPI fill values (`-1.0E31`) and bad plasma DQF rows are filtered at the storage boundary by default; both filters can be disabled for data exploration. Writes are idempotent — re-running a backfill window doesn't duplicate data. 28 new tests, all in `tests/unit/test_corpus_storage.py`. Honest caveat: zero real DSCOVR data has flowed through this code yet (network limits); the first real-data run is the next task.

**Pre-experiment recon (2026-05-26):**

- *HAPI column order verified against live `/info` responses.* Discovered three things the documented-schema-based parser got wrong (vector flattening, position of DQF, B-field stddev mistaken for GSE component). Discovered that `DSCOVR_H1_FC` ends 2019-06-27; only `DSCOVR_H0_MAG` covers the full ~11-year operational period. Parser rewritten with verified mappings; +6 net new tests including a regression test that asserts stddev/RTN columns can't leak into the GSE parameters dict. Full details in DECISIONS.md DEC-005.
- *Coverage matrix for the corpus we will build:*

  | Product | Cadence | Coverage | Records (estimate) |
  |---|---|---|---|
  | `DSCOVR_H0_MAG` | 1 sec | 2015-06-08 → present (~11 yr) | ~350M |
  | `DSCOVR_H1_FC`  | 1 min | 2016-06-03 → 2019-06-27 (~3 yr) | ~1.5M |

  The asymmetry matters: any joined plasma+MAG corpus is limited to the ~3-year plasma window until we ingest NOAA NCEI post-2019 plasma (deferred, possible DEC-006).
- *HAPI fill value confirmed:* `-1.0E31` is the documented fill for both datasets. The current `_safe_float` keeps these values; pre-corpus filtering is queued.

**Pre-experiment recon (2026-05-25):**

- *Archive access path identified:* NASA SPDF/CDAWeb HAPI server at
  `https://cdaweb.gsfc.nasa.gov/hapi/` serves DSCOVR_H0_MAG (1-sec mag) and
  DSCOVR_H1_FC (1-min plasma) as ASCII CSV over HTTPS. No auth, no API key.
  Documented in DEC-004 and `src/chronoscope/ingestion/noaa_dscovr_archive.py`.
- *Corpus volume estimate:* ~6–11 GB raw for 10 years of both products,
  ~1–3 GB on disk as zstd-compressed Parquet. Inferred from sibling-dataset
  file sizes at SPDF (THEMIS 1 Hz magnetometer ≈ 1.7 MB/day) and cadence
  arithmetic; **not yet verified by an actual download** because the development
  environment could not reach NASA domains.
- *Operational date:* DSCOVR commissioned 2016-07-27. Earlier data is
  ground-test only and must be excluded from any training corpus. Enforced in
  the ingester (`DSCOVR_OPERATIONAL_DATE` constant + test coverage).

**Anticipated first experiments (after corpus build):**

- **EXP-001:** Baseline — run PCMCI on a single year of DSCOVR data, see what
  causal relationships are discovered. Validate against known solar wind
  physics (e.g., Bz southward → enhanced geomagnetic activity).
- **EXP-002:** Sensitivity to window size — does causal discovery quality
  depend on how long a time window we feed PCMCI?
- **EXP-003:** Validation against NOAA event catalog — when a documented space
  weather event occurred (G-storm of e.g. May 2024), did our causal graph
  identify the correct triggering parameter (Bz, V, Np)?

---

## Template for Future Experiments

```
## EXP-NNN: [Short title]

**Date:** YYYY-MM-DD
**Hypothesis:** What we expected to happen and why.

**Setup:**
- Data: [which corpus, what date range, how much]
- Method: [algorithm, library, key parameters]
- Compute: [single machine, time taken]

**Results:**
- [Concrete numbers, charts, examples]
- [Both positive and negative findings]

**Interpretation:**
- What does this mean?
- Did it match the hypothesis? Why or why not?

**Implications:**
- What we change going forward
- What we should try next
- What we definitively rule out

**Reproducibility:**
- Script location: scripts/experiments/expNNN_*.py
- Commit hash: [git SHA]
- Random seed: [value]
```

---

## Key Practices

1. **Log everything, including failures.** Failed experiments are more
   informative than successful ones if we record why they failed.

2. **One experiment = one question.** Don't bundle multiple variables in one
   experiment. Hard to interpret results.

3. **Save the data and the code.** Every experiment should be reproducible.
   Commit the script. Note the data version.

4. **Write interpretation BEFORE checking results.** Force ourselves to predict
   outcomes — this calibrates intuition over time.

5. **Cite sources.** When applying a technique from a paper, link the paper.
   When borrowing code from a library, link the docs.
