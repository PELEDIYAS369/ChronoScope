# Recorded solar wind

NOAA's real-time solar wind as measured by SOLAR1, ACE and IMAP, one row per spacecraft, instrument and minute, one file per UTC day.
Written by `scripts/solar_wind_feed.py` on the main branch. Source: https://services.swpc.noaa.gov/json/rtsw/ (public, U.S. government work).

- Quick-look values. NOAA may correct them; the last value seen is kept.
- `quality` is NOAA's `overall_quality`; 0 is good. `active` marks the spacecraft that NOAA uses at the time.
- Nothing was recorded from 2026-12-24 02:41 to 2026-12-25 04:46 UTC.
