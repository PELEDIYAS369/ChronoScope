"""NOAA's daily DSCOVR f1m/m1m files (DEC-034): listing, newest-file choice, netCDF reading, packets."""

import gzip
import io
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock

import numpy as np
import pytest
import requests
from scipy.io import netcdf_file

from src.chronoscope.corpus.storage import write_partitioned_parquet
from src.chronoscope.domain.constants import SPACECRAFT_DSCOVR
from src.chronoscope.domain.exceptions import DataSourceUnavailableError, PacketParseError
from src.chronoscope.ingestion.ncei_dscovr import (
    NCEIDscovrIngester,
    decode_times,
    masked,
    newest_per_day,
    parse_listing,
    read_netcdf,
    NcVariable,
)

BASE = "https://mirror.example/dscovr/{y:04d}/{m:02d}/"
FILL = -99999.0


def f1m_bytes(day: date, *, gz: bool = False, component_range: tuple[float, float] | None = None) -> bytes:
    """A small f1m-like netCDF3 file: 4 minutes, one fill value, one suspect minute.

    Laid out like NOAA's real files (EXP-026): fill is the ``missing_value`` attribute, plus valid_min/max,
    and ``overall_quality`` is int8 (0 normal, 1 suspect, 2 error). ``component_range`` sets valid_min/max
    on the velocity components, as NOAA's files do (2016-2019: the speed's range; later: -1111 to 1111)."""
    buf = io.BytesIO()
    nc = netcdf_file(buf, "w", version=2)
    nc.createDimension("time", 4)
    t = nc.createVariable("time", "f8", ("time",))
    t.units = "milliseconds since 1970-01-01T00:00:00Z"
    t0 = datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() * 1000
    t[:] = [t0 + i * 60000 for i in range(4)]
    for name, vals in {"proton_density": [5.2, 5.4, FILL, 5.1], "proton_speed": [420.0, 425.0, 418.0, 421.0],
                       "proton_temperature": [85000.0, 86000.0, 84000.0, 85500.0],
                       "proton_vx_gse": [-419.0, -424.0, -417.0, -420.0], "proton_vy_gse": [12.5, 11.8, 13.1, 12.0],
                       "proton_vz_gse": [-3.2, -2.9, -3.4, -3.0]}.items():
        v = nc.createVariable(name, "f4", ("time",))
        v.missing_value = np.float32(FILL)
        v[:] = vals
    nc.variables["proton_density"].valid_min = np.float32(1.0)
    nc.variables["proton_density"].valid_max = np.float32(100.0)
    if component_range is not None:
        for name in ("proton_vx_gse", "proton_vy_gse", "proton_vz_gse"):
            nc.variables[name].valid_min = np.float32(component_range[0])
            nc.variables[name].valid_max = np.float32(component_range[1])
    q = nc.createVariable("overall_quality", "i1", ("time",))
    q[:] = [0, 0, 0, 1]
    nc.flush()
    raw = buf.getvalue()
    nc.close()
    return gzip.compress(raw) if gz else raw


def m1m_bytes(day: date) -> bytes:
    buf = io.BytesIO()
    nc = netcdf_file(buf, "w", version=2)
    nc.createDimension("time", 3)
    t = nc.createVariable("time", "f8", ("time",))
    t.units = "milliseconds since 1970-01-01T00:00:00Z"
    t0 = datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() * 1000
    t[:] = [t0, t0 + 60000, t0 + 120000]
    for name, vals in {"bx_gse": [-2.1, -2.3, -2.0], "by_gse": [1.3, 1.1, 1.4], "bz_gse": [-0.8, -0.9, -0.7],
                       "bt": [2.6, 2.7, 2.5]}.items():
        v = nc.createVariable(name, "f4", ("time",))
        v._FillValue = np.float32(FILL)  # the older CF spelling; masked() honours both
        v[:] = vals
    q = nc.createVariable("overall_quality", "i1", ("time",))
    q[:] = [0, 0, 2]
    nc.flush()
    raw = buf.getvalue()
    nc.close()
    return raw


LISTING = """<html><body><a href="../">Parent</a>
<a href="oe_f1m_dscovr_s20220203000000_e20220203235959_p20220204022204_pub.nc">f</a>
<a href="oe_f1m_dscovr_s20220203000000_e20220203235959_p20220210010101_pub.nc">reprocessed</a>
<a href="oe_m1m_dscovr_s20220203000000_e20220203235959_p20220204020340_pub.nc">m</a>
<a href="oe_f1m_dscovr_s20220204000000_e20220204235959_p20220205020917_pub.nc.gz">f gz</a>
</body></html>"""


def fake_session(files: dict[str, bytes], listings: dict[str, str]) -> MagicMock:
    session = MagicMock()
    session.headers = {}

    def get(url, timeout=None):
        r = MagicMock()
        r.url = url
        if url in listings:
            r.status_code, r.text = 200, listings[url]
        elif url in files:
            r.status_code, r.content = 200, files[url]
            r.raise_for_status.return_value = None
        else:
            r.status_code, r.text = 404, "not found"
        return r

    session.get.side_effect = get
    return session


class TestListing:
    def test_parse_listing_and_newest_per_day(self):
        files = parse_listing(LISTING, "https://mirror.example/dscovr/2022/02/")
        assert len(files) == 4
        assert {f.product for f in files} == {"f1m", "m1m"}
        best = newest_per_day(files)
        f = best[("f1m", date(2022, 2, 3))]
        assert f.processed == datetime(2022, 2, 10, 1, 1, 1, tzinfo=timezone.utc)  # the reprocessed file wins
        assert f.url.endswith("p20220210010101_pub.nc")
        assert best[("f1m", date(2022, 2, 4))].url.endswith(".nc.gz")

    def test_listing_without_files_is_empty(self):
        assert parse_listing("<html>nothing here</html>", "https://x/") == []


class TestNetcdf:
    def test_reads_plain_and_gzipped_netcdf3(self):
        for raw in (f1m_bytes(date(2022, 2, 3)), f1m_bytes(date(2022, 2, 3), gz=True)):
            v = read_netcdf(raw)
            assert {"time", "proton_density", "overall_quality"} <= set(v)
            times = decode_times(v["time"])
            assert times[0] == datetime(2022, 2, 3, tzinfo=timezone.utc)
            assert times[1] == datetime(2022, 2, 3, 0, 1, tzinfo=timezone.utc)
            dens = masked(v["proton_density"], 4)
            assert np.isnan(dens[2]) and dens[0] == pytest.approx(5.2, rel=1e-6)

    def test_rejects_non_netcdf(self):
        with pytest.raises(PacketParseError):
            read_netcdf(b"<html>error page</html>")

    def test_valid_range_and_seconds_units(self):
        var = NcVariable(np.array([1.0, 50.0, 500.0]), {"valid_min": 0.0, "valid_max": 100.0})
        out = masked(var, 3)
        assert out[0] == 1.0 and out[1] == 50.0 and np.isnan(out[2])
        t = decode_times(NcVariable(np.array([0.0, 86400.0]), {"units": "seconds since 2020-01-01 00:00:00"}))
        assert t[1] == datetime(2020, 1, 2, tzinfo=timezone.utc)
        with pytest.raises(PacketParseError):
            decode_times(NcVariable(np.array([0.0]), {"units": "fortnights since 2020-01-01"}))

    def test_signed_component_with_the_speed_range_keeps_negative_values(self):
        # NOAA's 2016-2019 f1m files put the bulk speed's range on proton_vx/vy/vz_gse (EXP-026)
        var = NcVariable(np.array([-420.0, 12.5, FILL, -1200.0, 1500.0]),
                         {"valid_min": 189.0, "valid_max": 1111.0, "missing_value": FILL})
        assert np.isnan(masked(var, 5)[:2]).all()  # the range as written blanks real components
        out = masked(var, 5, signed=True)
        assert out[0] == -420.0 and out[1] == 12.5
        assert np.isnan(out[2:]).all()  # fill, and sizes beyond 1111 km/s
        # a range that already allows negative values is applied as written
        sym = NcVariable(np.array([-420.0, -1200.0]), {"valid_min": -1111.0, "valid_max": 1111.0})
        out = masked(sym, 2, signed=True)
        assert out[0] == -420.0 and np.isnan(out[1])


class TestIngester:
    def _ingester(self, products=("f1m", "m1m")):
        listing_url = BASE.format(y=2022, m=2)
        files = {
            listing_url + "oe_f1m_dscovr_s20220203000000_e20220203235959_p20220210010101_pub.nc": f1m_bytes(date(2022, 2, 3)),
            listing_url + "oe_f1m_dscovr_s20220203000000_e20220203235959_p20220204022204_pub.nc": b"stale file",
            listing_url + "oe_m1m_dscovr_s20220203000000_e20220203235959_p20220204020340_pub.nc": m1m_bytes(date(2022, 2, 3)),
            listing_url + "oe_f1m_dscovr_s20220204000000_e20220204235959_p20220205020917_pub.nc.gz":
                f1m_bytes(date(2022, 2, 4), gz=True),
        }
        session = fake_session(files, {listing_url: LISTING})
        return NCEIDscovrIngester(products, bases=(BASE,), session=session), session

    def test_packets_have_the_cdaweb_keys_and_derived_thermal_speed(self):
        ing, _ = self._ingester(("f1m",))
        start = datetime(2022, 2, 3, tzinfo=timezone.utc)
        packets = list(ing.fetch_packets(SPACECRAFT_DSCOVR, start, datetime(2022, 2, 4, tzinfo=timezone.utc)))
        assert len(packets) == 4  # one day only; the 4th of February is outside the window
        p = packets[0].parameters
        assert p["data_type"] == "plasma" and p["archive_dataset"] == "NCEI_DSCOVR_F1M"
        assert p["proton_density_n_cc"] == pytest.approx(5.2, rel=1e-6)
        assert p["thermal_speed_km_s"] == pytest.approx(37.46, abs=0.05)  # sqrt(2kT/m) at 85,000 K, as CDAWeb
        assert [x.parameters["data_quality_flag"] for x in packets] == [0, 0, 0, 1]
        assert packets[0].timestamp == start

    def test_both_products_and_corpus_write(self, tmp_path):
        ing, _ = self._ingester()
        start, end = datetime(2022, 2, 3, tzinfo=timezone.utc), datetime(2022, 2, 5, tzinfo=timezone.utc)
        packets = list(ing.fetch_packets(SPACECRAFT_DSCOVR, start, end))
        assert sum(p.parameters["data_type"] == "plasma" for p in packets) == 8
        assert sum(p.parameters["data_type"] == "magnetic" for p in packets) == 2  # one minute flagged error
        reports = write_partitioned_parquet(packets, tmp_path)
        # plasma: per day 1 fill (density) + 1 bad quality dropped -> 2 of 4 kept, twice
        assert reports["plasma"].rows_written == 4
        assert reports["plasma"].rows_dropped_fill == 2 and reports["plasma"].rows_dropped_dqf == 2
        assert reports["mag"].rows_written == 2

    @pytest.mark.parametrize("component_range", [(189.0, 1111.0), (169.0, 1516.0), (-1111.0, 1111.0)])
    def test_files_from_every_year_keep_their_plasma(self, tmp_path, component_range):
        """2016-2019 files carry the speed's range on the velocity components; later ones -1111 to 1111."""
        listing_url = BASE.format(y=2017, m=6)
        name = "oe_f1m_dscovr_s20170615000000_e20170615235959_p20170617042517_pub.nc"
        files = {listing_url + name: f1m_bytes(date(2017, 6, 15), component_range=component_range)}
        listing = f'<html><head><title>Index of /dscovr/2017/06</title></head><a href="{name}">f</a></html>'
        ing = NCEIDscovrIngester(("f1m",), bases=(BASE,), session=fake_session(files, {listing_url: listing}))
        start = datetime(2017, 6, 15, tzinfo=timezone.utc)
        packets = list(ing.fetch_packets(SPACECRAFT_DSCOVR, start, start + timedelta(days=1)))
        assert packets[0].parameters["vx_gse_km_s"] == pytest.approx(-419.0)
        report = write_partitioned_parquet(packets, tmp_path)["plasma"]
        assert report.rows_written == 2  # 1 fill (density) and 1 suspect minute dropped, as in a 2022 file
        assert report.rows_dropped_fill == 1

    def test_a_failed_download_tries_the_same_file_on_the_other_mirrors(self):
        first, second = "https://a.example/dscovr/{y:04d}/{m:02d}/", "https://b.example/dscovr/{y:04d}/{m:02d}/"
        name = "oe_f1m_dscovr_s20220203000000_e20220203235959_p20220210010101_pub.nc"
        listing = f'<html><head><title>Index of /dscovr/2022/02</title></head><a href="{name}">f</a></html>'
        served = {second.format(y=2022, m=2) + name: f1m_bytes(date(2022, 2, 3))}
        calls = []

        def get(url, timeout=None):
            calls.append(url)
            if url == first.format(y=2022, m=2) + name:
                raise requests.ConnectionError("connection reset by peer")
            r = MagicMock()
            r.url = url
            if url == first.format(y=2022, m=2):
                r.status_code, r.text = 200, listing
            elif url in served:
                r.status_code, r.content = 200, served[url]
            else:
                r.status_code, r.text = 404, "not found"
            return r

        session = MagicMock()
        session.headers = {}
        session.get.side_effect = get
        ing = NCEIDscovrIngester(("f1m",), bases=(first, second), session=session)
        start = datetime(2022, 2, 3, tzinfo=timezone.utc)
        assert len(list(ing.fetch_packets(SPACECRAFT_DSCOVR, start, start + timedelta(days=1)))) == 4
        assert calls[-1] == second.format(y=2022, m=2) + name
        served.clear()  # now no mirror has it: one error naming every mirror tried
        ing._listings.clear()
        with pytest.raises(DataSourceUnavailableError, match="b.example"):
            list(ing.fetch_packets(SPACECRAFT_DSCOVR, start, start + timedelta(days=1)))

    def test_listing_is_fetched_once_per_month(self):
        ing, session = self._ingester(("f1m",))
        start, end = datetime(2022, 2, 3, tzinfo=timezone.utc), datetime(2022, 2, 5, tzinfo=timezone.utc)
        list(ing.fetch_packets(SPACECRAFT_DSCOVR, start, end))
        listing_calls = [c for c in session.get.call_args_list if c.args[0].endswith("/02/")]
        assert len(listing_calls) == 1

    def test_month_without_files_is_empty_and_unreachable_raises(self):
        session = fake_session({}, {BASE.format(y=2030, m=1): "<html></html>"})
        ing = NCEIDscovrIngester(bases=(BASE,), session=session)
        assert ing.month_files(2030, 1) == []
        broken = MagicMock()
        broken.headers = {}
        import requests
        broken.get.side_effect = requests.ConnectionError("down")
        with pytest.raises(DataSourceUnavailableError):
            NCEIDscovrIngester(bases=(BASE,), session=broken).month_files(2022, 2)

    def test_a_page_without_files_falls_through_to_the_next_mirror(self):
        # NOAA's old address now answers 200 with a browser app and no file names; the next mirror has the files.
        other = "https://mirror2.example/dscovr/{y:04d}/{m:02d}/"
        session = fake_session({}, {BASE.format(y=2022, m=2): "<html>archive app</html>",
                                    other.format(y=2022, m=2): LISTING})
        files = NCEIDscovrIngester(bases=(BASE, other), session=session).month_files(2022, 2)
        assert len(files) == 4 and all(f.url.startswith("https://mirror2.example/") for f in files)

    def test_an_empty_folder_listing_ends_the_search(self):
        # A mirror's own "Index of" page without files means the month has none; the other mirrors are not asked.
        other = "https://mirror2.example/dscovr/{y:04d}/{m:02d}/"
        session = fake_session({}, {BASE.format(y=2026, m=5): "<html><title>Index of /sdb/dscovr/2026/05</title>"
                                                              "<a href='../'>Parent Directory</a></html>",
                                    other.format(y=2026, m=5): LISTING})
        assert NCEIDscovrIngester(bases=(BASE, other), session=session).month_files(2026, 5) == []
        assert [c.args[0] for c in session.get.call_args_list] == [BASE.format(y=2026, m=5)]

    def test_default_mirrors_are_the_nasa_sdb_hosts(self):
        from src.chronoscope.ingestion.ncei_dscovr import DEFAULT_BASES

        assert all("/sdb/dscovr/" in b and b.startswith("https://") for b in DEFAULT_BASES)
        assert DEFAULT_BASES[0].format(y=2022, m=2) == "https://soho.nascom.nasa.gov/sdb/dscovr/2022/02/"

    def test_rejects_unknown_product(self):
        with pytest.raises(ValueError):
            NCEIDscovrIngester(("fc1",))
