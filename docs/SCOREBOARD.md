# Scoreboard: the best result for each job, and what the next version has to beat

One row per job that ChronoScope does. Every new version is compared with the best result here before it goes in. The numbers come from [EXPERIMENTS.md](EXPERIMENTS.md), failures included.

**Last updated:** 2026-12-27, up to EXP-071 (EXP-048: first part, EXP-061: running).

| Job | Best so far | The simple method next to it | The next version has to beat |
|---|---|---|---|
| Which channels did a long anomaly affect? (spacecraft) | Affected channel in the first three for 51 of 55 (ESA Mission 1) and 5 of 6 (Mission 2), EXP-012, EXP-013 | GlobalSTD: 32 of 55, 1 of 6 | 51 of 55 without losing any on Mission 2, then the same on a mission not used yet |
| Which channels did a short fault affect? (sudden, up to 2 hours) | Right part in the first three for 54 of 58, EXP-042 | z-score: 23 of 58 | 54 of 58, and 47 of 51 on the newer attacks of EXP-046 (measured on used data, EXP-059) |
| The same with only minutes of history before the fault | **Partly passed.** The repaired score has the right service in the first three for 88% of 430 faults in two computer systems, the one before the repair 57%, EXP-054 | z-score: 93%. The published method BARO: 93% | 93% on computer systems not used yet, and at least 49 of 58 on the test plant with 20 minutes of history, where the z-score gets 41. Two attempts to hold back channels that never moved before failed (EXP-055, EXP-056). On 337 faults in two newer systems the shipped score is level with the simple methods: 82%, z-score 80%, BARO 77% |
| The same with at least a day of history, computers | 78% of 388 faults in the first three, first for 67%, EXP-056 (measured, not a mark of its plan) | z-score: 66%, first 55%. BARO: 71%, first 48% | 78% and 67% on systems not used yet, written down as a mark before |
| Which signal of a machine's control was changed, mostly on or off | 49 of 100 faults on a lathe in the first three, EXP-056 | z-score: 25 | 49 on another machine |
| Which sensor did the plant's own experts name? (natural troubles of minutes to 2 hours) | **Failed.** 23% of 22 places in a distillation plant in the first three, EXP-058; 25% at ordinary moments | largest z-score 47%, z-score of the mean 39%, BARO 23% | 60%, and more than the largest z-score, on another plant |
| Which system failed, when everything else reacts to it? (natural troubles of seconds to minutes) | **Passed.** The system in the first three for 64% of 198 troubles of real drones, first for 40%, EXP-059. Mechanical 88%, GPS 67%, altitude 55%, external position 45% | version before 52%, z-score of the mean 41%, largest z-score 36%, BARO 28%; chance 41% | 64% on another machine, with GPS not below 80% of 40 (level after the repair of EXP-060, used data) |
| Which sensor failed? (simulated drone, six sensors, 30 seconds) | **Passed.** 80% of 60 in the first three, first for 63%, EXP-060. Remote control 0 of 10 | version before 25%, z-score of the mean 55%, largest z-score 17%; chance 23% | 80% on real flights |
| Which sensor is wrong, when others measure nearly the same? (faults put into real sensors, 2 hours) | **Passed.** 73% of 776 in the first three, first for 59%, EXP-062. Drifting 74%, stuck 37% | version before 70%, largest z-score 25%, BARO 12%, z-score of the mean 10% | 73%, then the same on real sensor failures |
| Which sensor is stuck at one value? (freezes put into real river sensors, 2 hours, about 35 sensors) | **Passed.** 75% of 175 in the first three, first for 64%, EXP-063. pH 7% | version before 17%, z-score of the mean 8%, largest z-score 6%, BARO 0% | 75%, and real standstills: only 4 so far |
| Which sensor failed, when nobody staged it? (technicians' marks, about 35 sensors) | **Failed.** 57% of 201 in the first three, first for 40%, EXP-063; 64% were needed. Failures that show a jump 86%, others 34% | BARO 48% (turbidity spikes 93%), largest z-score 38%, z-score of the mean 31%, chance 9% | 64%, and clearly more than BARO |
| The same, written down by the people who run the sensors (three lakes, about 58 sensors) | **Passed.** 66% of 50 in the first three with a new score that is not used; 64% as it is, first for 50%, EXP-064. Troubles up to 2 hours 82%, longer ones 29% | largest z-score 48%, z-score of the mean 36%, BARO 26%, chance 7% | 64% on another site (the 29% come from the order for short events on the first two hours; see the next row) |
| The same, for troubles of more than two hours (technicians' marks in another river, about 25 sensors) | **Passed.** 52% of 549 in the first three, first for 32%, EXP-065. 8 hours to 2 days 59%, longer than 2 days 35% | version before 45%, largest z-score 28%, BARO 26%, z-score of the mean 16%, chance 13% | See the next row |
| The same river two years later, about 82 sensors, half the troubles longer than 56 hours | **Partly passed.** 36% of 720 in the first three, first for 24%, EXP-066; 52% were needed. Longer than 2 days 26%, turbidity 28% | version before 28%, BARO 24% (turbidity 35%), largest z-score 21%, z-score of the mean 10%, chance 4% | 36%, 26% beyond two days and 35% on turbidity, on another river or plant with as many sensors |
| The same for soil sensors in a forest, marked by hand (about 50 sensors, half the troubles longer than 11 days) | **Passed.** 60% of 907 in the first three, first for 40%, EXP-067. Longer than 2 days 57%, up to 2 hours 61% | version 0.3.0 42%, BARO 42%, largest z-score 36%, z-score of the mean 22%, chance 7% | 60% at another place, and more than 61% up to 2 hours, where the last version gained nothing |
| Which sensor failed, for at most two hours? (four weather stations and small river stations, technicians' marks, about 86 sensors) | **Passed against simple methods.** 71% of 572 in the first three, first for 52%, with version 0.4.0, EXP-071. Suspicious values 42%. A change that was tried got 72%, not clearly better, so it is not used | largest z-score 42%, z-score of the mean 26%, BARO 17%, chance 7% | 71%, and 62% where only one sensor is right, at another place |
| Can it say when its answer can be trusted? (two other rivers and their weather stations, about 110 sensors) | **Failed.** Answers labelled "sure" are right for 77% (24 of 31) and are 6% of 483, EXP-070; 90% and 10% were needed. With a lead of at least 1.5 (a third of the answers) 68%, without 42%. All answers 51% | as many answers with the largest lead of a simple method: z-score of the mean 74%, BARO 58%, largest z-score 45% | 90% on at least 25 answers, at least one in ten, at a place not used yet |
| Which signal did not follow its command? (signals with a few states) | **Passed.** The wrong signal in the first three for 66% of 54 kinds of fault, first for 28%, EXP-057: a real control with simulated sensors and valves | shipped score 25%, z-score 33%, longest rest of a signal 40% | 66% on a machine with real sensors and valves, late sensors better than 43%, and not above 5% of normal stretches with a hint |
| The same for a slow fault under a changing load | 13 of 13 with `channels.operating`, EXP-047 | z-score: 4 of 13; without the setting 6 of 13 | 13 of 13 on another machine, with real wear instead of faults made on purpose |
| Which part failed, when it built up over days or weeks? | **No pass.** 11 of 24 real wind turbine failures with the load allowed for, 12 with the plain mean of the whole event, EXP-051 | z-score: 10 of 24. `pilot rank` on the first day: 1, on the last day: 10 | Right for at least half, and 3 more than `pilot rank` on the last day, on failures not used yet. Best sign, on these used data: 15 of 24 when each sensor is compared with what all the others say, EXP-052 |
| Which part keeps failing, when the trouble comes back for minutes over days? | **No pass.** 9 of 31 problems on 9 real wind turbines (EXP-052); 8 of 19 in the two years after, when all the returns are compared (EXP-053) | `pilot rank` on the same problems: 9 of 31 and 8 of 19 | Right for at least half, and 3 more than `pilot rank`, with samples every minute or faster and the fault named by a repair report |
| How soon is that answer right? | After 2 minutes for 31 of 51 attacks, 1 wrong early answer, EXP-046 | z-score at 2 minutes: 23 of 51, and it does not say when to trust it | More than 31 of 51 within 10 minutes, with at least 97% right and at most 3 of 100 ordinary moments |
| How long does live data take to become a report? | Samples 2 to 5 minutes old on arrival, then 9 to 12 s to the report, 0 of 442,151 samples lost, EXP-048 (two satellites, 40 minutes) | - | The same without a loss over a week, and on a source with a delay of seconds |
| What was it last time? (one satellite's own past events) | Same main cause for 47 of 52 and 226 of 261, EXP-036 | Most common cause: 12 of 52 | The same between machines: 50 of 64 was not enough, EXP-040 |
| Alert by itself, live | **No pass on real machines.** Best sign: the repaired alert on 11 years of ESA Mission 1, 43 of 79 anomalies with 1.1 other alarms a month, EXP-050 | Fixed threshold there: 35 of 79 with 5.2 a month. A tuned one was ahead on most other sets, EXP-031, EXP-034 | At least 40% of the anomalies with at most one other alarm a month, on a satellite not used yet |
| Alarm only when several channels jump together | **No pass.** 5 of 7 real faults within a minute, but 3.7 alarms a week in flight, EXP-049; then 3 other alarms in 11 years, but 12 of 79 anomalies, EXP-050 | The alert above | 40% of the anomalies with at most one other alarm a month |
| Alert on a frozen sensor by itself | **No pass.** 4 of 13 incidents, EXP-043 | A limit set by the team, now in the product | Half of the incidents right, at most 4 unlabelled a year |
| Name the cause of a new kind of fault | **Not possible today.** | - | - |

## When it works, when it does not, and why

| It works when | It fails when | Why |
|---|---|---|
| the start time is known within about a minute (short faults) | the marked start is minutes late | the change is then partly in the past that the event is compared with: 3 minutes late cost 5 of 38 in practice, EXP-041 |
| the fault is sudden | it grows slowly while the load changes | the load moves every channel more than the fault does; naming the load channels fixes it on one engine, EXP-047 |
| a slow build-up is marked where it shows, at its end | the first day of it is marked | nothing much has happened yet on the first day: 1 of 24 right against 10 on the last day, EXP-051 |
| a trouble grows and stays | it comes back for minutes and is gone in between | averages of 10 minutes or of days hide it: before no stop at all did the named part look unusual in 19 of 31 problems, EXP-052 |
| the load is allowed for within hours | the event lasts weeks | wind and weather even out over weeks, so taking them out changes little: 11 against 12 of 24, EXP-051 |
| the history holds many stretches as long as the event | the history is hours or days | a rarity cannot be larger than the past allows: about 1,950 stretches are needed for the 3.29 level. The order can still be right, EXP-047 |
| a channel has moved a little before | it never left its usual range in a short history | the size of a step was then divided by almost nothing, so the unit decided: bytes came before seconds. Repaired, EXP-054 |
| other channels measure nearly the same | the sensor is alone | a value inside the usual range is only wrong compared with something: 86% for 38 lamp temperatures, 62% for tanks and pipes, EXP-062 |
| a sensor that normally moves stands still | a sensor that often rests | standing still is only rare where it is rare: water level 97%, pH with rounded values 7%, EXP-063 |
| the trouble is short and marked as such | it lasts for days and only its first two hours are looked at | fouling and spikes come and go; the first hours may hold nothing: 82% against 29% of real failures in lakes, EXP-064 |
| the failure makes the sensor jump | the value is a little wrong | small errors are lost among 35 healthy sensors: 86% against 34% of real failures, EXP-063 |
| the broken part itself moves | other parts report errors for the first time ever | a counter that was always zero looks extreme, but it shows where the fault is felt: Train Ticket, 47% in the first three against 100% for a z-score, EXP-055 |
| the first move ever is the fault itself ("pump ok" turns off) | the state of a signal does not fit the command, but both of its states are usual | each signal is judged alone; only the machine's own alarm shows it: lathe, 0 of 34 faults, EXP-056. The late-step hint has 20 to 25 of them (practice data), EXP-057 |
| the fault was put there and stands out | the trouble grows by itself and the control reacts | heaters, valves and set points look more unusual than the trouble: a distillation plant, 23% in the first three, 41% without them, EXP-058 |
| one part fails and pulls others along, or a sensor stops at one value | no channel stands out at all | what the other channels explain is taken out; with nothing unusual there is nothing to explain, so the old order stays: mechanical 30% to 88%, EXP-059; stuck sensors 0 to 100%, EXP-060 |
| a step is missing or comes twice | it comes only a little later than usual | the wait has to stand out from the usual spread: one glitch 100%, a late sensor 43%, EXP-057 |
| there is a sample every few seconds | there is one every 5 minutes | nothing can be seen in 2 minutes; the answer then takes as long as a few samples |
| all channels arrive at about the same time | some arrive minutes later | the first report lacks them and is updated: a score just above the level can fall below it again, EXP-048 |
| past stretches come from the same machine | they come from another machine | which sensors a machine has says almost as much as the fault, EXP-040 |
| a fault moves many channels at once and far | it moves few channels or only a little | a high bar for alarms keeps the lost readings and mode changes out, and the small faults with them: 44 of 79 anomalies never went beyond it, EXP-050 |
| a lost reading is left out by the receiver | it arrives as a 0 in several sensors at once | it looks like a jump of all of them: 26 of 32 false alarms in flight, EXP-049 |
| somebody marks the time | it has to notice by itself | healthy machines change too, and most missed faults stay inside the usual range, EXP-034, EXP-037 |

## Rules for a new version

1. Write the pass mark first, from the last column above, and push it before the data are opened.
2. Test on data that no earlier version has seen. Used sets are for practice only: practice figures often come out too high (EXP-053: 47 of 70 in practice, 8 of 19 in the test).
3. Use as the past only what was recorded before the event. If a set makes that impossible, say so and repeat the test with the earlier recordings alone.
4. Run once. Compare with the best result here, with the simple method and with chance, on the same events.
5. A tie or a loss changes nothing in the product. Record it, with the reason if it is known.
6. Update this page in the same pull request.

## Not covered yet

- Any team's own data. Faults that nobody made on purpose, in short events, on a spacecraft.
- Real data as it arrives, with a real event: the delay is measured (EXP-048), the solar flares of 23 to 30 December are being counted. No real fault yet.
- A better order for events longer than a day: today only the first day is looked at, and the report says so. Three attempts failed (EXP-051 to EXP-053).
