# Which channels did the anomaly affect? Testing ChronoScope on real ESA spacecraft telemetry

*By Utsav · December 2026*

Given the time of an anomaly, ChronoScope put an affected channel in its top 3 for 51 of 55 ESA Mission 1
anomalies it was never tuned on. ESA's GlobalSTD baseline managed 32, and chance 18.9. This post explains how
that test was set up so it could fail, what else was tested, and what did fail.

## Results at a glance

| Test | Result | Verdict |
|---|---|---|
| ESA Mission 1: 55 anomalies never tuned on (EXP-012) | An affected channel in the top 3 for 51; GlobalSTD 32; chance 18.9 | Pass |
| The same 55 anomalies, with only 60 days of history each (EXP-024) | 52 of 55 | Software check, not a new score |
| ESA Mission 2: 6 anomalies, same frozen method (EXP-013) | 5 of 6; GlobalSTD 1 | Pass, on a small sample |
| ESA Mission 3: status channels turned into 0/1 (EXP-016) | 4 of 4; GlobalSTD also 4 of 4 | Fail: a tie |
| Does the most similar past event have the same main cause? Two ESA missions (EXP-036) | Mission 1: 47 of 52 anomalies, most common cause 12; close matches right 95% and 87% | Pass; weak on rare causes |
| Automatic detection, with no event time given (EXP-015) | F0.5 0.707, against 0.700 for a tuned threshold | Fail |
| Alerts on top of a limit alarm, on fresh Mission 3 data (EXP-025) | Both found all 32 events | Fail: a tie |
| Live alerts, on NASA's SMAP (EXP-031), a simulated system (EXP-032) and 28 real servers (EXP-033) | Passed on the simulated system only | Fail, pass, fail |
| A simpler live alert on a helicopter testbed, power stations and servers (EXP-034) | No false alerts, but found 106 of 333 faults; below a tuned threshold | Fail |
| A live alert on how channels move together, on a water-pump testbed (EXP-035) | Alerted almost all the time with a short past; far below a threshold | Fail |
| A live alert for slow faults, on real wind turbines (EXP-037) | Found half of the failures, with false alarms on 4 in 10 healthy recordings; no better than a threshold | Fail |
| The live alert as shipped, on 58 real heating stations (EXP-039) | Found 10 of 26 faults, but about 7 would be expected by chance with such short histories | Not proven: passed its written rule, failed a fairer comparison |
| Does the most similar fault on *another* machine have the same kind? Real oil wells (EXP-040) | 81% right, against 65% for a guess from which sensors a well has | Fail, narrowly |
| Ranking channels in faults lasting minutes, outside spacecraft: a simulated system (EXP-032) and servers (EXP-033) | Worse than a plain z-score on both | Fail |
| The same with a finer score, on a real test plant with staged attacks: first channel (EXP-041), then first three (EXP-042) | 30 of 50, then 54 of 58; z-score 23 and 23 | Fail, pass |
| How soon that answer is right, newer attacks on the same plant (EXP-046) | 32 of 51 answered after 2 minutes, 31 of them right; first answers 41 of 51, 42 after 30 minutes | Pass |
| Slow faults on a real ship engine, as shipped, then with the load allowed for (EXP-047) | 6 of 13, then 13 of 13; z-score 4 | Fail, pass |
| Which part failed, over days or weeks, on 24 real wind turbine failures (EXP-051) | 11 with the load allowed for, 12 with a plain mean; the shipped ranking 1 on the first day, 10 on the last | Fail, narrowly |
| Which part kept failing, over days, in 31 problems on 9 real wind turbines (EXP-052) | 9 when each sensor is compared with all the others, 9 with the shipped ranking on the last day; about 6 expected on healthy stretches | Fail |
| The same with all the returns compared, 19 problems in the two years after (EXP-053) | 8, the shipped ranking 8; it was 47 of 70 against 20 in practice | Fail |
| Which service failed, with 6 to 12 minutes of history, 430 faults put into two running computer systems (EXP-054): is a repaired score better than the shipped one, then: is it good enough to offer? | 88% against 57%; a z-score gets 93% | Pass, fail |
| The same for 90 mistakes in the program code, with channels that never moved before held back (EXP-055) | Right service first for 69%, shipped 53%, z-score 78% | Fail, narrowly |
| A first move ever counts as rare and nothing more: two newer computer systems and a real lathe's control (EXP-056) | 82% in the first three as shipped; lathe 42 of 100 instead of 49. Shipped score with a day of history: 78%, z-score 66%, BARO 71% | Fail, not used |
| Which signal did not follow its command? A part-marking station with a real control, simulated sensors and valves, 54 kinds of fault (EXP-057) | The step that should have come and did not: wrong signal in the first three for 66%, the shipped score 25%, simple rules 33% and 40% | Pass |
| Natural troubles in a real distillation plant: is the place that its experts named among the first three? 26 troubles at 22 places (EXP-058) | 23%, 60% were needed; no better than at ordinary moments (25%). Largest z-score 47% | Fail |
| The part that failed, or one that only reacts to it? 198 natural troubles of real drones (EXP-059) | The system that failed in the first three for 64%, the version before 52%, simple methods 28 to 41%, chance 41% | Pass |
| The same after a repair for GPS troubles, 60 sensor failures of a simulated drone (EXP-060) | GPS 10 of 10 as before; all six sensors 80%, the version before 25%, z-score 55%, chance 23% | Pass |
| A sensor that is wrong but steady, 776 faults put into a greenhouse for space missions (EXP-062) | 73% in the first three, the version before 70%, simple methods 10 to 25% | Pass, a small gain |
| A sensor that stands still, put into river data; then 201 real sensor failures there (EXP-063) | 75%, the version before 17%; then 57%, 64% were needed | Pass, fail |
| Real sensor failures outside spacecraft: three lakes (EXP-064), a river (EXP-065), a forest (EXP-067), weather stations (EXP-071) | First three for 64%, 52%, 60% and 71%; the best simple method 48%, 28%, 42% and 42% | Pass |
| The river of EXP-065 two years later, longer troubles, about 82 sensors (EXP-066) | 36%, 52% were needed; the version before 28% | Fail |
| Saying which answers are sure (EXP-070) | 77% of the "sure" ones right, 90% were needed | Fail, no answer is called sure |
| Readings that only looked odd to a researcher, six weather towers (EXP-072) | 51%, the version before 45%, simple methods at most 7% | Pass |
| Delay on two real satellites followed live for 40 minutes, 114 channels (EXP-048, first part) | Samples 2 to 5 minutes old on arrival, reports 9 to 12 s after their data, none of 442,151 samples lost | Pass |
| 48 real solar flares on the same satellites in the week after (EXP-048, second part) | An X-ray channel in the first three for 18 of 48; z-score 23, luck about 5. The order in use since 24 December: 26, measured afterwards | Fail |
| A live alarm when several channels jump together: EIRSAT-1 (EXP-049), then 11 years of ESA Mission 1 (EXP-050) | 5 of 7 real faults, but 3.7 alarms a week in flight; then 3 false alarms in 11 years, but 12 of 79 anomalies | Fail, fail |
| Automatic alert for a frozen channel: ESA Mission 2, then a metro compressor (EXP-043) | 4 of 13 incidents matched an ESA label, half were needed; 41% of invented freezes announced | Fail, fail |
| A live alert learned from technicians' marks, on a river (EXP-073) | 11.0% of 1,114 troubles, today's alert 4.2%, a simple limit 6.6% with fewer wrong messages | Fail on one of three marks |
| Live alerts for a whole spacecraft: TESS and K2 (EXP-074), Suzaku (EXP-075), NICER (EXP-076), RXTE (EXP-077), INTEGRAL (EXP-078), Hubble (EXP-079) | 8 of 35, 21 of 76, 15 of 69, 17 of 44, 112 of 156 and 39 of 476 troubles found; 40% with at most one wrong message a month was needed | Fail, all six; INTEGRAL with 2.06 wrong messages a month, Hubble with 0.82 but too few found |
| Do geomagnetic storms make CubeSats reset more? 8 CubeSats (EXP-011) | Rate ratio 0.96 (95% CI 0.83 to 1.11) | No detectable effect |
| Which channel moved first, as a guide to the affected one (EXP-008, EXP-010) | No better than chance | Fail |

Every number here comes from the project's experiment log,
[docs/EXPERIMENTS.md](https://github.com/PELEDIYAS369/ChronoScope/blob/main/docs/EXPERIMENTS.md). Each entry
there has its plan, its frozen settings and its raw counts.

## The question

When an alarm fires on a satellite, an operator first wants to know which of dozens of housekeeping channels
are involved. ChronoScope answers that one question. Given the time window of an anomaly, it ranks every channel
by how unusual it looks against its own history, and shows the evidence for each.

A test counts a hit when at least one channel that the engineers labelled as affected is in the top 3. The
event time is given, as an alarm would give it in operations. So this is triage, not detection. An affected
channel is also not a cause: the labels mark which channels look wrong, not why.

## The data

The ESA Anomalies Dataset (ESA-AD) holds real telemetry from three ESA missions, with anomalies annotated by
engineers ([Kotowski et al., 2026](https://data.mlr.press/assets/pdf/v03-23.pdf)). ESA anonymised the channel
names and timelines on purpose, so that methods cannot "expect anomalies in specific times, e.g. during
increased solar activity".

Mission 1 has 76 channels, 58 of them marked as targets, over about 14 years. I used the split from ESA's
benchmark (ESA-ADB): the first 84 months for development and the rest for the test. The test half holds 55
anomalies and 36 rare nominal events (unusual but expected).

## How the test was set up so it could fail

1. The plan, the pass bar and the baselines were committed to the repository before any code ran on the test
   half.
2. All development used the first seven years only. The method was frozen in a recorded commit, then run once
   on the test half.
3. The pass bar had two parts. The method had to beat chance with a one-sided exact p below 0.01, and beat
   GlobalSTD with a paired bootstrap 95% confidence interval above zero.

The main baselines:

- **Chance**, computed exactly for each event.
- **GlobalSTD**, the simple baseline in ESA's benchmark: each channel's mean and standard deviation from
  training data, then its largest z-score in the window.
- **Usual suspects**, which ranks channels by how often past anomalies labelled them, without reading any
  telemetry. I added it before the run, because this mission's faults repeat.

## The method

The method is deliberately simple. For each channel, on 5-minute bins, it measures two things:

- **Jump:** the largest distance of a sample from the median of the previous 2 hours.
- **Excursion:** how far a sample lies outside the previous 3 days' range, relative to that range.

Each measure's largest value in the event window is compared with 1,500 random normal windows of at least the
same length, from the same channel's development years. A rarity is minus log10 of the share of those windows
that reach the value. The score adds the two rarities, and channels are ranked by score. It uses no other channels, no telecommands and no deep learning.

My first attempt shows why the comparison with years of normal data matters. It asked which channel moved
first, judged against a few hours of that channel's own past. Once all 76 channels competed, it picked a
labelled channel no more often than chance: 37 of 196 events, against about 38.5 expected (EXP-008). A
calibrated retry failed too (EXP-010). Ordinary operations, such as mode changes, eclipses and daily cycles,
looked like deviations, and two near-constant channels "won" 85 of the 196 events. Comparing each channel with years of its own normal
behaviour addresses both problems.

## Results on Mission 1

| 55 test anomalies | Top 3 | Top 1 | Mean reciprocal rank | Top 3 on the 23 events with ≤ 3 labelled channels |
|---|---|---|---|---|
| ChronoScope | 51 | 50 | 0.92 | 19 |
| GlobalSTD | 32 | 32 | 0.62 | 4 |
| Usual suspects (no telemetry) | 25 | 24 | 0.57 | 21 |
| Chance (expected) | 18.9 | 9.3 | – | – |

Both parts of the pass bar held. Against chance, p = 9e-24. Against GlobalSTD, the top-3 rate was 34.5
percentage points higher (95% CI +21.8 to +47.3). On the development years the same method had scored 62 of 63;
the test gave 51 of 55.

What the table does not say:

- **Faults repeat on this mission.** On the 23 anomalies with three or fewer labelled channels, usual suspects
  did slightly better: 21 against 19. ChronoScope's edge is that it needs no fault history, and it ranks the
  right channel first far more often (50 against 24).
- **The 55 are not independent.** 21 of them label the same three channels, and 15 more a block of channels 41
  to 52. So the p-value and the interval are somewhat too optimistic.
- **Flags are weaker than rankings.** Asked for a set of flagged channels, it named few wrong ones (11) but
  missed nearly half of the labelled ones (244 missed, 293 found). 10 of 60 quiet windows had at least one flag.
- **One correction.** After the run I noticed that ESA's GlobalSTD takes its statistics from normal data only,
  while mine used all development data. Rerun ESA's way, GlobalSTD still found 32 of 55 anomalies, so the
  verdict stands. On the secondary rare-event test, though, ChronoScope's lead shrank to 11 points (95% CI +3 to
  +22).

## Two more spacecraft

**Mission 2 (EXP-013).** The frozen method ran once on a second spacecraft with 47 target channels, with nothing
tuned. It put an affected channel in the top 3 for 5 of 6 test anomalies, against 1 for GlobalSTD, 1 for usual
suspects and 1.4 by chance (p = 0.0003). Six events cannot say how well the method carries over. It ranked the
right channel first in only 2 of the 6, and its flags were poor (F0.5 0.19).

**Mission 3 (EXP-014, EXP-016).** Its 24 target channels hold status words, not numbers, so the method could not
run as planned: no verdict. In a new test, each state became a 0/1 series. ChronoScope found an affected channel
in all 4 test anomalies, and so did GlobalSTD. By the plan's rule that is a fail, reported as "could not
separate them". On 0/1 data, a channel that rarely flips, flips, and a simple threshold sees that too. So this
shows the method can handle status channels, not that it is better.

## Running it the way an operator would

EXP-012 called the research code directly. EXP-024 ran the same events through the pilot kit an operator would
use: telemetry files went through `chronoscope pilot ingest` to `chronoscope pilot rank`. Each event got only 60
days of history before it, as a new team might have.

- Mission 1: 52 of 55 (51 with all history in EXP-012). Mission 2: 4 of 6 (5 in EXP-013). About 3 seconds per
  event on Mission 1.
- The alarm-to-answer loop ran on 6 real events. Every answer arrived signed, with the same top 3, 1.9 to 7.2
  seconds after the round started.
- These are the same events as before, so this checks the software, not the accuracy.
- The run also exposed a silent data problem. In a public CCSDS test file, 1,231,911 of 1,282,502 decoded values
  shared a 1-second timestamp with another value of the same channel. Only the last was kept, without a word.
  `pilot ingest` now warns when that happens.

The kit reads CSV, Excel, Parquet, InfluxDB, Yamcs, raw CCSDS packets with a team's own XTCE file,
PostgreSQL/TimescaleDB, Kafka and MQTT. In CI, the readers are tested against real InfluxDB (1.8, 2.7 and 3), Yamcs,
TimescaleDB, Kafka and Mosquitto servers, and the CCSDS reader matched an independent decoder on NASA packets.
None has run on a team's own system yet.

## What failed

- **Which channel moved first** (EXP-008, EXP-010): no better than chance, as described above.
- **Automatic detection** (EXP-015): without the event time, ChronoScope tied a tuned GlobalSTD threshold, with
  F0.5 0.707 against 0.700 (95% CI of the difference −0.120 to +0.146). It kept false alarms to 0.21 a month and
  found 34 of 55 anomalies. But the tuned threshold scored better on anomalies alone, and it beat ChronoScope on
  Mission 2.
- **Alerts on top of a limit alarm** (EXP-025): on development data, the combined feed found 35 of 53 Mission 1
  anomalies, against 17 for the limit alarm alone. That was measured on the data it was tuned on. On fresh
  Mission 3 data both found all 32 events, so the gain is not confirmed. All three missions are now used up for detection tests.

## Passed, with a catch

- **Command hint** (EXP-017): "was an unusual telecommand sent just before?" separated rare events from anomalies
  with balanced accuracy 0.912 on Mission 1's test years. On Mission 2 it depends on knowing past events: the fair
  number is 0.794, on only 6 anomalies, and without the list of past events it falls to 0.567. It is
  co-occurrence, so reports show it as a hint, never as a cause.
- **One-channel detection on OPS-SAT** (EXP-018): on segments from ESA's OPS-SAT CubeSat, AUC-PR 0.890 (95% CI
  0.843 to 0.931) cleared the planned bar of 0.779. But ChronoScope learned from segments known to be normal, and
  the method behind the bar did not. Trained on the unsorted segments, ChronoScope drops to 0.541. The
  like-for-like number in the benchmark paper is 0.762
  ([Ruszczak et al., 2025](https://doi.org/10.1038/s41597-025-05035-3)).

## A null result: storms and CubeSat resets

ChronoScope began as a space-weather project: a ten-year corpus of DSCOVR solar-wind data (271.4 million
magnetometer rows) with geomagnetic labels. The obvious next question was whether storms explain satellite
trouble. ESA-AD cannot answer it, because its dates are hidden. So I turned to SatNOGS, a worldwide network of
amateur ground stations whose decoded CubeSat telemetry keeps real dates.

The plan was fixed before the storm results were computed. Eight low-Earth-orbit CubeSats were chosen, each
with a decodable reset counter or uptime clock and frames covering 2023 to 2025. Their reset rates in storm hours (Kp ≥ 5) were compared with quiet hours,
within each satellite and month.

There was no detectable effect. The eight satellites had 212 resets in 10,596 storm hours, against 219.0
expected. The pooled rate ratio was 0.96 (95% CI 0.83 to 1.11), which rules out an increase larger than about
11% at Kp ≥ 5. That bound is optimistic: a stricter, unplanned check with far fewer resets allows up to 1.6
times. GRBAlpha's radio did not reset once during the May 2024 Gannon superstorm (EXP-009).

One lesson is worth passing on. Across all satellites the crude ratio was 1.18 (95% CI 1.02 to 1.36), which
looks like a storm effect. It disappears within each satellite and month: satellites that reset often contribute
more of their hours in stormy years.

The limits: many resets are timer reboots, and extreme storms are too rare to test. Kp measures geomagnetic
activity, not radiation dose. Frames are missing while a satellite is off, so a storm that silences one is not
counted.

## What this does not show

- **The cause of any anomaly.** ESA's labels say which channels look wrong, not why.
- **Detection you can rely on in a live stream** (EXP-015, EXP-025, EXP-031 to EXP-039, EXP-049, EXP-050, EXP-073 to EXP-079).
- **Results on any team's own data.** No satellite team has run ChronoScope on its own archive yet.
- **Breadth.** Most of the evidence comes from one mission. Mission 2 adds 6 anomalies, and Mission 3 is a tie.

## How it was built

Every test follows the same steps: write the plan and the pass bar, commit them, develop on early data only,
freeze, run once, and report everything. The decision and experiment logs
([docs/DECISIONS.md](https://github.com/PELEDIYAS369/ChronoScope/blob/main/docs/DECISIONS.md) and
[docs/EXPERIMENTS.md](https://github.com/PELEDIYAS369/ChronoScope/blob/main/docs/EXPERIMENTS.md)) keep the
failures next to the passes. Corrections found later are added with a date, not written over.

The same habit caught problems early. A data parser had every column after the timestamp wrong, and was fixed
before any corpus was built on it (DEC-005). A whole-corpus check found 647 corrupt plasma rows that had passed
the source's own quality flags (EXP-002).

## What's next, and how you can help

The decisive test is a team's own labelled archive with numeric channels, which no public dataset can replace.
If you operate a satellite, send telemetry from around one past anomaly you already understand. Include as much
history before it as you can, and the time it happened, but not its cause. You get the ranked channels with the
evidence, and you judge whether it found the right ones. It is free, with no obligation; the
[README](https://github.com/PELEDIYAS369/ChronoScope#free-pilot-for-satellite-teams) has the details.

Criticism of the method is just as welcome: chronoscope.ai@gmail.com.

ChronoScope is source-available, not open source: PolyForm Noncommercial 1.0.0, or PolyForm Free Trial 1.0.0
for companies ([LICENSE](https://github.com/PELEDIYAS369/ChronoScope/blob/main/LICENSE)).

## Check it yourself

- Every number above, with its plan, freeze record and counts:
  [docs/EXPERIMENTS.md](https://github.com/PELEDIYAS369/ChronoScope/blob/main/docs/EXPERIMENTS.md)
  (EXP-008 to EXP-079).
- The frozen ranking method:
  [src/chronoscope/spacecraft/root_channel.py](https://github.com/PELEDIYAS369/ChronoScope/blob/main/src/chronoscope/spacecraft/root_channel.py).
- The pilot-kit run on real ESA data, in GitHub Actions:
  [scripts/real_esa_pilot.py](https://github.com/PELEDIYAS369/ChronoScope/blob/main/scripts/real_esa_pilot.py)
  and [.github/workflows/real-data.yml](https://github.com/PELEDIYAS369/ChronoScope/blob/main/.github/workflows/real-data.yml).

## Sources

- **ESA-AD:** Kotowski et al., "European Space Agency Dataset and Benchmark for Real-World Anomaly Detection in
  Spacecraft Time Series", *Journal of Data-centric Machine Learning Research*, 2026
  ([paper](https://data.mlr.press/assets/pdf/v03-23.pdf)). Data:
  [doi:10.5281/zenodo.12528695](https://doi.org/10.5281/zenodo.12528695), CC BY 3.0 IGO.
- **OPSSAT-AD:** Ruszczak et al., "The OPS-SAT benchmark for detecting anomalies in satellite telemetry",
  *Scientific Data* 12, 710 (2025), [doi:10.1038/s41597-025-05035-3](https://doi.org/10.1038/s41597-025-05035-3).
  Data: [doi:10.5281/zenodo.12588359](https://doi.org/10.5281/zenodo.12588359), CC BY 4.0.
- **CubeSat telemetry:** [SatNOGS DB](https://db.satnogs.org/about) (Libre Space Foundation), CC BY-SA 4.0.
- **Kp index:** Matzka, J., Stolle, C., Yamazaki, Y., Bronkalla, O. and Morschhauser, A. (2021), "The geomagnetic
  Kp index and derived indices of geomagnetic activity", *Space Weather*,
  [doi:10.1029/2020SW002641](https://doi.org/10.1029/2020SW002641). Data: GFZ Data Services,
  [doi:10.5880/Kp.0001](https://doi.org/10.5880/Kp.0001).
- **Solar wind:** NOAA DSCOVR magnetometer data, from NASA's [CDAWeb](https://cdaweb.gsfc.nasa.gov/).
