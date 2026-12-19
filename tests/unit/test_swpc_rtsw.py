"""SWPC's real-time solar wind files (json/rtsw/): rows per spacecraft, the active flag, and both live readers."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from src.chronoscope.domain.constants import SPACECRAFT_DSCOVR
from src.chronoscope.ingestion import swpc_rtsw
from src.chronoscope.ingestion.ace import ACEIngester, SPACECRAFT_ACE
from src.chronoscope.ingestion.noaa_dscovr import NOAADscovrIngester


def _wind(t, source, active, density=1.4, speed=335.0, temp=52753, quality=0):
    return {"time_tag": t, "active": active, "source": source, "proton_speed": speed,
            "proton_temperature": temp, "proton_density": density, "proton_vx_gse": None,
            "overall_quality": quality}


def _mag(t, source, active, bz=-1.0):
    return {"time_tag": t, "active": active, "source": source, "bt": 4.57, "bx_gse": -1.4, "by_gse": 4.24,
            "bz_gse": -0.94, "bx_gsm": -1.4, "by_gsm": 4.23, "bz_gsm": bz, "overall_quality": 0}


# Newest first, three spacecraft per minute, as SWPC serves it (2026-12-18)
WIND = [
    _wind("2026-12-18T04:27:00", "SOLAR1", True),
    _wind("2026-12-18T04:27:00", "ACE", False, density=4.2, speed=358.0, temp=22588),
    _wind("2026-12-18T04:27:00", "IMAP", False),
    _wind("2026-12-18T04:26:00", "SOLAR1", True, density=None),        # missing value: left out
    _wind("2026-12-18T04:26:00", "ACE", False, density=4.1, speed=357.0, temp=22000),
    _wind("2026-12-18T04:25:00", "SOLAR1", True, quality=2),            # flagged bad: left out
    _wind("2026-12-18T04:24:00", "SOLAR1", True, density=1.2, speed=324.2, temp=51896),
]
MAG = [_mag("2026-12-18T04:28:00", "SOLAR1", True), _mag("2026-12-18T04:28:00", "ACE", False, bz=-2.3),
       _mag("2026-12-18T04:27:00", "SOLAR1", True, bz=-0.5)]

START = datetime(2026, 12, 18, 4, 0, tzinfo=timezone.utc)
END = datetime(2026, 12, 18, 5, 0, tzinfo=timezone.utc)


def _response(data):
    r = MagicMock()
    r.status_code = 200
    r.json.return_value = data
    r.raise_for_status.return_value = None
    return r


class TestRecords:
    def test_time_tags_in_every_swpc_spelling(self):
        want = datetime(2026, 12, 18, 4, 24, tzinfo=timezone.utc)
        assert swpc_rtsw.parse_time_tag("2026-12-18T04:24:00") == want
        assert swpc_rtsw.parse_time_tag("2026-12-18T04:24:00Z") == want
        assert swpc_rtsw.parse_time_tag("2026-12-18 04:24:00.000") == want
        with pytest.raises(ValueError):
            swpc_rtsw.parse_time_tag("18/12/2026")

    def test_active_rows_oldest_first_without_gaps_or_bad_minutes(self):
        rows = swpc_rtsw.records(WIND, swpc_rtsw.PLASMA_FIELDS, active_only=True)
        assert [r[0] for r in rows] == ["2026-12-18T04:24:00", "2026-12-18T04:27:00"]
        assert rows[0] == ["2026-12-18T04:24:00", 1.2, 324.2, 51896, "SOLAR1"]

    def test_one_spacecraft_whether_or_not_active(self):
        rows = swpc_rtsw.records(WIND, swpc_rtsw.PLASMA_FIELDS, source="ACE")
        assert [r[-1] for r in rows] == ["ACE", "ACE"] and rows[-1][2] == 358.0

    def test_old_seven_day_layout_still_loads(self):
        old = [["time_tag", "density", "speed", "temperature"], ["2024-01-15 12:00:00.000", "5.2", "420.0", "85000.0"]]
        assert swpc_rtsw.records(old, swpc_rtsw.PLASMA_FIELDS) == [["2024-01-15 12:00:00.000", "5.2", "420.0",
                                                                     "85000.0", ""]]
        assert swpc_rtsw.records([], swpc_rtsw.PLASMA_FIELDS) == [] and swpc_rtsw.records(None, ()) == []

    def test_sources_seen(self):
        assert swpc_rtsw.sources_seen(WIND) == {"SOLAR1": True, "ACE": False, "IMAP": False}


class TestLiveReaders:
    @patch("src.chronoscope.ingestion.noaa_dscovr.requests.get")
    def test_l1_feed_reads_the_active_spacecraft_and_names_it(self, mock_get):
        mock_get.side_effect = [_response(WIND), _response(MAG)]
        packets = list(NOAADscovrIngester().fetch_packets(SPACECRAFT_DSCOVR, START, END))
        plasma = [p for p in packets if p.parameters["data_type"] == "plasma"]
        mag = [p for p in packets if p.parameters["data_type"] == "magnetic"]
        assert [p.parameters["bulk_speed_km_s"] for p in plasma] == [324.2, 335.0]
        assert {p.parameters["source_spacecraft"] for p in packets} == {"SOLAR1"}
        assert [p.parameters["bz_gsm_nt"] for p in mag] == [-0.5, -1.0]
        assert mock_get.call_args_list[0].args[0] == swpc_rtsw.RTSW_WIND_URL
        assert mock_get.call_args_list[1].args[0] == swpc_rtsw.RTSW_MAG_URL

    @patch("src.chronoscope.ingestion.ace.requests.get")
    def test_ace_reader_keeps_ace_rows_only(self, mock_get):
        mock_get.side_effect = [_response(WIND), _response(MAG)]
        packets = list(ACEIngester().fetch_packets(SPACECRAFT_ACE, START, END))
        assert [p.parameters["bulk_speed_km_s"] for p in packets if p.parameters["data_type"] == "plasma"] == [357.0,
                                                                                                             358.0]
        assert [p.parameters["bz_gsm_nt"] for p in packets if p.parameters["data_type"] == "magnetic"] == [-2.3]

    @patch("src.chronoscope.ingestion.noaa_dscovr.requests.get")
    def test_health_check_uses_the_small_summary_file(self, mock_get):
        mock_get.return_value = _response([{"proton_speed": 324, "time_tag": "2026-12-18T04:24:00Z"}])
        assert NOAADscovrIngester().is_available() is True
        assert mock_get.call_args.args[0] == swpc_rtsw.SUMMARY_SPEED_URL
