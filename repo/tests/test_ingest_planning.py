"""Planning of the days to load (ingest.py) — no BigQuery access."""
from datetime import date

import pytest

from repo.src.ingest import compute_missing_dates, date_range, from_unix_day, to_unix_day


def test_date_range_is_inclusive_and_formatted():
    assert date_range(date(2020, 11, 1), date(2020, 11, 3)) == ["20201101", "20201102", "20201103"]


def test_full_period_has_92_days():
    days = date_range(date(2020, 11, 1), date(2021, 1, 31))
    assert len(days) == 92
    assert days[0] == "20201101" and days[-1] == "20210131"


def test_date_range_crosses_year_boundary():
    assert date_range(date(2020, 12, 31), date(2021, 1, 1)) == ["20201231", "20210101"]


def test_inverted_range_returns_nothing():
    assert date_range(date(2020, 11, 5), date(2020, 11, 1)) == []


def test_nothing_loaded_yet_loads_everything():
    assert compute_missing_dates(date(2020, 11, 1), date(2020, 11, 3), set()) == [
        "20201101", "20201102", "20201103",
    ]


def test_only_missing_days_are_loaded():
    existing = {"20201101", "20201103"}
    assert compute_missing_dates(date(2020, 11, 1), date(2020, 11, 4), existing) == ["20201102", "20201104"]


def test_second_run_is_a_no_op():
    """Idempotence at planning level: once every day is present, nothing is planned."""
    start, end = date(2020, 11, 1), date(2021, 1, 31)
    first_run = compute_missing_dates(start, end, set())
    assert compute_missing_dates(start, end, set(first_run)) == []


def test_existing_days_outside_range_are_ignored():
    assert compute_missing_dates(date(2020, 11, 1), date(2020, 11, 2), {"20210115"}) == ["20201101", "20201102"]


def test_result_is_sorted_chronologically():
    days = compute_missing_dates(date(2020, 11, 25), date(2020, 12, 5), {"20201130"})
    assert days == sorted(days)


@pytest.mark.parametrize("day, unix_day", [("19700101", 0), ("20201101", 18567), ("20210131", 18658)])
def test_unix_day_conversion(day, unix_day):
    assert to_unix_day(day) == unix_day
    assert from_unix_day(unix_day) == day


def test_partition_range_covers_the_whole_export():
    """The raw table is range-partitioned on [18500, 19000): every day of the export must fit."""
    for day in date_range(date(2020, 11, 1), date(2021, 1, 31)):
        assert 18500 <= to_unix_day(day) < 19000
