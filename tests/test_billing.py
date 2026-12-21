from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from pumpwatch.synthetic import billing
from pumpwatch.synthetic.stations import STATIONS


def _meter():
    idx = pd.date_range("2025-04-01", "2025-05-01", freq="15min", tz="Europe/Lisbon",
                        inclusive="left").tz_convert("UTC")
    return pd.DataFrame({"interval_start_utc": idx, "kwh": 10.0, "kvarh": 2.0,
                         "reading_type": "R"}), pd.Series(50.0, index=idx)


def test_clean_invoice_adds_up():
    meter, omie = _meter()
    st = STATIONS[5]                            # EE06: no billing errors in April
    inv = billing.invoices_for_station(st, meter, omie, date(2025, 4, 1), date(2025, 4, 30))[0]
    lines = sum(ln["amount"] for ln in inv["lines"])
    assert abs(lines - inv["subtotal"]) < 0.01
    assert abs(inv["subtotal"] + inv["vat_amount"] - inv["total"]) < 0.01
    energy = sum(ln["quantity"] for ln in inv["lines"] if ln["line_type"] == "active_energy")
    assert abs(energy - meter["kwh"].sum()) < 1


def test_omie_parser_handles_hourly_and_quarter_hourly(tmp_path: Path):
    hourly = tmp_path / "marginalpdbcpt_20250101.1"
    hourly.write_text("MARGINALPDBCPT;\n" + "".join(
        f"2025;01;01;{h};{h}.0;{h}.0;\n" for h in range(1, 25)) + "*\n")
    qh = tmp_path / "marginalpdbcpt_20251115.1"
    qh.write_text("MARGINALPDBCPT;\n" + "".join(
        f"2025;11;15;{q};{q}.0;{q}.0;\n" for q in range(1, 97)) + "*\n")
    s = billing.omie_series([hourly, qh])
    assert len(s) == 96 * 2
    # 1 Jan 00:00 CET = 31 Dec 23:00 UTC; the hourly price fills four quarter hours
    first = s[pd.Timestamp("2024-12-31 23:00", tz="UTC"):pd.Timestamp("2024-12-31 23:45", tz="UTC")]
    assert np.allclose(first.to_numpy(), 1.0)
