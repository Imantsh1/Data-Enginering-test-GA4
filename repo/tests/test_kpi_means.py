"""Weighted / unweighted means and 7-day rolling conversion (kpis.py) — no BigQuery access."""
import pytest

from repo.src.kpis import rolling_7d_conversion, simple_mean, weighted_mean


# --- simple_mean ---------------------------------------------------------------------------

def test_simple_mean():
    assert simple_mean([1, 2, 3, 4]) == 2.5


def test_simple_mean_empty_is_zero():
    assert simple_mean([]) == 0.0


# --- weighted_mean -------------------------------------------------------------------------

def test_weighted_mean():
    assert weighted_mean([10, 20], [3, 1]) == pytest.approx(12.5)


def test_equal_weights_give_simple_mean():
    values = [0.01, 0.05, 0.2]
    assert weighted_mean(values, [7, 7, 7]) == pytest.approx(simple_mean(values))


def test_zero_total_weight_is_zero():
    assert weighted_mean([1, 2], [0, 0]) == 0.0


def test_zero_weight_value_is_ignored():
    assert weighted_mean([5, 1000], [2, 0]) == 5


def test_session_weighted_rate_equals_ratio_of_sums():
    """The whole point of KPI 1: sum(orders)/sum(sessions) == mean of rates weighted by sessions."""
    orders = [30, 2, 0]
    sessions = [1000, 10, 50]
    rates = [o / s for o, s in zip(orders, sessions)]
    assert weighted_mean(rates, sessions) == pytest.approx(sum(orders) / sum(sessions))


def test_simple_mean_of_rates_differs_when_small_segments_are_extreme():
    """A tiny channel with an extreme rate pulls the unweighted mean, not the global rate."""
    orders, sessions = [10, 5], [1000, 10]
    rates = [o / s for o, s in zip(orders, sessions)]
    global_rate = sum(orders) / sum(sessions)
    assert global_rate == pytest.approx(15 / 1010)
    assert simple_mean(rates) == pytest.approx((0.01 + 0.5) / 2)
    assert simple_mean(rates) > 10 * global_rate


def test_order_weighted_aov_equals_ratio_of_sums():
    revenue, orders = [1000.0, 90.0], [10, 1]
    aov = [r / o for r, o in zip(revenue, orders)]
    assert weighted_mean(aov, orders) == pytest.approx(sum(revenue) / sum(orders))


def test_quantity_weighted_price():
    """KPI 3: a cheap item sold in bulk pulls the weighted price down."""
    prices, quantities = [2.0, 50.0], [100, 1]
    assert simple_mean(prices) == 26.0
    assert weighted_mean(prices, quantities) == pytest.approx((200 + 50) / 101)


# --- rolling_7d_conversion -----------------------------------------------------------------

def _days(n, orders=1, sessions=100):
    return [(f"2020-11-{i + 1:02d}", orders, sessions) for i in range(n)]


def test_rolling_constant_series_both_methods_agree():
    out = rolling_7d_conversion(_days(10))
    assert all(r["rolling_7d_weighted_cr"] == pytest.approx(0.01) for r in out)
    assert all(r["abs_diff"] == 0 for r in out)


def test_rolling_window_is_seven_days():
    rows = [(f"d{i}", i, 100) for i in range(10)]
    out = rolling_7d_conversion(rows)
    # day index 9: window = days 3..9 -> orders 3+...+9 = 42, sessions 700
    assert out[9]["rolling_7d_weighted_cr"] == pytest.approx(42 / 700, abs=1e-6)


def test_first_days_use_a_partial_window():
    out = rolling_7d_conversion([("d0", 1, 100), ("d1", 3, 100)])
    assert out[0]["rolling_7d_weighted_cr"] == pytest.approx(0.01)
    assert out[1]["rolling_7d_weighted_cr"] == pytest.approx(0.02)


def test_weighted_and_simple_diverge_on_low_traffic_day():
    rows = _days(6, orders=10, sessions=1000) + [("2020-11-07", 1, 2)]
    last = rolling_7d_conversion(rows)[-1]
    assert last["rolling_7d_weighted_cr"] == pytest.approx(61 / 6002, abs=1e-6)
    assert last["rolling_7d_simple_cr"] == pytest.approx((6 * 0.01 + 0.5) / 7, abs=1e-6)
    assert last["abs_diff"] > 0.05


def test_zero_session_day_does_not_crash():
    out = rolling_7d_conversion([("d0", 0, 0), ("d1", 1, 100)])
    assert out[0]["daily_cr"] == 0.0
    assert out[1]["rolling_7d_weighted_cr"] == pytest.approx(0.01)


def test_empty_input():
    assert rolling_7d_conversion([]) == []
