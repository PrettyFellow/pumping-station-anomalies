"""Master data for a FICTIONAL water utility's pumping stations (estações elevatórias).

Locations are real Alentejo towns (so the real Open-Meteo weather applies), but the stations,
delivery points (CPE), contracts and suppliers are invented. Nothing here describes a real
utility or company.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class Station:
    station_code: str
    station_name: str
    municipality: str
    latitude: float
    longitude: float
    datalogger_vendor: str          # "A" = semicolon CSV, local time; "B" = JSON lines, UTC
    n_pumps: int                    # installed pumps; one is standby
    pump_rated_flow_m3h: float      # one pump at its best efficiency point
    pump_rated_head_m: float
    static_head_m: float            # geometric lift reservoir -> tank
    pump_efficiency_bep: float
    tank_area_m2: float             # elevated tank / reservoir served
    mean_demand_m3h: float          # average town demand served
    aux_load_kw: float              # lighting, UV disinfection, HVAC
    cpe: str                        # delivery point code (fictional, PT-like format)
    pump_codes: tuple[str, ...] = field(default=())

    @property
    def duty_pumps(self) -> int:
        return self.n_pumps - 1


def _pumps(n: int) -> tuple[str, ...]:
    return tuple(f"B{i}" for i in range(1, n + 1))


STATIONS: list[Station] = [
    Station("EE01", "EE Évora Norte", "Évora", 38.585, -7.905, "A", 3, 220, 68, 50, 0.78,
            650, 240, 6.0, "PT0002000100000001AA", _pumps(3)),
    Station("EE02", "EE Montemor Alto", "Montemor-o-Novo", 38.648, -8.214, "A", 2, 140, 55, 41,
            0.74, 420, 66, 3.5, "PT0002000100000002BB", _pumps(2)),
    Station("EE03", "EE Estremoz Castelo", "Estremoz", 38.844, -7.586, "B", 2, 170, 82, 63, 0.76,
            500, 80, 4.0, "PT0002000100000003CC", _pumps(2)),
    Station("EE04", "EE Beja Sul", "Beja", 38.015, -7.863, "B", 3, 260, 74, 55, 0.79, 800,
            295, 7.5, "PT0002000100000004DD", _pumps(3)),
    Station("EE05", "EE Moura Ribeira", "Moura", 38.140, -7.449, "A", 2, 120, 60, 45, 0.73, 380,
            56, 3.0, "PT0002000100000005EE", _pumps(2)),
    Station("EE06", "EE Serpa Planície", "Serpa", 37.941, -7.598, "B", 2, 110, 48, 36, 0.75, 360,
            50, 2.5, "PT0002000100000006FF", _pumps(2)),
]

STATION_BY_CODE = {s.station_code: s for s in STATIONS}

SUPPLIERS = {
    "ALFA": "Fornecedor Alfa (fictional)",   # fixed prices per period, JSON in English
    "BETA": "Fornecedor Beta (fictional)",   # OMIE-indexed, JSON with Portuguese field names
}

# Illustrative tariff values: the order of magnitude of Portuguese MT supply in 2025,
# not any supplier's actual prices.
FIXED_ENERGY_PRICE = {"P": 0.2150, "C": 0.1720, "VN": 0.1210, "SV": 0.1080}   # EUR/kWh
ACCESS_TARIFF = {"P": 0.0480, "C": 0.0290, "VN": 0.0105, "SV": 0.0090}        # EUR/kWh
INDEX_LOSS_FACTOR = 1.08
INDEX_MARGIN = 0.0090                      # EUR/kWh
CONTRACTED_POWER_PRICE = 0.0350            # EUR/kW/day
PEAK_POWER_PRICE = 0.3100                  # EUR/kW/day, on average power during ponta
REACTIVE_PRICE = 0.0290                    # EUR/kvarh above tan(phi) = 0.3, outside vazio
IEC_RATE = 0.0010                          # EUR/kWh, excise tax
VAT_RATE = 0.23


@dataclass(frozen=True)
class ContractVersion:
    contract_id: str
    cpe: str
    supplier_code: str
    pricing: str                 # "fixed" | "indexed"
    contracted_power_kw: float
    valid_from: date
    valid_to: date | None        # exclusive; None = current


CONTRACTS: list[ContractVersion] = [
    ContractVersion("CT-0101", STATIONS[0].cpe, "ALFA", "fixed", 315, date(2023, 1, 1), None),
    ContractVersion("CT-0201", STATIONS[1].cpe, "BETA", "indexed", 160, date(2024, 3, 1), None),
    ContractVersion("CT-0301", STATIONS[2].cpe, "ALFA", "fixed", 250, date(2022, 6, 1),
                    date(2025, 7, 1)),
    # Contracted power reduced after an energy audit: the supplier keeps billing 250 kW.
    ContractVersion("CT-0302", STATIONS[2].cpe, "ALFA", "fixed", 200, date(2025, 7, 1), None),
    ContractVersion("CT-0401", STATIONS[3].cpe, "BETA", "indexed", 400, date(2023, 9, 1), None),
    ContractVersion("CT-0501", STATIONS[4].cpe, "ALFA", "fixed", 160, date(2021, 1, 1),
                    date(2025, 10, 1)),
    # Supplier switch: from fixed (Alfa) to OMIE-indexed (Beta).
    ContractVersion("CT-0502", STATIONS[4].cpe, "BETA", "indexed", 160, date(2025, 10, 1), None),
    ContractVersion("CT-0601", STATIONS[5].cpe, "BETA", "indexed", 125, date(2024, 1, 1), None),
]


@dataclass(frozen=True)
class Incident:
    """Ground truth: an operational anomaly injected into the synthetic telemetry."""
    station_code: str
    anomaly_type: str
    start: date
    end: date                    # inclusive
    pump_code: str | None = None
    magnitude: float = 0.0       # meaning depends on the type, see telemetry.py


INCIDENTS: list[Incident] = [
    Incident("EE01", "pump_degradation", date(2025, 3, 1), date(2025, 5, 10), "B1", 0.25),
    Incident("EE01", "leak", date(2025, 9, 15), date(2025, 10, 20), None, 38.0),
    Incident("EE02", "scheduling_fault", date(2025, 6, 2), date(2025, 7, 13)),
    Incident("EE02", "flow_sensor_drift", date(2025, 10, 1), date(2025, 11, 30), None, 0.20),
    Incident("EE03", "capacitor_bank_failure", date(2025, 4, 7), date(2025, 6, 20)),
    Incident("EE03", "pump_unavailable", date(2025, 8, 4), date(2025, 8, 22), "B2"),
    Incident("EE04", "leak", date(2025, 2, 10), date(2025, 3, 25), None, 30.0),
    Incident("EE04", "power_meter_scaling", date(2025, 7, 1), date(2025, 8, 15), None, 0.80),
    Incident("EE04", "sensor_flatline", date(2025, 11, 3), date(2025, 11, 6)),
    Incident("EE05", "pump_degradation", date(2025, 7, 1), date(2025, 9, 30), "B2", 0.28),
    Incident("EE05", "scheduling_fault", date(2025, 12, 1), date(2025, 12, 21)),
]


@dataclass(frozen=True)
class BillingError:
    """Ground truth: an error injected into one supplier invoice (billing month)."""
    station_code: str
    error_type: str
    month: str                   # YYYY-MM billing month
    magnitude: float = 0.0


BILLING_ERRORS: list[BillingError] = [
    BillingError("EE01", "duplicate_invoice", "2025-03"),
    BillingError("EE01", "price_mismatch", "2025-08", 0.012),
    BillingError("EE02", "estimated_reading", "2025-05", -0.18),
    BillingError("EE02", "price_mismatch", "2025-12", 0.015),
    BillingError("EE03", "wrong_tariff_split", "2025-02", 0.30),
    BillingError("EE03", "contracted_power_not_updated", "2025-07"),
    BillingError("EE03", "contracted_power_not_updated", "2025-08"),
    BillingError("EE03", "contracted_power_not_updated", "2025-09"),
    BillingError("EE04", "energy_mismatch", "2025-09", 0.10),
    BillingError("EE05", "price_mismatch", "2025-04", 0.020),
    BillingError("EE05", "arithmetic_error", "2025-11"),
    BillingError("EE06", "missing_invoice", "2025-08"),
    BillingError("EE06", "period_overlap", "2025-10"),
]
