# Data: what is real, what is synthetic, and why

## Real public data

| Source | What | Use |
|---|---|---|
| [OMIE](https://www.omie.es/) `marginalpdbcpt` daily files | Day-ahead marginal price, Portuguese zone, EUR/MWh. Hourly to 30 Sep 2025, 15-minute from 1 Oct 2025. One day (2025-03-26) was not available: carried forward. | Price of OMIE-indexed contracts; cost of every quarter hour. |
| [Open-Meteo archive](https://open-meteo.com/en/docs/historical-weather-api) | Hourly temperature, precipitation, humidity at each station's town. No key. | Drives the simulated water demand; context in the facts. |
| [Nager.Date](https://date.nager.at/) | Portuguese public holidays. | `dim_date`. |
| ERSE weekly cycle (`dbt/seeds/erse_weekly_cycle.csv`) | Ponta / cheias / vazio normal / super vazio hours, winter and summer, for medium-voltage supplies on the weekly cycle. Transcribed by hand; check it against the current ERSE publication before reusing. | Tariff period of each quarter hour, in Python and SQL from the same file. |

Downloaded data is not committed to the repository (`data/` is git-ignored); each run fetches it
again. OMIE's terms restrict commercial reuse of its data, so check them before using this for
anything beyond study.

## Why synthetic operational data

No public dataset joins a water utility's pumping-station telemetry with the station's energy
invoices, and real invoices are confidential. Synthetic data also gives something real data
never does: **ground truth**. Every anomaly and billing error is injected on purpose and recorded
in `landing/ground_truth/`, so the detection can be scored with precision and recall instead of
"these look odd".

Everything synthetic is fictional: the utility, the stations (placed in real Alentejo towns so the
weather is real), the delivery point codes (CPE), the contracts and the suppliers
("Fornecedor Alfa/Beta (fictional)"). Prices and tariffs are illustrative orders of magnitude.

## How the simulator works (`src/pumpwatch/synthetic/`)

At 5-minute steps for each station:

* **Demand** of the town: a diurnal profile (weekday/weekend), × (1 + 2.2% per °C above 17 °C of
  the real 24-hour mean temperature), × AR(1) noise.
* **Pumps** follow a quadratic head curve; parallel pumps share the head; the system curve is the
  static head plus the tank level plus friction. The operating point is solved by bisection, and
  power = ρ g Q H / (η_pump(Q) · η_motor), with efficiency falling away from the best-efficiency point.
* **Control** like a PLC: tank level setpoints per tariff period (fill in vazio, avoid ponta),
  lead pump rotating daily, a second pump when the level keeps falling.
* **Datalogger** = true values + sensor noise + communication gaps + re-sent buffers.
* **Utility meter** = true pump power + auxiliary load (more in summer) at 15 minutes, reactive
  energy from the power factor, and a few gaps filled by the operator as estimates ("E").
* **Invoices** are computed from the meter curve, the contract version and the OMIE price, the way
  Portuguese MT supplies are billed: energy per period, contracted power, peak-hour power,
  reactive energy above tan φ = 0.3 outside vazio, excise tax, VAT.

## Injected problems (ground truth)

Operational (`stations.INCIDENTS`):

| Station | Problem | When | What changes physically |
|---|---|---|---|
| EE01 | pump_degradation (B1) | Mar–May 10 | Head and efficiency of B1 fall up to 25%, then overhaul |
| EE01 | leak | 15 Sep–20 Oct | +38 m³/h demand day and night |
| EE02 | scheduling_fault | Jun–mid Jul | PLC loses the tariff setpoints, keeps the tank full at any hour |
| EE02 | flow_sensor_drift | Oct–Nov | Flow meter reads up to 20% low |
| EE03 | capacitor_bank_failure | Apr 7–Jun 20 | tan φ 0.16 → 0.62 on the pump load |
| EE03 | pump_unavailable (B2) | Aug 4–22 | B2 out of service |
| EE04 | leak | Feb 10–Mar 25 | +30 m³/h |
| EE04 | power_meter_scaling | Jul–Aug 15 | Datalogger power reads 80% (wrong CT ratio) |
| EE04 | sensor_flatline | Nov 3–6 | Flow value frozen |
| EE05 | pump_degradation (B2) | Jul–Sep | Up to 28% |
| EE05 | scheduling_fault | Dec 1–21 | As EE02 |
| EE06 | (none) | | Control station |

Billing (`stations.BILLING_ERRORS`): duplicate invoice, estimated reading (corrected next month),
wrong split across tariff periods, contracted power not updated after a contract change (3 months),
invoiced energy 10% above the meter, unit price above contract (fixed and OMIE-indexed),
totals that do not add up, a missing month, overlapping billing periods.
