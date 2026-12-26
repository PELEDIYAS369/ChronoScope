# Space and spacecraft data in one language (experimental)

Turn different files into one plain-text record, then ask questions about it. Everything runs on your own computer.

```
pip install ".[pictures]"
python -m src.chronoscope.universal convert sat.yaml sky.fits kp.json --out all.rec
python -m src.chronoscope.universal ask all.rec "Which channels should I check first for the battery fault?"
```

Words in pictures and videos need the free program [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html); videos also need [ffmpeg](https://ffmpeg.org/download.html).

| Input | What is taken from it |
|---|---|
| Spacecraft hardware data: a [mapping file](PILOT_QUICKSTART.md) of the pilot kit (`sat.yaml`) | Every channel, every known problem with its cause and fix as the team wrote them, and the three channels that `pilot rank` puts first for it |
| Problem records of ESA's Anomalies Dataset (a folder with `labels.csv` and `anomaly_types.csv`) | Every anomaly and rare event |
| Space weather: NOAA's [Kp file](https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json) and [flare file](https://services.swpc.noaa.gov/json/goes/primary/xray-flares-7-day.json) | Geomagnetic storms and solar flares |
| Screenshot or photo of a page (PNG, JPEG, TIFF and others) | Every line of words, its place, and the chance that it was read without a mistake |
| Photo of the sky (FITS, or `--look-for objects`) | Every bright object, its place and brightness, and the chance that it is real. Works in tiles; tried up to 123 million pixels |
| Video | Every new scene and the words in it, with the second |
| Table (CSV, Parquet) | For every column: smallest, largest, mean, first, last, and when |
| Wind turbine status log (Greenbyte export) | Every problem, work on site and other stop |
| Plain text | Every line |

The language itself is described at the top of [`language.py`](../src/chronoscope/universal/language.py). It is meant to be read and written by people too: a problem and its cause can be added by hand.

```
event  P01 "Pump stuck" role=problem from=2026-03-01T08:00:00Z to=2026-03-01T09:30:00Z
cause  P01 "worn seal" from=2026-03-01T08:00:00Z by="site team"
```

## What happens next

For machines with a record of problems, `ask all.rec "Will the stuck pump at P01 come back?"` gives the chance within 1, 7 and 30 days, how often it held with and without work on site, which other problems followed, and causes that somebody wrote down.
With fewer than 10 earlier cases of the problem it says "not known".

A chance of 50% means: of all the times it says 50%, about half come true. It never says 100%: no history can promise that. On the problem records of two ESA missions the chances were 3 to 5 points off on average, and no large class more than 10
([EXPERIMENTS.md](EXPERIMENTS.md), EXP-069). Most of those events were ESA's "rare events"; for true failures there were too few cases to say.

## What it cannot do

- Say what a photo shows, or tell a star from a galaxy or a bright knot of gas.
- Understand a question that uses other words than the record. It then says "not known".
- Find a cause, or prove that a repair helped. It counts what happened.
