"""Write the synthetic operational sources into the landing zone, in each system's own format.

landing/
  assets/stations.csv, pumps.csv          asset register export
  contracts/contracts.csv                 commercial system export (versioned contracts)
  datalogger/vendor_a/<station>/<station>_<YYYY-MM>.csv
      semicolon CSV, decimal comma, logger clock fixed on winter time (UTC+0 all year),
      wide layout, blocks re-sent after a communication failure (duplicates)
  datalogger/vendor_b/<station>/<station>_<YYYY-MM>.jsonl
      one JSON object per tag and timestamp (epoch ms UTC), flow in L/s, OPC quality codes
  meter/<cpe>_<YYYY-MM>.csv               operator load curve, 15 min, local date + period index
  invoices/ALFA/*.json, invoices/BETA/*.json   two suppliers, two JSON dialects
  ground_truth/incidents.csv, billing_errors.csv   the answers, for evaluation only
"""
from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

from pumpwatch.config import Config
from pumpwatch.synthetic import billing, telemetry
from pumpwatch.synthetic.stations import (
    BILLING_ERRORS,
    CONTRACTS,
    INCIDENTS,
    STATIONS,
    SUPPLIERS,
    Station,
)

log = logging.getLogger(__name__)
MARKER = "_SYNTHETIC_DATA.txt"
PERIOD_PT = {"P": "PONTA", "C": "CHEIAS", "VN": "VAZIO_NORMAL", "SV": "SUPER_VAZIO"}
LINE_PT = {"active_energy": "ENERGIA_ATIVA", "adjustment": "REGULARIZACAO",
           "contracted_power": "POTENCIA_CONTRATADA", "peak_hour_power": "POTENCIA_HORAS_PONTA",
           "reactive_energy": "ENERGIA_REATIVA", "excise_tax": "IEC"}


def _pt_num(x: float, decimals: int = 2) -> str:
    return f"{x:.{decimals}f}".replace(".", ",")


def write_assets(landing: Path) -> None:
    d = landing / "assets"
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{
        "station_code": s.station_code, "station_name": s.station_name,
        "municipality": s.municipality, "latitude": s.latitude, "longitude": s.longitude,
        "datalogger_vendor": s.datalogger_vendor, "tank_area_m2": s.tank_area_m2,
        "static_head_m": s.static_head_m, "cpe": s.cpe, "commissioned": "2008-01-01",
    } for s in STATIONS]).to_csv(d / "stations.csv", index=False)
    pd.DataFrame([{
        "station_code": s.station_code, "pump_code": p, "role_default": (
            "standby" if i == s.n_pumps - 1 else "duty"),
        "rated_flow_m3h": s.pump_rated_flow_m3h, "rated_head_m": s.pump_rated_head_m,
        "rated_efficiency": s.pump_efficiency_bep,
        "motor_kw": round(9.81 * s.pump_rated_flow_m3h / 3600 * s.pump_rated_head_m * 1.3
                          / s.pump_efficiency_bep, 0),
    } for s in STATIONS for i, p in enumerate(s.pump_codes)]).to_csv(d / "pumps.csv", index=False)
    c = landing / "contracts"
    c.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{
        "contract_id": k.contract_id, "cpe": k.cpe, "supplier_code": k.supplier_code,
        "supplier_name": SUPPLIERS[k.supplier_code], "pricing": k.pricing,
        "contracted_power_kw": k.contracted_power_kw, "valid_from": k.valid_from,
        "valid_to": k.valid_to or "",
    } for k in CONTRACTS]).to_csv(c / "contracts.csv", index=False)


def write_vendor_a(st: Station, meas: pd.DataFrame, out: Path, rng: np.random.Generator) -> None:
    """Logger clock on fixed winter time = UTC+0: summer rows look one hour early."""
    df = meas.copy()
    clock = df["ts_utc"].dt.tz_localize(None)         # UTC+0 wall clock
    df.insert(0, "Hora", clock.dt.strftime("%H:%M"))
    df.insert(0, "Data", clock.dt.strftime("%d/%m/%Y"))
    df["month"] = clock.dt.strftime("%Y-%m")
    cols = {"flow_m3h": "Caudal_m3h", "pressure_bar": "Pressao_bar", "level_m": "Nivel_m",
            "power_kw": "Potencia_kW"}
    cols.update({f"run_{p}": p for p in st.pump_codes})
    df = df.rename(columns=cols)
    d = out / st.station_code
    d.mkdir(parents=True, exist_ok=True)
    for month, g in df.groupby("month"):
        g = g.drop(columns=["ts_utc", "month"])
        # after a comm failure the logger re-sends its last buffer: duplicate rows
        for _ in range(2):
            a = int(rng.integers(0, len(g) - 50))
            g = pd.concat([g, g.iloc[a:a + int(rng.integers(5, 40))]])
        with (d / f"{st.station_code}_{month}.csv").open("w", encoding="utf-8", newline="") as fh:
            fh.write(f"# Estacao: {st.station_name}; Logger: A-{st.station_code}; "
                     "Relogio: UTC+0 (hora de inverno)\n")
            g.to_csv(fh, sep=";", decimal=",", index=False)


def write_vendor_b(st: Station, meas: pd.DataFrame, out: Path, rng: np.random.Generator) -> None:
    df = meas.copy()
    ts_ms = ((df["ts_utc"] - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(milliseconds=1)).to_numpy()
    month = df["ts_utc"].dt.strftime("%Y-%m").to_numpy()
    tags = {"FT01.PV": df["flow_m3h"].to_numpy() / 3.6,          # L/s
            "PT01.PV": df["pressure_bar"].to_numpy(),
            "LT01.PV": df["level_m"].to_numpy(),
            "JT01.PV": df["power_kw"].to_numpy()}
    for p in st.pump_codes:
        tags[f"{p}.RUN"] = df[f"run_{p}"].to_numpy()
    d = out / st.station_code
    d.mkdir(parents=True, exist_ok=True)
    handles: dict[str, object] = {}
    try:
        for i in range(len(df)):
            fh = handles.get(month[i])
            if fh is None:
                fh = (d / f"{st.station_code}_{month[i]}.jsonl").open("w", encoding="utf-8")
                handles[month[i]] = fh
            for tag, values in tags.items():
                v, q = float(values[i]), 192
                if rng.random() < 0.0004:             # bad-quality samples from the sensor
                    v, q = -9999.0, 0
                fh.write(json.dumps({"ts": int(ts_ms[i]), "tag": f"{st.station_code}.{tag}",
                                     "v": round(v, 4), "q": q}) + "\n")
    finally:
        for fh in handles.values():
            fh.close()


def write_meter(st: Station, meter: pd.DataFrame, out: Path) -> None:
    """Operator load curve: local date + period number 1..92/96/100 + local end time."""
    df = meter.copy()
    local = df["interval_start_utc"].dt.tz_convert("Europe/Lisbon")
    df["Data"] = local.dt.strftime("%Y-%m-%d")
    df["Periodo"] = df.groupby("Data").cumcount() + 1
    end_local = (df["interval_start_utc"] + pd.Timedelta(minutes=15)).dt.tz_convert(
        "Europe/Lisbon")
    df["Hora"] = np.where(end_local.dt.strftime("%H:%M") == "00:00", "24:00",
                          end_local.dt.strftime("%H:%M"))
    df["month"] = local.dt.strftime("%Y-%m")
    out.mkdir(parents=True, exist_ok=True)
    for month, g in df.groupby("month"):
        g = pd.DataFrame({
            "CPE": st.cpe, "Data": g["Data"], "Periodo": g["Periodo"], "Hora": g["Hora"],
            "Energia_Ativa_kWh": g["kwh"].map(lambda x: _pt_num(x, 3)),
            "Energia_Reativa_kvarh": g["kvarh"].map(lambda x: _pt_num(x, 3)),
            "Tipo_Leitura": g["reading_type"],
        })
        g.to_csv(out / f"{st.cpe}_{month}.csv", sep=";", index=False)


def write_invoice(inv: dict, seq: int, out: Path) -> None:
    sup = inv["supplier_code"]
    year = inv["issue_date"].year
    d = out / sup
    d.mkdir(parents=True, exist_ok=True)
    if sup == "ALFA":
        number = f"FA {year}/{seq:05d}"
        doc = {
            "invoice_number": number, "supplier": SUPPLIERS[sup], "delivery_point": inv["cpe"],
            "contract_reference": inv["contract_id"],
            "issue_date": inv["issue_date"].isoformat(),
            "billing_period": {"from": inv["period_start"].isoformat(),
                               "to": inv["period_end"].isoformat()},
            "reading_type": inv["reading_type"], "currency": "EUR",
            "lines": inv["lines"], "net_amount": inv["subtotal"],
            "vat": {"rate": inv["vat_rate"], "amount": inv["vat_amount"]},
            "total_amount": inv["total"],
        }
    else:
        number = f"FT-B-{year}-{seq:06d}"
        doc = {
            "numeroFatura": number, "fornecedor": SUPPLIERS[sup], "cpe": inv["cpe"],
            "contrato": inv["contract_id"], "dataEmissao": inv["issue_date"].strftime("%d-%m-%Y"),
            "periodoInicio": inv["period_start"].strftime("%d-%m-%Y"),
            "periodoFim": inv["period_end"].strftime("%d-%m-%Y"),
            "tipoLeitura": "ESTIMADA" if inv["reading_type"] == "estimated" else "REAL",
            "linhas": [{
                "tipo": LINE_PT[ln["line_type"]],
                "periodoHorario": PERIOD_PT.get(ln["tariff_period"]) if ln["tariff_period"] else None,
                "quantidade": _pt_num(ln["quantity"], 1), "unidade": ln["unit"],
                "precoUnitario": _pt_num(ln["unit_price"], 6), "valor": _pt_num(ln["amount"], 2),
            } for ln in inv["lines"]],
            "valorSemIva": _pt_num(inv["subtotal"]), "taxaIva": "23%",
            "valorIva": _pt_num(inv["vat_amount"]), "valorTotal": _pt_num(inv["total"]),
        }
    inv["invoice_number"] = number
    safe = number.replace(" ", "_").replace("/", "-")
    (d / f"{safe}.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1),
                                    encoding="utf-8")


def generate(cfg: Config) -> dict[str, int]:
    landing = cfg.paths.landing
    rng = np.random.default_rng(cfg.synthetic["seed"])
    for sub in ("assets", "contracts", "datalogger", "meter", "invoices", "ground_truth"):
        shutil.rmtree(landing / sub, ignore_errors=True)
    landing.mkdir(parents=True, exist_ok=True)
    (landing / MARKER).write_text(
        "datalogger, meter, invoices, contracts and assets in this folder are SYNTHETIC.\n"
        "omie/, weather/ and holidays/ are real public data.\n", encoding="utf-8")
    write_assets(landing)

    omie_files = sorted((landing / "omie").glob("marginalpdbcpt_*.1"))
    omie = billing.omie_series(omie_files)
    full_idx = pd.date_range(pd.Timestamp(cfg.start, tz="Europe/Lisbon"),
                             pd.Timestamp(cfg.end, tz="Europe/Lisbon") + pd.Timedelta(days=1),
                             freq="15min", inclusive="left").tz_convert("UTC")
    if omie.empty:
        log.warning("No OMIE files in landing: using a SYNTHETIC price curve for invoices")
        omie = billing.synthetic_omie(full_idx, rng)
    else:
        omie = omie.reindex(full_idx).ffill().bfill()

    all_invoices: list[dict] = []
    counts = {"datalogger_rows": 0, "meter_rows": 0}
    for st in STATIONS:
        weather = landing / "weather" / f"weather_{st.station_code}_{cfg.start.year}.json"
        sim = telemetry.simulate(st, cfg.start.isoformat(), cfg.end.isoformat(), rng,
                                 weather if weather.exists() else None)
        meas = telemetry.measure(st, sim, rng)
        meter = telemetry.grid_meter(st, sim, rng)
        if st.datalogger_vendor == "A":
            write_vendor_a(st, meas, landing / "datalogger" / "vendor_a", rng)
        else:
            write_vendor_b(st, meas, landing / "datalogger" / "vendor_b", rng)
        write_meter(st, meter, landing / "meter")
        all_invoices += billing.invoices_for_station(st, meter, omie, cfg.start, cfg.end)
        counts["datalogger_rows"] += len(meas)
        counts["meter_rows"] += len(meter)
        log.info("%s simulated: %d logger rows, mean flow %.0f m3/h", st.station_code,
                 len(meas), sim["flow_true_m3h"].mean())

    seq = {"ALFA": 0, "BETA": 0}
    truth_rows = []
    for inv in sorted(all_invoices, key=lambda x: (x["issue_date"], x["cpe"])):
        seq[inv["supplier_code"]] += 1
        write_invoice(inv, seq[inv["supplier_code"]], landing / "invoices")
        for err in inv["_errors"]:
            if err == "duplicate_invoice" and not inv.get("_duplicate"):
                continue           # the second copy is the wrong one
            truth_rows.append({"station_code": inv["station_code"], "error_type": err,
                               "billing_month": f"{inv['period_end']:%Y-%m}",
                               "invoice_number": inv["invoice_number"]})
    gt = landing / "ground_truth"
    gt.mkdir(parents=True, exist_ok=True)
    known = {(r["station_code"], r["error_type"], r["billing_month"]) for r in truth_rows}
    for e in BILLING_ERRORS:              # errors without an invoice (missing_invoice)
        if (e.station_code, e.error_type, e.month) not in known:
            truth_rows.append({"station_code": e.station_code, "error_type": e.error_type,
                               "billing_month": e.month, "invoice_number": ""})
    pd.DataFrame(truth_rows).to_csv(gt / "billing_errors.csv", index=False)
    pd.DataFrame([{
        "station_code": i.station_code, "anomaly_type": i.anomaly_type,
        "start_date": i.start, "end_date": i.end, "pump_code": i.pump_code or "",
        "magnitude": i.magnitude,
    } for i in INCIDENTS]).to_csv(gt / "incidents.csv", index=False)
    counts["invoices"] = len(all_invoices)
    return counts
