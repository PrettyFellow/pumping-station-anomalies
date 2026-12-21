import pandas as pd

from pumpwatch.tariffs import classify


def _p(ts: str) -> str:
    return classify(pd.DatetimeIndex([pd.Timestamp(ts, tz="Europe/Lisbon")]))[0]


def test_winter_weekday_peaks():
    assert _p("2025-01-15 10:00") == "P"
    assert _p("2025-01-15 19:00") == "P"
    assert _p("2025-01-15 13:00") == "C"
    assert _p("2025-01-15 03:00") == "SV"


def test_summer_weekday_has_single_morning_peak():
    assert _p("2025-07-16 09:15") == "P"
    assert _p("2025-07-16 12:15") == "C"
    assert _p("2025-07-16 19:00") == "C"


def test_weekends_have_no_peak():
    sat = pd.date_range("2025-03-08", periods=96, freq="15min", tz="Europe/Lisbon")
    sun = pd.date_range("2025-03-09", periods=96, freq="15min", tz="Europe/Lisbon")
    assert "P" not in set(classify(sat)) and "P" not in set(classify(sun))
    assert set(classify(sun)) == {"VN", "SV"}


def test_dst_day_switches_schedule():
    # 30 March 2025: clocks go forward at 01:00 UTC; Monday 31st uses the summer cycle
    assert _p("2025-03-31 09:20") == "P"
    assert _p("2025-03-28 09:20") == "C"     # winter: ponta starts 09:30
