"""Backfill script: picking the data source (CDAWeb, CDAWeb + NOAA f1m after 2019, or NOAA files only)."""

import importlib.util
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.chronoscope.ingestion.ncei_dscovr import NCEIDscovrIngester
from src.chronoscope.ingestion.noaa_dscovr_archive import NOAADscovrArchiveIngester

_SPEC = importlib.util.spec_from_file_location(
    "build_dscovr_corpus", Path(__file__).resolve().parents[2] / "scripts" / "build_dscovr_corpus.py")
backfill = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = backfill  # dataclasses in the script look their module up here
_SPEC.loader.exec_module(backfill)


def test_cli_accepts_the_source_options(tmp_path):
    a = backfill.build_arg_parser().parse_args(
        ["--source", "ncei", "--post-2019-plasma", "ncei", "--ncei-cache", str(tmp_path)])
    assert (a.source, a.post_2019_plasma, a.ncei_cache) == ("ncei", "ncei", tmp_path)
    d = backfill.build_arg_parser().parse_args([])
    assert (d.source, d.post_2019_plasma, d.ncei_cache) == ("cdaweb", "none", None)


def test_make_ingester_per_source(tmp_path):
    ncei = backfill.make_ingester("ncei", "none", 30, tmp_path)
    assert isinstance(ncei, NCEIDscovrIngester) and ncei.products == ("f1m", "m1m") and ncei.cache_dir == tmp_path
    plain = backfill.make_ingester("cdaweb", "none", 30)
    assert isinstance(plain, NOAADscovrArchiveIngester) and plain.plasma_after_h1_fc is None
    mixed = backfill.make_ingester("cdaweb", "ncei", 30)
    assert isinstance(mixed.plasma_after_h1_fc, NCEIDscovrIngester)
    assert mixed.plasma_after_h1_fc.products == ("f1m",)
    with pytest.raises(ValueError):
        backfill.make_ingester("omni", "none", 30)


def test_plasma_is_expected_after_2019_only_with_noaa_files():
    late = datetime(2022, 2, 3, tzinfo=timezone.utc)
    early = datetime(2018, 2, 3, tzinfo=timezone.utc)
    assert backfill._expects_plasma(early) and not backfill._expects_plasma(late)
    assert backfill._expects_plasma(late, post_2019=True)


def test_dry_run_with_noaa_files_fetches_nothing(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a dry run must not build an ingester")

    monkeypatch.setattr(backfill, "make_ingester", boom)
    code = backfill.run_backfill(tmp_path, datetime(2022, 2, 3, tzinfo=timezone.utc),
                                 datetime(2022, 2, 6, tzinfo=timezone.utc), max_retries=1, backoff=0.0,
                                 retry_failed=False, dry_run=True, timeout_seconds=5, source="ncei")
    assert code == 0
