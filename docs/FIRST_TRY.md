# First try: test ChronoScope on your own past problems

You give it telemetry and the times of problems you already understand. It names the channels that behaved most unusually at
each of those times, and you compare them with what was really affected. That tells you whether it is any use on **your** machine.

- **Time:** about 30 minutes, most of it finding the times of your past problems.
- **Your data stay on your computer.** Nothing is sent anywhere.
- **What it does not do:** it does not find the cause, and its live alerts are not validated.
- **Cost:** free for universities, public research labs, government teams and personal use, for noncommercial work. A company may try it for up to 31 days
  ([LICENSE](../LICENSE)).

## 1. Install it and practise (5 minutes)

You need [Python](https://www.python.org/downloads/) 3.11 or newer (on Windows tick "Add python.exe to PATH" while installing).
[Install ChronoScope](PILOT_QUICKSTART.md#1-install-5-minutes), then try it on an invented satellite and follow the two steps it prints:

```
chronoscope pilot start --example
```

## 2. Get your two files ready

**Telemetry**, as CSV, Parquet or Excel: one file, or a folder (folders inside it count too). One column per channel, or one row per sample
with a name and a value. It needs a line with column names, and the time in one column. At least 5 days before the first problem; months are better.
In a folder with files of several kinds the largest kind is read, and the files that were left out are named. Give one machine at a time.

**Past problems**, as a CSV file named `problems.csv`, for example:

```
id,start,end
wheel stop,2026-03-01 12:05,2026-03-01 14:00
heater,2026-04-11 03:20,2026-04-11 05:00
```

- Take **all** problems of the time your telemetry covers, not only the clear ones. Ten or more, if you have them: fewer prove nothing.
- Write the year first. `end` may be empty. If a problem grew over days, give its last day.
- **Leave out which channels were affected.** You fill that in after ChronoScope has answered, so that the test is fair.

## 3. Run it

```
chronoscope pilot start telemetry.csv --problems problems.csv
```

If your times are not in UTC and do not say their zone, add for example `--timezone Europe/Paris`. It counts for both files.

It first shows how it reads your file:

```
  time      column 'Time': '01/02/2026 00:00' is read as 01 February 2026, 00:00:00 UTC. It has no time zone, so UTC is assumed
  layout    one column per channel. 6 channels: Batt V, Batt T, I panel, Gyro, Radio T, Mode
```

**Check the time line.** A wrong day or zone spoils the whole test. When a file can be read in two ways it stops and names the option that settles it.
If the file has only the machine's own clock, a number that counts up, it asks what the number counts and when it was zero.
Then it imports the data (about a minute for every 300 MB) and ranks every problem once. Do not look at the answers yet.

## 4. Say what was really affected, and compare

Open `form.csv` in the folder it names and fill the last column, `channels`. Write several as `a; b; c`. The exact names are in `channels.csv` beside it. Leave a cell
empty if nobody knows. Then run the `pilot score` line that was printed, and open `result.html`.

| You see | It means |
|---|---|
| ChronoScope 8 of 10 | For 8 of 10 problems an affected channel was among the first three |
| z-score 5 of 10 | What a very simple method gets on the same data. If it does as well, you do not need ChronoScope for this |
| luck about 2.1 | What guessing would get |

A bad result is a result. We would like to hear about it as much as about a good one: chronoscope.ai@gmail.com. Send numbers only, no telemetry.

## If you get stuck

Most messages name the option to add. These need more:

| Message | What to do |
|---|---|
| no column has dates, but 'OBT' counts up | You see this in a script, where it cannot ask. The file has the machine's own clock. Add `--time-column OBT --epoch 2023-12-01T00:00:00Z` with the moment it was zero. Don't know it? Write `--time-format unix_s` instead of `--epoch ...`: the dates then start in 1970, which does no harm. `problems.csv` may use the same counts |
| files were left out | They have other columns. If you wanted those, put them in a folder of their own |
| another separator | Put the files that are written the same way in a folder of their own |
| from two machines | Two files have the same columns and times, but other values. Give the folder or file of one machine |
| some times are dates and others are text | Excel may have swapped day and month. Export the data again as CSV, and don't open it in Excel before |
| samples are dated years away from all others | Often a clock that was not set yet. They are not used, and nothing has to be done |
| most times are there more than once | One row per sample: `--channel-column "NAME" --value-column "NAME"` |
| problems are outside the telemetry | A date or the time zone is wrong, or there are no data for that time: take the line out |
| NOT ENOUGH HISTORY | It needs about 5 days before a problem |
| exists. A fair test is run once | To start over, delete the folder it made, and say in your result that it was a second run |

It wrote what it understood to `mapping.yaml` in its folder. To change something there, for example a mode that is stored as 0, 1, 2, edit it, delete the `store` folder
beside it and run the same line again **before** you use `--problems`.

## If it was useful

- A report on one moment, with charts: `chronoscope pilot report --store FOLDER/store --time 2026-03-01T12:05:00Z`. The time is in UTC; for local time write the zone, `2026-03-01T13:05:00+01:00`.
- Live mode, databases, ground systems, messages: [PILOT_QUICKSTART.md](PILOT_QUICKSTART.md). Day and night: [OPERATIONS.md](OPERATIONS.md).
- What was tested, failures included: [SCOREBOARD.md](SCOREBOARD.md).
