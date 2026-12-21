"""Supplier invoices computed from the grid meter load curve, the contract and OMIE prices.

SYNTHETIC DATA. The tariff structure (ERSE weekly cycle, contracted power, peak-hour power,
reactive energy, excise tax, VAT) follows how Portuguese medium-voltage supplies are billed;
the prices are illustrative. Prices of OMIE-indexed contracts use the REAL OMIE day-ahead
price of each quarter hour. Billing errors from stations.BILLING_ERRORS are injected.
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from pumpwatch.synthetic.stations import (
    ACCESS_TARIFF,
    BILLING_ERRORS,
    CONTRACTED_POWER_PRICE,
    CONTRACTS,
    FIXED_ENERGY_PRICE,
    IEC_RATE,
    INDEX_LOSS_FACTOR,
    INDEX_MARGIN,
    PEAK_POWER_PRICE,
    REACTIVE_PRICE,
    VAT_RATE,
    ContractVersion,
    Station,
)
from pumpwatch.tariffs import PERIODS, classify

TZ = "Europe/Lisbon"


def contract_on(cpe: str, day: date) -> ContractVersion:
    for c in CONTRACTS:
        if c.cpe == cpe and c.valid_from <= day and (c.valid_to is None or day < c.valid_to):
            return c
    raise LookupError(f"no contract for {cpe} on {day}")


def _price_lines(meter: pd.DataFrame, contract: ContractVersion) -> dict[str, float]:
    """Unit price per tariff period (EUR/kWh) for the energy in `meter`."""
    if contract.pricing == "fixed":
        return dict(FIXED_ENERGY_PRICE)
    prices = {}
    for p in PERIODS:
        m = meter[meter["tariff_period"] == p]
        kwh = m["kwh"].sum()
        omie = (m["kwh"] * m["omie_eur_mwh"]).sum() / kwh if kwh > 0 else m["omie_eur_mwh"].mean()
        prices[p] = omie / 1000 * INDEX_LOSS_FACTOR + INDEX_MARGIN + ACCESS_TARIFF[p]
    return prices


def _invoice(st: Station, meter: pd.DataFrame, p_start: date, p_end: date,
             contract: ContractVersion, errors: dict[str, float],
             adjustment: dict[str, tuple[float, float]] | None = None) -> dict:
    """One invoice as a neutral dict; generate.py renders it in the supplier's format."""
    m = meter[(meter["local_date"] >= p_start) & (meter["local_date"] <= p_end)]
    days = (p_end - p_start).days + 1
    kwh = {p: float(m.loc[m["tariff_period"] == p, "kwh"].sum()) for p in PERIODS}
    prices = _price_lines(m, contract)
    reading_type = "real"

    if "estimated_reading" in errors:
        reading_type = "estimated"
        kwh = {p: v * (1 + errors["estimated_reading"]) for p, v in kwh.items()}
    if "wrong_tariff_split" in errors:
        moved = kwh["VN"] * errors["wrong_tariff_split"]
        kwh["VN"] -= moved
        kwh["P"] += moved
    if "energy_mismatch" in errors:
        kwh = {p: v * (1 + errors["energy_mismatch"]) for p, v in kwh.items()}
    if "price_mismatch" in errors:
        if contract.pricing == "fixed":
            prices["C"] += errors["price_mismatch"]
        else:
            prices = {p: v + errors["price_mismatch"] for p, v in prices.items()}

    lines = []
    for p in PERIODS:
        lines.append({"line_type": "active_energy", "tariff_period": p, "unit": "kWh",
                      "quantity": round(kwh[p], 1), "unit_price": round(prices[p], 6)})
    if adjustment:
        for p, (q, price) in adjustment.items():
            lines.append({"line_type": "adjustment", "tariff_period": p, "unit": "kWh",
                          "quantity": round(q, 1), "unit_price": round(price, 6)})
    billed_kw = contract.contracted_power_kw
    if "contracted_power_not_updated" in errors:
        billed_kw = 250.0
    lines.append({"line_type": "contracted_power", "tariff_period": None, "unit": "kW.day",
                  "quantity": round(billed_kw * days, 1), "unit_price": CONTRACTED_POWER_PRICE})
    peak_hours = (m["tariff_period"] == "P").sum() / 4
    peak_kw = kwh["P"] / peak_hours if peak_hours else 0.0
    lines.append({"line_type": "peak_hour_power", "tariff_period": "P", "unit": "kW.day",
                  "quantity": round(peak_kw * days, 1), "unit_price": PEAK_POWER_PRICE})
    outside_vazio = m["tariff_period"].isin(["P", "C"])
    kvarh_free = 0.3 * m.loc[outside_vazio, "kwh"].sum()
    kvarh_billable = max(0.0, m.loc[outside_vazio, "kvarh"].sum() - kvarh_free)
    lines.append({"line_type": "reactive_energy", "tariff_period": None, "unit": "kvarh",
                  "quantity": round(kvarh_billable, 1), "unit_price": REACTIVE_PRICE})
    energy_total = sum(kwh.values()) + sum(q for q, _ in (adjustment or {}).values())
    lines.append({"line_type": "excise_tax", "tariff_period": None, "unit": "kWh",
                  "quantity": round(energy_total, 1), "unit_price": IEC_RATE})
    for ln in lines:
        ln["amount"] = round(ln["quantity"] * ln["unit_price"], 2)

    subtotal = round(sum(ln["amount"] for ln in lines), 2)
    vat = round(subtotal * VAT_RATE, 2)
    total = round(subtotal + vat, 2)
    if "arithmetic_error" in errors:
        total = round(total + 137.40, 2)        # a phantom amount nobody can explain
    return {
        "station_code": st.station_code, "cpe": st.cpe, "supplier_code": contract.supplier_code,
        "contract_id": contract.contract_id, "period_start": p_start, "period_end": p_end,
        "issue_date": p_end + timedelta(days=8), "reading_type": reading_type,
        "lines": lines, "subtotal": subtotal, "vat_rate": VAT_RATE, "vat_amount": vat,
        "total": total,
    }


def invoices_for_station(st: Station, meter: pd.DataFrame, omie: pd.Series,
                         start: date, end: date) -> list[dict]:
    """Monthly invoices for one delivery point, errors included."""
    meter = meter.copy()
    local = meter["interval_start_utc"].dt.tz_convert(TZ)
    meter["local_date"] = local.dt.date
    meter["tariff_period"] = classify(pd.DatetimeIndex(local))
    meter["omie_eur_mwh"] = omie.reindex(meter["interval_start_utc"]).to_numpy()
    meter["omie_eur_mwh"] = meter["omie_eur_mwh"].fillna(meter["omie_eur_mwh"].mean())

    errs = [e for e in BILLING_ERRORS if e.station_code == st.station_code]
    out: list[dict] = []
    pending_adjust: dict[str, tuple[float, float]] | None = None
    for month_start in pd.date_range(start, end, freq="MS").date:
        month_end = (pd.Timestamp(month_start) + pd.offsets.MonthEnd(0)).date()
        ym = f"{month_start:%Y-%m}"
        e = {x.error_type: x.magnitude for x in errs if x.month == ym}
        if "missing_invoice" in e:
            continue
        p_start = month_start
        if "period_overlap" in e:
            p_start = month_start - timedelta(days=6)    # re-bills the last days of last month
        contract = contract_on(st.cpe, month_start)
        inv = _invoice(st, meter, p_start, month_end, contract, e, pending_adjust)
        pending_adjust = None
        if "estimated_reading" in e:
            # next month the real reading arrives: bill the difference
            true = _invoice(st, meter, p_start, month_end, contract, {})
            pending_adjust = {}
            for t_ln, e_ln in zip(true["lines"][:4], inv["lines"][:4], strict=True):
                pending_adjust[t_ln["tariff_period"]] = (
                    t_ln["quantity"] - e_ln["quantity"], e_ln["unit_price"])
        inv["_errors"] = sorted(e)
        out.append(inv)
        if "duplicate_invoice" in e:
            dup = dict(inv)
            dup["issue_date"] = inv["issue_date"] + timedelta(days=21)
            dup["_duplicate"] = True
            out.append(dup)
    return out


def omie_series(omie_files: list) -> pd.Series:
    """Parse OMIE daily files into a 15-minute EUR/MWh series indexed by UTC interval start.

    Files list the price per period of the Spanish/Portuguese market day (CET/CEST).
    Hourly files (23/24/25 periods) are spread over their four quarter hours.
    """
    rows = []
    for f in omie_files:
        lines = [ln for ln in f.read_text(encoding="latin-1").splitlines()
                 if ln and ln[0].isdigit()]
        n = len(lines)
        minutes = 15 if n > 30 else 60
        for ln in lines:
            y, mo, d, per, price = ln.split(";")[:5]
            day_start = pd.Timestamp(int(y), int(mo), int(d), tz="Europe/Madrid")
            t0 = day_start.tz_convert("UTC") + pd.Timedelta(minutes=(int(per) - 1) * minutes)
            for q in range(minutes // 15):
                rows.append((t0 + pd.Timedelta(minutes=15 * q), float(price)))
    if not rows:
        return pd.Series(dtype=float)
    s = pd.Series(dict(rows)).sort_index()
    return s[~s.index.duplicated()]


def synthetic_omie(index: pd.DatetimeIndex, rng: np.random.Generator) -> pd.Series:
    """Fallback when OMIE cannot be reached: a plausible daily-shaped price, clearly fake."""
    hour = index.tz_convert(TZ).hour.to_numpy()
    base = 70 + 25 * np.sin(2 * np.pi * (hour - 14) / 24) - 30 * ((hour >= 11) & (hour <= 16))
    return pd.Series(np.clip(base + rng.normal(0, 8, len(index)), -5, None), index=index)
