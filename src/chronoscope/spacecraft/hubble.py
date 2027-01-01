"""Hubble Space Telescope, September 2010 to November 2015, as test data of EXP-079: what its control team wrote down, and its telemetry. Not used
by the product.

Sources: the daily reports of the flight operations team, numbers 5189 to 7059 (www.stsci.edu/public/hst_status), and two small files of every single
exposure in the public archive (bucket stpubdata, hst/public): "spt", the telemetry of the instrument (temperatures, voltages, states, error marks)
at the exposure, and "jif", how steadily the telescope pointed. Telemetry therefore comes only when something is observed.
"""

from __future__ import annotations

import re
import zlib
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from src.chronoscope.spacecraft import integral, rxte

BUCKET = "https://stpubdata.s3.amazonaws.com/"
ZERO = pd.Timestamp("2010-01-01").timestamp()
SPAN = ("2010-07-15", "2015-11-10")  # ten weeks before the first report, so that judging starts with the reports
PROGRAMS = re.compile(r"/([ijlo](b|c|d0)\w+)/$")
DAYS = 3  # one file holds three days, all instruments

# What the reports call an anomaly ("HSTAR") or a suspend, a lock-up or a safe mode, in UT, by when it happened. Without an end in the report a day, and only
# the day known, the whole day. Troubles with the guide stars, by which the telescope holds still, are nearly all of the list: each lasts one orbit,
# and those within six hours are one. Problems of the ground computers and lost files are left out.
TROUBLES = """
2010-05-27 17:09|2010-05-27 18:45|guide star, found late
2010-09-18 01:32|2010-09-18 03:08|guide star, several attempts
2010-09-20 18:48|2010-09-20 20:24|guide star, several attempts
2010-09-22 13:58|2010-09-22 15:39|guide star, several attempts; found late
2010-09-23 15:18|2010-09-23 16:54|guide star, several attempts
2010-09-24 21:54|2010-09-24 23:30|guide star, several attempts
2010-09-27 15:09|2010-09-27 16:45|guide star, several attempts
2010-09-29 01:25|2010-09-29 03:01|guide star, not found
2010-09-29 21:35|2010-09-29 23:11|guide star, several attempts
2010-09-30 11:51|2010-09-30 21:03|camera ACS suspended
2010-09-30 16:44|2010-09-30 18:20|guide star, only one star held
2010-10-04 01:43|2010-10-04 19:10|science data output failed after a program change
2010-10-04 18:04|2010-10-04 19:40|guide star, only one star held
2010-10-05 14:55|2010-10-05 16:31|guide star, only one star held
2010-10-06 15:10|2010-10-06 16:46|guide star, only one star held
2010-10-09 08:49|2010-10-09 12:55|guide star, only one star held; not found
2010-10-10 10:16|2010-10-10 16:56|guide star, not found
2010-10-12 06:52|2010-10-12 08:28|guide star, only one star held
2010-10-13 11:33|2010-10-13 17:53|guide star, found late
2010-10-14 00:16|2010-10-14 04:27|guide star, several attempts
2010-10-14 08:13|2010-10-14 09:49|guide star, star lost
2010-10-14 14:38|2010-10-14 16:14|guide star, found late
2010-10-15 07:42|2010-10-15 09:18|guide star, not found
2010-10-16 08:13|2010-10-16 13:01|guide star, found late
2010-10-17 00:49|2010-10-17 02:25|guide star, only one star held
2010-10-17 13:00|2010-10-17 14:36|guide star, found late
2010-10-19 16:04|2010-10-19 17:40|guide star, found late
2010-10-20 06:27|2010-10-20 08:03|guide star, found late
2010-10-23 14:23|2010-10-23 15:59|guide star, several attempts
2010-10-24 21:19|2010-10-24 22:55|guide star, several attempts
2010-10-25 03:56|2010-10-25 05:32|guide star, star lost
2010-10-25 22:51|2010-10-26 00:27|guide star, not found
2010-10-27 02:28|2010-10-27 06:34|guide star, several attempts; not found
2010-10-27 11:19|2010-10-27 12:55|guide star, not found
2010-10-28 05:46|2010-10-28 07:22|guide star, several attempts
2010-10-28 18:10|2010-10-28 19:46|guide star, star lost
2010-11-04 06:10|2010-11-04 07:46|guide star, only one star held
2010-11-04 20:53|2010-11-04 22:29|guide star, star lost
2010-11-06 21:05|2010-11-06 22:41|guide star, star lost
2010-11-13 20:17|2010-11-13 21:53|guide star, several attempts
2010-11-17 12:45|2010-11-17 14:21|guide star, only one star held
2010-11-21 00:31|2010-11-21 02:07|guide star, several attempts
2010-11-28 00:17|2010-11-28 02:21|guide star, not found
2010-11-29 05:30|2010-11-29 07:06|guide star, only one star held
2010-11-29 23:16|2010-11-30 00:52|guide star, only one star held
2010-12-02 12:10|2010-12-02 13:46|guide star, several attempts
2010-12-07 18:52|2010-12-08 00:44|guide star, only one star held; not found
2010-12-12 14:31|2010-12-12 16:07|guide star, several attempts
2010-12-12 16:15|2010-12-13 16:15|spectrograph STIS, lamp came on late
2010-12-15 01:30|2010-12-15 03:06|guide star, only one star held
2010-12-17 22:47|2010-12-18 02:40|guide star, not found; star lost; several attempts
2010-12-19 08:10|2010-12-19 09:46|guide star, only one star held
2010-12-20 03:31|2010-12-20 05:07|guide star, several attempts
2010-12-28 00:35|2010-12-28 02:11|guide star, only one star held
2010-12-28 22:16|2010-12-28 23:52|guide star, not found
2010-12-30 12:05|2010-12-30 13:41|guide star, several attempts
2011-01-01 01:47|2011-01-01 03:23|guide star, star lost
2011-01-01 20:18|2011-01-01 21:54|guide star, several attempts
2011-01-04 18:31|2011-01-04 20:07|guide star, several attempts
2011-01-06 19:58|2011-01-06 21:34|guide star, only one star held
2011-01-09 16:35|2011-01-09 18:11|guide star, several attempts
2011-01-11 16:26|2011-01-11 18:02|guide star, several attempts
2011-01-12 03:48|2011-01-12 05:24|guide star, star lost
2011-01-13 14:44|2011-01-13 18:11|guide star, several attempts; only one star held
2011-01-19 13:30|2011-01-19 18:34|guide star, several attempts; not found
2011-01-19 23:34|2011-01-20 23:34|spectrograph COS, target not found
2011-01-20 01:01|2011-01-20 08:28|guide star, not found
2011-01-20 23:26|2011-01-21 01:02|guide star, not found
2011-01-22 01:31|2011-01-22 07:43|guide star, not found; only one star held
2011-01-24 04:31|2011-01-24 07:59|guide star, not found
2011-01-24 19:51|2011-01-24 21:27|guide star, several attempts
2011-01-26 15:53|2011-01-26 17:29|guide star, several attempts
2011-01-27 05:49|2011-01-27 07:25|guide star, star lost
2011-01-28 02:51|2011-01-28 04:27|guide star, several attempts
2011-01-28 19:40|2011-01-29 02:19|guide star, several attempts
2011-01-31 02:18|2011-01-31 03:54|guide star, several attempts
2011-01-31 16:24|2011-01-31 21:13|guide star, several attempts; not found
2011-01-31 23:00|2011-02-01 00:36|guide star, only one star held
2011-02-01 06:04|2011-02-01 07:41|guide star, several attempts; not found
2011-02-02 21:41|2011-02-02 23:17|guide star, not found
2011-02-03 14:36|2011-02-03 20:59|guide star, not found
2011-02-06 07:13|2011-02-06 14:05|guide star, several attempts
2011-02-06 13:58|2011-02-06 15:34|guide star, several attempts
2011-02-07 02:53|2011-02-07 04:29|guide star, only one star held
2011-02-08 02:20|2011-02-08 03:56|guide star, only one star held
2011-02-09 01:47|2011-02-09 03:23|guide star, several attempts
2011-02-09 08:06|2011-02-09 09:42|guide star, only one star held
2011-02-10 17:55|2011-02-10 19:31|guide star, several attempts
2011-02-11 05:50|2011-02-11 07:26|guide star, several attempts
2011-02-11 12:22|2011-02-11 17:17|guide star, several attempts
2011-02-11 12:28|2011-02-12 12:28|spectrograph COS, error message 1046
2011-02-12 19:01|2011-02-12 20:37|guide star, not found
2011-02-13 01:29|2011-02-13 03:05|guide star, star lost
2011-02-14 04:52|2011-02-14 06:28|guide star, not found
2011-02-14 13:59|2011-02-14 19:17|guide star, several attempts; only one star held
2011-02-18 07:23|2011-02-18 08:59|guide star, only one star held
2011-02-19 03:56|2011-02-19 05:32|guide star, only one star held
2011-02-19 18:43|2011-02-19 20:19|guide star, not found
2011-02-21 20:55|2011-02-21 22:31|guide star, not found
2011-02-22 11:57|2011-02-22 13:33|guide star, only one star held
2011-02-23 15:19|2011-02-23 21:30|guide star, only one star held; not found
2011-02-24 05:27|2011-02-24 07:03|guide star, several attempts
2011-02-24 20:51|2011-02-24 22:27|guide star, not found
2011-02-25 08:41|2011-02-25 10:17|guide star, only one star held
2011-03-06 19:42|2011-03-07 00:16|guide star, several attempts; found late
2011-03-07 02:52|2011-03-07 06:13|guide star, not found
2011-03-08 15:02|2011-03-08 16:38|guide star, not found
2011-03-09 01:07|2011-03-09 02:43|guide star, only one star held
2011-03-12 02:38|2011-03-12 04:14|guide star, not found
2011-03-12 10:00|2011-03-12 11:36|guide star, not found
2011-03-12 22:23|2011-03-13 04:14|guide star, several attempts; not found
2011-03-13 19:58|2011-03-13 21:34|guide star, not found
2011-03-14 04:36|2011-03-15 04:36|spectrograph COS, error message 1046
2011-03-14 05:25|2011-03-14 07:52|guide star, not found; several attempts
2011-03-16 06:45|2011-03-16 08:21|guide star, several attempts
2011-03-17 00:47|2011-03-17 04:04|guide star, several attempts
2011-03-17 16:21|2011-03-17 17:57|guide star, several attempts
2011-03-20 18:08|2011-03-20 19:44|guide star, not found
2011-03-25 04:19|2011-03-25 05:55|guide star, found late
2011-03-27 20:59|2011-03-27 22:35|guide star, several attempts
2011-04-08 23:12|2011-04-09 02:26|guide star, several attempts; other
2011-04-11 18:29|2011-04-11 20:05|guide star, several attempts
2011-04-12 03:49|2011-04-12 05:25|guide star, several attempts
2011-04-28 08:13|2011-04-28 13:22|guide star, several attempts; other; not found
2011-04-29 14:03|2011-04-29 19:35|guide star, not found
2011-04-29 18:01|2011-04-30 18:01|spectrograph COS, error message 1046
2011-05-21 00:18|2011-05-21 01:54|guide star, only one star held
2011-05-23 04:10|2011-05-23 05:46|guide star, not found
2011-05-23 22:02|2011-05-23 23:38|guide star, only one star held
2011-05-25 22:57|2011-05-26 00:33|guide star, not found
2011-05-29 17:31|2011-05-29 19:07|guide star, not found
2011-05-31 18:14|2011-05-31 19:50|guide star, several attempts
2011-06-05 11:31|2011-06-05 13:07|guide star, only one star held
2011-06-11 08:15|2011-06-11 09:51|guide star, not found
2011-06-11 21:07|2011-06-11 22:43|guide star, not found
2011-06-15 10:49|2011-06-15 12:25|guide star, only one star held
2011-06-20 09:19|2011-06-20 10:55|guide star, only one star held
2011-06-20 17:53|2011-06-20 19:29|guide star, not found
2011-06-26 19:40|2011-06-26 21:16|guide star, found late
2011-07-02 08:45|2011-07-02 10:26|guide star, several attempts; found late
2011-07-03 17:17|2011-07-03 18:53|guide star, several attempts
2011-07-04 03:08|2011-07-04 04:44|guide star, star lost
2011-07-10 21:50|2011-07-10 23:26|guide star, not found
2011-07-11 21:57|2011-07-11 23:33|guide star, star lost
2011-07-12 20:08|2011-07-12 21:44|guide star, several attempts
2011-07-13 22:01|2011-07-13 23:37|guide star, only one star held
2011-07-15 11:39|2011-07-15 13:15|guide star, several attempts
2011-07-20 06:56|2011-07-20 08:32|guide star, star lost
2011-07-20 16:23|2011-07-20 17:59|guide star, several attempts
2011-07-27 05:25|2011-07-27 07:04|guide star, several attempts
2011-07-28 17:51|2011-07-28 19:27|guide star, only one star held
2011-07-29 14:17|2011-07-30 14:17|spectrograph COS, data dump timed out
2011-08-07 19:08|2011-08-07 20:44|guide star, only one star held
2011-08-10 10:52|2011-08-10 12:28|guide star, only one star held
2011-08-11 05:19|2011-08-11 06:55|guide star, several attempts
2011-08-11 15:18|2011-08-11 18:30|guide star, not found; several attempts
2011-08-12 05:12|2011-08-12 06:48|guide star, several attempts
2011-08-12 17:40|2011-08-12 19:16|guide star, only one star held
2011-08-13 10:49|2011-08-13 12:25|guide star, only one star held
2011-08-29 05:09|2011-08-29 06:45|guide star, several attempts
2011-08-30 01:51|2011-08-30 03:27|guide star, not found
2011-09-07 15:22|2011-09-07 19:25|gyroscope 4, motor current out of limits
2011-09-07 16:50|2011-09-07 18:26|guide star, not found
2011-09-12 21:12|2011-09-12 22:48|guide star, only one star held
2011-09-13 08:58|2011-09-14 08:58|recorder 1 stopped
2011-09-15 06:03|2011-09-15 07:39|guide star, only one star held
2011-09-15 17:59|2011-09-15 19:35|guide star, not found
2011-09-17 17:54|2011-09-17 19:30|guide star, not found
2011-09-20 02:24|2011-09-20 04:00|guide star, not found
2011-09-21 13:00|2011-09-21 14:36|guide star, not found
2011-09-24 13:34|2011-09-24 15:10|guide star, star lost
2011-09-27 09:37|2011-09-28 09:37|payload computer locked up
2011-10-05 02:56|2011-10-05 04:32|guide star, several attempts
2011-10-14 01:01|2011-10-14 02:37|guide star, only one star held
2011-10-14 08:29|2011-10-14 10:05|guide star, only one star held
2011-10-25 15:51|2011-10-25 17:27|guide star, several attempts
2011-10-25 22:49|2011-10-26 00:25|guide star, not found
2011-10-31 13:49|2011-10-31 15:25|guide star, found late
2011-10-31 22:33|2011-11-01 22:33|transmitter off without a plan
2011-11-03 05:46|2011-11-03 07:22|guide star, only one star held
2011-11-10 10:45|2011-11-10 12:21|guide star, found late
2011-11-11 05:45|2011-11-11 07:21|guide star, star lost
2011-11-21 15:13|2011-11-21 16:49|guide star, only one star held
2011-11-22 03:32|2011-11-22 05:08|guide star, not found
2011-11-22 12:11|2011-11-22 13:47|guide star, not found
2011-12-01 17:14|2011-12-02 17:14|recorder 3 stopped
2011-12-03 10:58|2011-12-03 12:34|guide star, only one star held
2011-12-07 02:55|2011-12-07 04:31|guide star, only one star held
2011-12-08 06:07|2011-12-08 07:43|guide star, not found
2011-12-27 11:38|2011-12-27 13:14|guide star, only one star held
2011-12-28 06:31|2011-12-28 08:07|guide star, found late
2012-01-07 00:34|2012-01-07 02:10|guide star, only one star held
2012-01-07 09:43|2012-01-07 11:19|guide star, found late
2012-01-10 20:37|2012-01-11 20:37|telemetry value QDVTHEJ shifted
2012-01-14 00:09|2012-01-14 01:45|guide star, only one star held
2012-01-16 07:18|2012-01-16 08:54|guide star, only one star held
2012-01-19 01:36|2012-01-19 03:12|guide star, only one star held
2012-01-26 23:24|2012-01-27 01:00|guide star, only one star held
2012-01-27 22:58|2012-01-28 00:34|guide star, not found
2012-02-07 14:51|2012-02-07 16:27|guide star, other
2012-02-14 12:43|2012-02-14 14:19|guide star, found late
2012-02-19 09:24|2012-02-19 11:00|guide star, not found
2012-02-22 20:31|2012-02-22 22:07|guide star, several attempts
2012-02-29 04:17|2012-02-29 05:53|guide star, star lost
2012-03-01 07:36|2012-03-01 09:12|guide star, not found
2012-03-11 14:34|2012-03-11 16:10|guide star, found late
2012-03-25 12:09|2012-03-25 13:45|guide star, not found
2012-03-26 23:32|2012-03-27 01:08|guide star, star lost
2012-03-30 01:35|2012-03-30 03:11|guide star, only one star held
2012-04-03 16:55|2012-04-03 18:31|guide star, found late
2012-04-06 14:34|2012-04-06 16:10|guide star, several attempts
2012-04-08 03:29|2012-04-08 05:05|guide star, not found
2012-04-12 23:33|2012-04-13 01:09|guide star, star lost
2012-04-21 10:37|2012-04-21 12:13|guide star, only one star held
2012-04-22 11:04|2012-04-22 12:40|guide star, not found
2012-04-26 17:43|2012-04-26 19:19|guide star, only one star held
2012-04-30 00:00|2012-05-07 12:32|spectrograph COS suspended
2012-05-01 21:21|2012-05-01 22:57|guide star, only one star held
2012-05-02 04:01|2012-05-02 05:37|guide star, only one star held
2012-05-02 16:42|2012-05-02 18:18|guide star, only one star held
2012-05-06 17:54|2012-05-06 19:30|guide star, found late
2012-05-07 05:24|2012-05-07 07:00|guide star, only one star held
2012-05-10 19:15|2012-05-10 20:51|guide star, not found
2012-05-24 07:39|2012-05-24 09:15|guide star, star lost
2012-05-29 04:41|2012-05-29 06:17|guide star, only one star held
2012-06-02 13:49|2012-06-03 00:01|payload computer locked up
2012-06-14 22:00|2012-06-15 01:11|guide star, not found
2012-06-16 01:10|2012-06-16 02:46|guide star, star lost
2012-06-21 08:27|2012-06-22 08:27|guidance sensor 1, flipped bit
2012-06-21 12:43|2012-06-21 14:19|guide star, several attempts
2012-06-27 11:29|2012-06-28 11:29|camera ACS suspended
2012-07-15 13:05|2012-07-15 14:41|guide star, only one star held
2012-07-19 19:18|2012-07-19 20:54|guide star, not found
2012-07-23 04:15|2012-07-24 04:15|spectrograph COS, target beside the opening
2012-07-25 08:43|2012-07-25 10:19|guide star, not found
2012-08-09 13:01|2012-08-09 14:37|guide star, not found
2012-08-14 16:05|2012-08-14 17:41|guide star, found late
2012-08-26 01:31|2012-08-26 03:07|guide star, several attempts
2012-08-30 01:03|2012-08-30 08:13|guide star, only one star held; several attempts
2012-09-11 03:30|2012-09-11 05:06|guide star, found late
2012-09-20 20:29|2012-09-21 03:31|guide star, star lost; found late
2012-10-07 08:54|2012-10-07 10:30|guide star, found late
2012-10-13 13:19|2012-10-13 14:55|guide star, not found
2012-10-22 21:39|2012-10-22 23:15|guide star, found late
2012-10-24 10:07|2012-10-24 11:43|guide star, not found
2012-10-31 09:40|2012-10-31 11:16|guide star, only one star held
2012-11-02 20:02|2012-11-03 00:32|guide star, star lost; only one star held
2012-11-05 09:00|2012-11-05 10:36|guide star, several attempts
2012-11-05 19:01|2012-11-05 20:37|guide star, only one star held
2012-11-06 12:10|2012-11-06 14:28|guide star, only one star held; several attempts
2012-11-12 22:45|2012-11-13 00:21|guide star, only one star held
2012-11-20 14:11|2012-11-20 15:47|guide star, only one star held
2012-11-28 11:10|2012-11-28 12:46|guide star, only one star held
2012-12-05 07:23|2012-12-05 08:59|guide star, other
2012-12-11 05:07|2012-12-11 06:43|guide star, found late
2012-12-15 05:32|2012-12-15 07:08|guide star, found late
2012-12-16 03:19|2012-12-16 04:55|guide star, found late
2012-12-17 10:26|2012-12-17 12:02|guide star, only one star held
2012-12-17 21:06|2012-12-17 22:42|guide star, only one star held
2012-12-19 18:04|2012-12-19 19:40|guide star, found late
2012-12-23 00:00|2012-12-24 19:00|three instruments in safe mode
2012-12-26 05:03|2012-12-26 06:42|guide star, star lost; found late
2012-12-28 01:34|2012-12-28 03:10|guide star, star lost
2012-12-29 08:06|2012-12-29 09:42|guide star, not found
2012-12-31 00:49|2012-12-31 02:25|guide star, found late
2013-01-14 00:39|2013-01-14 02:15|guide star, not found
2013-01-18 08:14|2013-01-18 09:50|guide star, star lost
2013-01-19 16:51|2013-01-19 20:03|guide star, star lost
2013-01-20 00:07|2013-01-20 01:43|guide star, only one star held
2013-01-23 10:08|2013-01-23 11:44|guide star, star lost
2013-01-27 07:27|2013-01-27 09:03|guide star, star lost
2013-02-01 06:17|2013-02-01 07:53|guide star, star lost
2013-02-07 03:15|2013-02-07 04:51|guide star, several attempts
2013-02-09 05:58|2013-02-10 05:58|spectrograph STIS, wrong times
2013-02-11 12:18|2013-02-11 13:54|guide star, only one star held
2013-02-12 07:55|2013-02-12 09:31|guide star, not found
2013-02-14 13:07|2013-02-14 14:43|guide star, star lost
2013-02-15 00:00|2013-02-20 22:52|safe mode, pointing at the sun
2013-02-15 18:41|2013-02-15 20:17|guide star, star lost
2013-02-28 09:57|2013-02-28 11:33|guide star, found late
2013-03-04 17:44|2013-03-05 00:23|guide star, not found; only one star held
2013-03-05 17:02|2013-03-05 18:38|guide star, only one star held
2013-03-19 02:07|2013-03-19 03:43|guide star, not found
2013-03-19 16:36|2013-03-19 18:12|guide star, only one star held
2013-03-20 02:45|2013-03-20 04:21|guide star, not found
2013-03-25 19:51|2013-03-25 21:27|guide star, other
2013-03-26 19:27|2013-03-27 02:40|guide star, not found; only one star held
2013-03-28 17:57|2013-03-28 19:33|guide star, only one star held
2013-04-06 17:15|2013-04-06 18:51|guide star, not found
2013-04-12 12:15|2013-04-12 18:20|guide star, only one star held; not found
2013-04-13 01:26|2013-04-13 03:02|guide star, not found
2013-04-15 16:32|2013-04-15 18:08|guide star, only one star held
2013-04-16 23:49|2013-04-17 01:25|guide star, only one star held
2013-04-20 11:27|2013-04-20 13:03|guide star, not found
2013-04-26 03:18|2013-04-26 04:54|guide star, only one star held
2013-04-26 22:19|2013-04-26 23:55|guide star, several attempts
2013-04-28 02:20|2013-04-28 03:56|guide star, not found
2013-05-14 17:32|2013-05-14 19:08|guide star, found late
2013-05-17 02:45|2013-05-17 04:21|guide star, only one star held
2013-05-20 07:15|2013-05-20 08:51|guide star, not found
2013-05-27 10:06|2013-05-27 11:42|guide star, not found
2013-06-04 18:14|2013-06-04 19:50|guide star, only one star held
2013-06-10 19:26|2013-06-10 21:02|guide star, only one star held
2013-06-11 01:38|2013-06-11 03:14|guide star, star lost
2013-06-19 02:29|2013-06-19 04:05|guide star, several attempts
2013-06-19 08:33|2013-06-20 08:33|spectrograph COS, focus mechanism out of tolerance
2013-06-21 10:30|2013-06-21 12:06|guide star, not found
2013-06-23 02:07|2013-06-23 03:43|guide star, several attempts
2013-06-26 06:55|2013-06-26 08:31|guide star, star lost
2013-07-05 19:35|2013-07-05 21:11|guide star, star lost
2013-07-13 15:00|2013-07-13 16:36|guide star, not found
2013-07-25 15:39|2013-07-25 17:15|guide star, only one star held
2013-07-31 13:00|2013-08-01 13:00|camera ACS, more read noise
2013-08-01 15:40|2013-08-01 17:16|guide star, only one star held
2013-08-02 21:31|2013-08-02 23:07|guide star, found late
2013-08-03 19:55|2013-08-03 21:31|guide star, only one star held
2013-08-16 07:10|2013-08-17 07:10|camera WFC3, clock rolled over
2013-08-20 00:07|2013-08-20 01:43|guide star, not found
2013-08-22 08:21|2013-08-22 09:57|guide star, not found
2013-08-26 12:40|2013-08-26 14:16|guide star, only one star held
2013-08-28 04:33|2013-08-28 06:09|guide star, only one star held
2013-09-11 17:20|2013-09-11 18:56|guide star, only one star held
2013-09-12 06:55|2013-09-12 08:31|guide star, only one star held
2013-09-13 07:47|2013-09-13 09:23|guide star, only one star held
2013-09-14 20:08|2013-09-14 21:44|guide star, not found
2013-09-18 19:26|2013-09-18 21:30|guide star, not found; only one star held
2013-10-01 09:05|2013-10-01 10:41|guide star, not found
2013-10-12 16:07|2013-10-12 17:43|guide star, not found
2013-10-13 17:38|2013-10-13 19:14|guide star, not found
2013-10-14 19:11|2013-10-14 20:47|guide star, found late
2013-10-29 16:16|2013-10-29 17:52|guide star, only one star held
2013-10-31 02:18|2013-10-31 03:54|guide star, only one star held
2013-11-03 06:15|2013-11-03 07:51|guide star, only one star held
2013-11-04 05:11|2013-11-04 06:47|guide star, only one star held
2013-11-08 20:39|2013-11-08 22:15|guide star, not found
2013-11-09 20:11|2013-11-09 21:47|guide star, several attempts
2013-11-12 18:29|2013-11-12 20:05|guide star, only one star held
2013-11-13 08:09|2013-11-13 11:26|guide star, not found; time ran out; only one star held
2013-11-15 00:44|2013-11-15 02:20|guide star, star lost
2013-11-19 09:14|2013-11-19 15:51|guide star, only one star held
2013-11-19 17:30|2013-11-19 19:06|guide star, only one star held
2013-11-29 04:48|2013-11-29 06:24|guide star, not found
2013-12-05 11:11|2013-12-05 12:47|guide star, found late
2013-12-07 21:22|2013-12-07 22:58|guide star, only one star held
2013-12-14 13:12|2013-12-14 14:48|guide star, star lost
2013-12-19 07:20|2013-12-19 08:56|guide star, not found
2013-12-19 15:37|2013-12-19 17:13|guide star, only one star held
2013-12-20 08:23|2013-12-20 09:59|guide star, only one star held
2013-12-20 23:25|2013-12-21 01:01|guide star, only one star held
2013-12-26 18:04|2013-12-26 19:40|guide star, found late
2013-12-28 08:06|2013-12-28 09:42|guide star, only one star held
2013-12-29 04:53|2013-12-29 11:13|guide star, not found; only one star held
2014-01-24 16:29|2014-01-24 18:05|guide star, only one star held
2014-01-27 13:10|2014-01-27 17:58|guide star, only one star held; not found
2014-02-05 20:58|2014-02-05 22:34|guide star, found late
2014-02-07 07:26|2014-02-07 10:41|guide star, not found
2014-02-09 00:18|2014-02-09 01:54|guide star, only one star held
2014-02-15 16:50|2014-02-15 18:26|guide star, several attempts
2014-02-16 06:31|2014-02-16 08:07|guide star, star lost
2014-02-24 12:39|2014-02-24 14:15|guide star, not found
2014-02-25 14:29|2014-02-25 16:05|guide star, star lost
2014-03-02 04:41|2014-03-02 06:17|guide star, only one star held
2014-03-04 04:55|2014-03-04 06:31|guide star, several attempts
2014-03-12 20:45|2014-03-12 22:21|guide star, several attempts
2014-03-17 06:36|2014-03-17 08:12|guide star, star lost
2014-03-17 13:31|2014-03-17 15:07|guide star, only one star held
2014-03-18 17:14|2014-03-18 18:50|guide star, only one star held
2014-03-20 16:45|2014-03-20 18:21|guide star, found late
2014-03-22 02:56|2014-03-22 04:32|guide star, only one star held
2014-03-23 11:03|2014-03-23 12:39|guide star, not found
2014-03-25 08:14|2014-03-25 09:50|guide star, found late
2014-03-29 14:32|2014-03-29 16:08|guide star, not found
2014-04-10 09:57|2014-04-10 11:33|guide star, found late
2014-04-18 03:08|2014-04-18 04:44|guide star, several attempts
2014-04-26 19:44|2014-04-26 21:20|guide star, only one star held
2014-04-28 14:59|2014-04-28 16:35|guide star, found late
2014-05-02 20:53|2014-05-02 22:29|guide star, only one star held
2014-05-04 10:15|2014-05-04 11:51|guide star, found late
2014-05-06 13:53|2014-05-06 15:29|guide star, found late
2014-05-09 01:45|2014-05-09 03:21|guide star, star lost
2014-05-09 14:16|2014-05-09 15:52|guide star, not found
2014-05-14 23:11|2014-05-15 06:14|guide star, only one star held; star lost
2014-05-15 21:23|2014-05-15 22:59|guide star, other
2014-05-17 14:14|2014-05-17 15:50|guide star, several attempts
2014-05-17 23:29|2014-05-18 01:05|guide star, only one star held
2014-05-19 16:09|2014-05-19 17:45|guide star, only one star held
2014-05-21 12:04|2014-05-21 13:40|guide star, star lost
2014-05-26 13:21|2014-05-26 18:38|guide star, not found
2014-06-10 21:06|2014-06-10 22:42|guide star, only one star held
2014-06-12 03:15|2014-06-12 04:51|guide star, only one star held
2014-06-13 04:21|2014-06-13 05:57|guide star, found late
2014-06-13 22:53|2014-06-14 00:29|guide star, time ran out
2014-06-22 06:06|2014-06-22 09:33|guide star, only one star held; time ran out
2014-06-26 04:33|2014-06-26 11:57|guide star, several attempts; not found
2014-06-26 13:47|2014-06-26 15:23|guide star, time ran out
2014-06-28 21:41|2014-06-28 23:17|guide star, star lost
2014-07-03 13:29|2014-07-03 15:05|guide star, only one star held
2014-07-03 23:08|2014-07-04 00:44|guide star, only one star held
2014-07-11 18:44|2014-07-11 20:20|guide star, several attempts
2014-07-14 20:02|2014-07-14 21:38|guide star, only one star held
2014-07-23 20:00|2014-07-23 21:36|guide star, only one star held
2014-07-25 10:31|2014-07-25 12:07|guide star, not found
2014-07-27 19:35|2014-07-27 21:11|guide star, only one star held
2014-08-04 22:34|2014-08-05 00:10|guide star, only one star held
2014-08-07 07:29|2014-08-07 09:05|guide star, only one star held
2014-08-13 07:57|2014-08-13 09:33|guide star, several attempts
2014-08-16 03:59|2014-08-16 05:35|guide star, found late
2014-08-18 03:51|2014-08-18 11:00|guide star, not found; found late
2014-08-28 03:49|2014-08-28 06:44|guide star, time ran out; only one star held
2014-09-03 06:03|2014-09-03 07:39|guide star, several attempts
2014-09-03 19:02|2014-09-03 20:38|guide star, found late
2014-09-14 08:06|2014-09-14 09:42|guide star, several attempts
2014-10-01 00:48|2014-10-01 02:24|guide star, not found
2014-10-05 07:24|2014-10-05 13:40|guide star, several attempts; only one star held
2014-10-13 23:54|2014-10-14 01:30|guide star, not found
2014-10-20 00:00|2014-10-21 21:40|payload computer locked up
2014-10-20 07:33|2014-10-20 09:09|guide star, time ran out
2014-10-22 10:17|2014-10-22 11:53|guide star, only one star held
2014-10-28 00:51|2014-10-28 02:27|guide star, only one star held
2014-11-03 01:00|2014-11-03 02:36|guide star, not found
2014-11-03 23:34|2014-11-04 05:24|guide star, only one star held; not found
2014-11-17 09:33|2014-11-18 09:33|guidance sensor 1, counts over the limit
2014-11-22 10:36|2014-11-22 12:12|guide star, star lost
2014-11-30 05:51|2014-11-30 07:27|guide star, star lost
2014-12-01 01:09|2014-12-01 06:02|guide star, only one star held
2014-12-01 04:41|2014-12-02 04:41|payload computer rejected a command
2014-12-03 01:24|2014-12-03 03:00|guide star, only one star held
2014-12-05 02:34|2014-12-05 04:10|guide star, found late
2014-12-05 15:23|2014-12-05 16:59|guide star, only one star held
2014-12-11 13:21|2014-12-12 13:21|memory board, parity error
2014-12-17 16:16|2014-12-17 17:52|guide star, only one star held
2014-12-27 14:17|2014-12-27 15:53|guide star, star lost
2014-12-30 11:13|2014-12-30 12:49|guide star, only one star held
2014-12-31 19:53|2014-12-31 21:29|guide star, only one star held
2015-01-09 17:56|2015-01-09 19:32|guide star, only one star held
2015-01-12 13:53|2015-01-12 15:29|guide star, only one star held
2015-01-26 06:21|2015-01-26 07:57|guide star, only one star held
2015-01-29 18:36|2015-01-29 20:12|guide star, star lost
2015-02-06 07:49|2015-02-06 09:25|guide star, several attempts
2015-02-08 09:26|2015-02-08 12:52|guide star, only one star held
2015-02-21 19:25|2015-02-21 21:01|guide star, only one star held
2015-02-25 03:21|2015-02-25 04:57|guide star, only one star held
2015-02-28 00:48|2015-02-28 02:24|guide star, several attempts
2015-03-11 18:06|2015-03-11 22:28|guide star, several attempts; only one star held
2015-03-12 13:53|2015-03-12 21:06|guide star, only one star held; not found
2015-03-23 03:58|2015-03-23 05:34|guide star, only one star held
2015-03-25 19:51|2015-03-25 21:27|guide star, not found
2015-03-28 14:31|2015-03-28 16:07|guide star, several attempts
2015-03-30 07:29|2015-03-30 09:05|guide star, only one star held
2015-04-09 18:08|2015-04-09 19:44|guide star, only one star held
2015-04-11 05:57|2015-04-11 07:33|guide star, found late
2015-04-14 05:46|2015-04-14 07:22|guide star, only one star held
2015-04-16 20:20|2015-04-16 21:56|guide star, only one star held
2015-05-14 09:39|2015-05-14 11:15|guide star, only one star held
2015-06-03 03:57|2015-06-03 05:33|guide star, other
2015-06-12 15:31|2015-06-12 17:07|guide star, not found
2015-06-18 08:06|2015-06-18 09:42|guide star, only one star held
2015-06-21 04:46|2015-06-21 06:22|guide star, only one star held
2015-06-21 21:19|2015-06-21 22:55|guide star, several attempts
2015-06-24 02:32|2015-06-24 04:08|guide star, only one star held
2015-06-24 20:03|2015-06-24 21:39|guide star, found late
2015-06-30 22:25|2015-07-01 00:01|guide star, only one star held
2015-07-10 00:39|2015-07-10 02:15|guide star, only one star held
2015-07-27 11:02|2015-07-27 12:38|guide star, only one star held
2015-07-28 22:21|2015-07-28 23:57|guide star, only one star held
2015-08-08 07:50|2015-08-08 09:26|guide star, only one star held
2015-08-12 01:37|2015-08-12 03:13|guide star, only one star held
2015-08-13 19:57|2015-08-13 21:33|guide star, only one star held
2015-08-26 10:24|2015-08-27 10:24|spectrograph COS, count rate over the limit
2015-09-06 22:22|2015-09-06 23:58|guide star, not found
2015-09-16 09:03|2015-09-16 10:39|guide star, time ran out
2015-09-19 10:31|2015-09-19 12:07|guide star, time ran out
2015-09-28 07:28|2015-09-28 09:04|guide star, not found
2015-10-04 01:43|2015-10-04 03:19|guide star, several attempts
2015-10-05 17:40|2015-10-05 19:16|guide star, only one star held
2015-10-13 23:22|2015-10-14 00:58|guide star, only one star held
2015-10-23 01:16|2015-10-23 02:52|guide star, only one star held
2015-10-25 02:25|2015-10-25 04:01|guide star, only one star held
2015-10-28 04:27|2015-10-28 06:03|guide star, found late
2015-11-02 23:26|2015-11-03 01:02|guide star, only one star held
2015-11-03 21:39|2015-11-03 23:15|guide star, other
"""
GUIDE = re.compile("^guide star")  # the commonest trouble, counted for itself

# Neither right nor wrong: new programs loaded, planned switching and tests, slow restarts after a trouble, and data lost on the way down.
NEITHER = """
2010-10-27 12:00|2010-10-28 18:00
2010-11-12 17:40|2010-11-16 08:00
2010-12-08 00:00|2010-12-13 18:00
2010-12-21 05:10|2010-12-21 11:20
2010-12-27 19:40|2010-12-28 03:00
2011-01-18 11:00|2011-01-20 00:00
2011-02-14 00:00|2011-02-14 17:00
2011-03-07 00:00|2011-03-09 00:00
2011-03-16 19:20|2011-03-18 19:00
2011-03-28 11:10|2011-04-04 14:45
2011-05-02 00:10|2011-05-02 01:10
2011-06-21 21:00|2011-06-22 12:00
2011-07-12 14:00|2011-07-12 15:00
2011-07-18 19:53|2011-07-18 20:53
2012-02-02 00:00|2012-02-03 00:00
2012-02-08 17:09|2012-02-08 17:26
2012-03-25 12:00|2012-03-26 18:00
2012-04-11 12:45|2012-04-12 15:30
2012-05-07 12:32|2012-05-11 00:00
2012-05-23 16:00|2012-05-26 00:00
2012-05-29 00:00|2012-06-01 00:00
2012-06-04 00:00|2012-06-06 00:00
2012-06-07 00:00|2012-06-09 00:00
2012-06-11 00:00|2012-06-13 00:00
2012-07-23 00:00|2012-07-23 14:00
2012-08-15 16:30|2012-08-16 07:10
2013-01-24 17:50|2013-01-24 19:00
2013-03-05 00:00|2013-03-06 00:00
2013-03-11 00:00|2013-03-12 00:00
2014-03-22 04:30|2014-03-22 05:30
2014-09-21 21:20|2014-09-21 22:20
2015-02-05 00:00|2015-02-06 00:00
2015-02-09 00:10|2015-02-09 01:10
"""

# What describes the file or the plan, not the spacecraft.
NOT = re.compile(r"^(XTENSION|BITPIX|NAXIS\d?|PCOUNT|GCOUNT|INHERIT|EXTNAME|EXTVER|ROOTNAME|EXPNAME|ASN_MTYP|DATE)$")
# Of the pointing file only what was measured. Its flags (T_GSFAIL and others) are the ground software's own verdicts and are left out.
POINTING = ("TLMFORM", "GUIDEACT", "GSSEPRMS", "NLOSSES", "LOCKLOSS", "NRECENT", "RECENTR", "V2_RMS", "V2_P2P", "V3_RMS", "V3_P2P")
CARD = re.compile(rb"([A-Z0-9_-]+) *= *(?:'((?:[^']|'')*)'|([^/ ]+))")


def headers(raw: bytes) -> list[dict[str, str | bytes]]:
    """Every header of a FITS file: text as str, everything else as bytes."""
    out, o = [], 0
    while o + 2880 <= len(raw):
        head: dict[str, str | bytes] = {}
        while o + 2880 <= len(raw):
            block = raw[o:o + 2880]
            o += 2880
            for i in range(0, 2880, 80):
                m = CARD.match(block, i, i + 80)
                if m:
                    head[m[1].decode()] = m[2].decode("latin1").strip() if m[3] is None else m[3]
            if any(block[i:i + 8] == b"END     " for i in range(0, 2880, 80)):
                break
        size = abs(int(head.get("BITPIX", b"8"))) // 8 if int(head.get("NAXIS", b"0")) else 0
        for k in range(1, int(head.get("NAXIS", b"0")) + 1):
            size *= int(head[f"NAXIS{k}"])
        o += -(-size // 2880) * 2880
        out.append(head)
    return out


def when(text: str | bytes | None) -> float:
    """"2010.098:18:40:38" as seconds since ZERO, UT."""
    m = re.match(r"(\d{4})\.(\d{3}):(\d\d):(\d\d):(\d\d)", text) if isinstance(text, str) else None
    if not m:
        return np.nan
    return pd.Timestamp(f"{m[1]}-01-01").timestamp() - ZERO + (int(m[2]) - 1) * 86400 + int(m[3]) * 3600 + int(m[4]) * 60 + int(m[5])


def split(head: dict[str, str | bytes], only: tuple[str, ...] = ()) -> tuple[dict[str, int], dict[str, float]]:
    """Whole numbers and words (as a number) on one side, measured values on the other."""
    whole, real = {}, {}
    for k in only or head:
        v = head.get(k)
        if v is None or NOT.match(k):
            continue
        if isinstance(v, str):
            whole[k] = zlib.crc32(v.encode()) & 0x3FFFFFFF
        elif v in (b"T", b"F"):
            whole[k] = int(v == b"T")
        elif re.fullmatch(rb"[+-]?\d+", v):
            if abs(int(v)) < 2 ** 31:
                whole[k] = int(v)
        else:
            try:
                real[k] = float(v)
            except ValueError:
                continue
    return whole, real


Part = tuple[str, float, dict[str, int], dict[str, float]]  # table, second, whole numbers, measured values


def _exposure(key: str) -> list[Part]:
    got = headers(rxte.web(BUCKET + key))
    if key.endswith("_jif.fits"):
        return [("POINTING", when(h.get("ENDTIME")), *split(h, POINTING)) for h in got[1:] if "GUIDEACT" in h]
    letter, t = key.rsplit("/", 1)[-1][0].upper(), when(got[0].get("PSTPTIME"))
    return [(f"{letter}-{h['EXTNAME']}", t, *split(h)) for h in got[1:] if isinstance(h.get("EXTNAME"), str) and len(h) > 20]


def wanted(keys: list[str]) -> list[str]:
    """The telemetry of single exposures (products made of several have names that end in a digit) and every pointing file once."""
    spt = {k.rsplit("/", 1)[-1]: k for k in keys if re.search(r"/\w{8}[a-z]_spt\.fits$", k)}
    jif = {k.rsplit("/", 1)[-1]: k for k in keys if k.endswith("_jif.fits")}
    return [*spt.values(), *jif.values()]


def _program(job: tuple[str, Path]) -> str:
    prefix, root = job
    out = root / (prefix.split("/")[-2] + ".npz")
    if out.exists():
        return ""
    keys = [k for k in _keys(prefix) if "/hst_" not in k]
    with ThreadPoolExecutor(16) as threads:
        parts = [p for q in threads.map(_exposure, wanted(keys)) for p in q]
    first, last = (pd.Timestamp(q).timestamp() - ZERO for q in SPAN)
    parts = [p for p in parts if first <= p[1] < last]
    small: dict[str, np.ndarray] = {}
    for tag in sorted({p[0] for p in parts}):
        same = [p for p in parts if p[0] == tag]
        small["t:" + tag] = np.array([p[1] for p in same])
        for sign, i, kind, gap in (("w", 2, np.int32, 0), ("r", 3, np.float32, np.nan)):
            cols = sorted({c for p in same for c in p[i]})
            small[f"{sign}c:{tag}"] = np.array(cols, "U")
            small[f"{sign}:{tag}"] = np.array([[p[i].get(c, gap) for c in cols] for p in same], kind).reshape(len(same), len(cols))
            if sign == "w":
                small["wn:" + tag] = np.array([[c in p[i] for c in cols] for p in same], bool).reshape(len(same), len(cols))
    part = out.with_suffix(".part")
    with part.open("wb") as h:
        np.savez_compressed(h, **small)
    part.rename(out)
    return ""


def _keys(prefix: str) -> list[str]:
    out, more = [], ""
    while True:
        x = rxte.web(f"{BUCKET}?list-type=2&prefix={prefix}{more}").decode()
        out += re.findall("<Key>([^<]+)</Key>", x)
        found = re.search("<NextContinuationToken>([^<]+)", x)
        if not found:
            return out
        more = "&continuation-token=" + rxte.urllib.parse.quote(found[1], safe="")


def programs() -> list[str]:
    out, more = [], ""
    while True:
        x = rxte.web(f"{BUCKET}?list-type=2&delimiter=/&prefix=hst/public/{more}").decode()
        out += re.findall("<CommonPrefixes><Prefix>([^<]+)", x)
        found = re.search("<NextContinuationToken>([^<]+)", x)
        if not found:
            return [p for p in out if PROGRAMS.search(p)]
        more = "&continuation-token=" + rxte.urllib.parse.quote(found[1], safe="")


# --------------------------------------------------------------------------- #
# From programs to three days at a time
# --------------------------------------------------------------------------- #


def _times(path: Path) -> list[tuple[int, str, str]]:
    with np.load(path) as z:
        return [(int(d), str(path), k[2:]) for k in z.files if k.startswith("t:") for d in np.unique(z[k] // (DAYS * 86400))]


def _days(job: tuple[int, list[tuple[str, str]], Path]) -> None:
    number, sources, out = job
    parts: dict[str, list[tuple[np.ndarray, ...]]] = {}
    for path, tag in sources:
        with np.load(path) as z:
            t = z["t:" + tag]
            ok = t // (DAYS * 86400) == number
            parts.setdefault(tag, []).append((t[ok], z["wc:" + tag], z["w:" + tag][ok], z["wn:" + tag][ok], z["rc:" + tag], z["r:" + tag][ok]))
    names: list[str] = []
    rows, many, small = [], [], {}
    for tag, p in sorted(parts.items()):
        t = np.concatenate([q[0] for q in p])
        o = np.argsort(t, kind="stable")
        b = np.floor(t[o] / 900).astype(np.int64)
        small["b:" + tag] = np.unique(b)
        cols = sorted({c for q in p for c in q[1].tolist()})
        x, here = np.zeros((len(t), len(cols)), np.int64), np.zeros((len(t), len(cols)), bool)
        real = sorted({c for q in p for c in q[4].tolist()})
        v = np.full((len(t), len(real)), np.nan, np.float32)
        a = 0
        for q in p:
            e = a + len(q[0])
            i, k = np.searchsorted(cols, q[1]), np.searchsorted(real, q[4])
            x[a:e, i], here[a:e, i], v[a:e, k] = q[2], q[3], q[5]
            a = e
        x, here, v = x[o], here[o], v[o]
        for c, name in enumerate(cols):
            g = here[:, c]
            if not g.any():
                continue  # a signal of the program, but without a value in these days
            r = rxte.runs(b[g], x[g, c:c + 1], integral.FEW)[0]
            if r is None:
                many.append(len(names))
            else:
                rows += [(len(names), *s) for s in r]
            names.append(f"{tag}/{name}")
        if real:
            u, m = integral._measured(t[o], v)
            small |= {"u:" + tag: u, "c:" + tag: np.array(real, "U"), "v:" + tag: m}
    np.savez_compressed(out / f"{number:05d}.npz", lab=np.array(names, "U"), rows=np.array(rows, np.int64).reshape(-1, 4), many=np.array(many, np.int32), **small)


def get(root: Path, workers: int = 4) -> None:
    """The telemetry of all programs, then sorted by time. Can be stopped and started again."""
    by_program, by_time = root / "hubble/programs", root / "hubble/days"
    for d in (by_program, by_time):
        d.mkdir(parents=True, exist_ok=True)
    listed = programs()
    with ProcessPoolExecutor(workers) as pool:
        for n, r in enumerate(pool.map(_program, [(p, by_program) for p in listed]), 1):
            if r or n % 50 == 0:
                print(n, "of", len(listed), r, flush=True)
        at: dict[int, list[tuple[str, str]]] = {}
        for q in pool.map(_times, sorted(by_program.glob("*.npz")), chunksize=16):
            for d, path, tag in q:
                at.setdefault(d, []).append((path, tag))
        list(pool.map(_days, [(d, s, by_time) for d, s in sorted(at.items())]))


def files(root: Path) -> list[Path]:
    return sorted((root / "hubble/days").glob("*.npz"))


def read(root: Path) -> tuple[pd.DataFrame, int]:
    """The measured values as one table, as in EXP-074 to EXP-078."""
    return rxte.joined(files(root), ZERO, *SPAN)
