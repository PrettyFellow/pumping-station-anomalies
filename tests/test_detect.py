import numpy as np
import pandas as pd

from pumpwatch.detect.operational import robust_z, to_events


def _days(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2025-01-01", periods=n, freq="D")


def test_step_change_is_flagged_and_does_not_become_baseline():
    rng = np.random.default_rng(0)
    x = pd.Series(1 + rng.normal(0, 0.01, 200), index=_days(200))
    x.iloc[100:180] += 0.2                     # long incident: 80 days
    sc = robust_z(x, lambda v, b, z, r: z > 5, smooth=1)
    assert sc["flag"].iloc[100:180].mean() > 0.95   # still flagged at the end
    assert sc["flag"].iloc[:100].sum() <= 2


def test_to_events_bridges_small_gaps_and_drops_short_runs():
    idx = _days(20)
    f = pd.Series(False, index=idx)
    f.iloc[2:6] = True
    f.iloc[7:10] = True        # gap of 1 day -> same event
    f.iloc[15] = True          # single day -> too short
    ev = to_events(f, min_days=3, max_gap=1)
    assert ev == [(idx[2], idx[9])]
