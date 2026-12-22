"""Tests for UK shows saying Series by default: python3 scripts/test_uk_series.py
His choice in Show settings (Season or Series) wins; with none made, TMDB's origin country GB means Series. No server or TMDB."""
import os
import sys
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import main as M  # noqa: E402

fails = []


def check(label, got, want):
    if got != want:
        fails.append(label)
        print("FAIL", label, "got", got, "want", want)


uk, us = {"tmdb_info": {"origin_country": ["GB"]}}, {"tmdb_info": {"origin_country": ["US"]}}
check("UK, no choice: Series", M.use_series(1, dict(uk)), True)
check("US, no choice: Season", M.use_series(1, dict(us)), False)
check("no TMDB answer yet: Season", M.use_series(1, {}), False)
check("co-production listing GB among others", M.use_series(1, {"tmdb_info": {"origin_country": ["US", "GB"]}}), True)
check("UK, chose Season: Season", M.use_series(1, {**uk, "series_word": False}), False)
check("US, chose Series: Series", M.use_series(1, {**us, "series_word": True}), True)
check("null (automatic) follows the country", M.use_series(1, {**uk, "series_word": None}), True)
check("Miniseries on a UK show: not Series", M.use_series(1, {**uk, "series_word": "mini"}), False)
check("Miniseries on a US show: not Series", M.use_series(1, {**us, "series_word": "mini"}), False)
check("Miniseries never asks TMDB (no info kept: answers at once)", M.use_series(1, {"series_word": "mini"}, fetch=True), False)
check("season_mode: Miniseries", M.season_mode(1, {**uk, "series_word": "mini"}), "mini")
check("season_mode: UK automatic", M.season_mode(1, dict(uk)), True)
check("season_mode: chose Season", M.season_mode(1, {**uk, "series_word": False}), False)
print("FAILED: " + ", ".join(fails) if fails else "UK series: all passed")
sys.exit(1 if fails else 0)
