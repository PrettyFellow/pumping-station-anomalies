# Pumping station anomaly report, 2025

> Operational data (datalogger, utility meter, invoices, contracts) is **synthetic** with known
> injected problems, so detection can be scored. OMIE prices, weather and holidays are **real**.
> Regenerate with `pumpwatch report`.

## Headline

* **Billing audit:** 13 of 13 injected invoice
  errors found, 0 false alarms,
  over 72 invoices worth EUR 356,682.
  Money at stake (overbilled, plus one month never invoiced): **EUR 12,031**.
* **Operations:** 10 of 11 injected incidents
  found, 0 false alarms.
* **Unsupervised check:** the Isolation Forest flagged 88 station-days,
  85% of them inside an injected incident, and touched
  7 of 11 incidents, without naming them.

## Detection scorecard

| anomaly_type                 | domain      |   injected |   found |   events_raised |   events_true |   avg_delay_days |   iforest_found |
|:-----------------------------|:------------|-----------:|--------:|----------------:|--------------:|-----------------:|----------------:|
| capacitor_bank_failure       | operational |          1 |       1 |               1 |             1 |              0   |               1 |
| flow_sensor_drift            | operational |          1 |       1 |               1 |             1 |             16   |               1 |
| leak                         | operational |          2 |       1 |               1 |             1 |              1   |               0 |
| power_meter_scaling          | operational |          1 |       1 |               1 |             1 |              0   |               1 |
| pump_degradation             | operational |          2 |       2 |               2 |             2 |             21.5 |               2 |
| pump_unavailable             | operational |          1 |       1 |               1 |             1 |             -1   |               0 |
| scheduling_fault             | operational |          2 |       2 |               2 |             2 |              1   |               2 |
| sensor_flatline              | operational |          1 |       1 |               1 |             1 |              0   |               0 |
| arithmetic_error             | billing     |          1 |       1 |               1 |             1 |            nan   |             nan |
| contracted_power_not_updated | billing     |          3 |       3 |               3 |             3 |            nan   |             nan |
| duplicate_invoice            | billing     |          1 |       1 |               1 |             1 |            nan   |             nan |
| energy_mismatch              | billing     |          1 |       1 |               1 |             1 |            nan   |             nan |
| estimated_reading            | billing     |          1 |       1 |               1 |             1 |            nan   |             nan |
| missing_invoice              | billing     |          1 |       1 |               1 |             1 |            nan   |             nan |
| period_overlap               | billing     |          1 |       1 |               1 |             1 |            nan   |             nan |
| price_mismatch               | billing     |          3 |       3 |               3 |             3 |            nan   |             nan |
| wrong_tariff_split           | billing     |          1 |       1 |               1 |             1 |            nan   |             nan |

`avg_delay_days` = days from the start of the injected incident to the start of the event
(negative = flagged a day early because the indicator is smoothed). Slow drifts are found
late by design: a 20% efficiency loss reached over 3 months is only clear once it exceeds
the day-to-day noise.

## Operational events

| station_code   | pump   | anomaly_type           | start_date   | end_date   |   delay | evidence                                                 | tp   |
|:---------------|:-------|:-----------------------|:-------------|:-----------|--------:|:---------------------------------------------------------|:-----|
| EE01           | B1     | pump_degradation       | 2025-03-26   | 2025-05-24 |      25 | specific energy +14% with falling head                   | True |
| EE01           |        | leak                   | 2025-09-16   | 2025-10-23 |       1 | night/day demand ratio +14% vs baseline                  | True |
| EE02           |        | scheduling_fault       | 2025-06-03   | 2025-07-14 |       1 | avoidable ponta energy +521% vs baseline                 | True |
| EE02           |        | flow_sensor_drift      | 2025-10-17   | 2025-12-05 |      16 | all pumps +13% kWh/m3 at once: flow meter reading low    | True |
| EE03           |        | capacitor_bank_failure | 2025-04-07   | 2025-06-20 |       0 | tan(phi) +225% vs baseline, above the 0.3 free allowance | True |
| EE03           | B2     | pump_unavailable       | 2025-08-03   | 2025-08-23 |      -1 | pump idle for days while the station pumps               | True |
| EE04           |        | power_meter_scaling    | 2025-07-01   | 2025-08-15 |       0 | datalogger energy -21% vs utility meter baseline         | True |
| EE04           |        | sensor_flatline        | 2025-11-03   | 2025-11-06 |       0 | flow reading frozen while pumps run                      | True |
| EE05           | B2     | pump_degradation       | 2025-07-19   | 2025-10-04 |      18 | specific energy +17% with falling head                   | True |
| EE05           |        | scheduling_fault       | 2025-12-02   | 2025-12-19 |       1 | avoidable ponta energy +613% vs baseline                 | True |

![](figures/pump_degradation_EE05_B2.png)

Pump wear is only visible per pump: the station's overall kWh/m3 moves with the mix of one
and two pumps running. Using intervals where the pump runs **alone** isolates it, and a
falling head separates real wear from a flow meter reading low (which raises kWh/m3 of
**every** pump at once with normal pressure, see EE02 in the table).

![](figures/leak_EE01.png)

Night consumption comes from a tank mass balance (pumped volume minus the change in stored
volume), divided by the day's mean so a hot week does not look like a leak.

![](figures/leak_EE04_missed.png)

**Missed:** this leak began on 10 February, 40 days into the data, while the baseline was
still forming; it also added only about 10% to the night/day ratio. Both are real limits:
a detector needs history, and small leaks hide in demand noise.

![](figures/scheduling_fault_EE02.png)

![](figures/capacitor_EE03.png)

The capacitor failure also shows up on the invoices as reactive energy charges: the same
fault seen from operations and from billing.

![](figures/logger_vs_meter_EE04.png)

## Billing findings

| station_code   | finding_type                 | invoice_number   | period                   | detail                                               |     eur |
|:---------------|:-----------------------------|:-----------------|:-------------------------|:-----------------------------------------------------|--------:|
| EE01           | duplicate_invoice            | FA 2025/00010    | 2025-03-01 to 2025-03-31 | Same period as an earlier invoice                    | 8514.82 |
| EE01           | price_mismatch               | FA 2025/00023    | 2025-08-01 to 2025-08-31 | Unit price up to 6.98% off (fixed contract)          |  397.6  |
| EE02           | estimated_reading            | FT-B-2025-000013 | 2025-05-01 to 2025-05-31 | Estimated: 11341.0 kWh billed vs 13830.0 kWh metered | -146.53 |
| EE02           | price_mismatch               | FT-B-2026-000035 | 2025-12-01 to 2025-12-31 | Unit price up to 17.2% off (indexed contract)        |  183.04 |
| EE03           | wrong_tariff_split           | FA 2025/00005    | 2025-02-01 to 2025-02-28 | Up to 509.4% per period                              |  191.72 |
| EE03           | contracted_power_not_updated | FA 2025/00021    | 2025-07-01 to 2025-07-31 | Billed 250.0 kW, contract says 200.0 kW              |   54.25 |
| EE03           | contracted_power_not_updated | FA 2025/00024    | 2025-08-01 to 2025-08-31 | Billed 250.0 kW, contract says 200.0 kW              |   54.25 |
| EE03           | contracted_power_not_updated | FA 2025/00027    | 2025-09-01 to 2025-09-30 | Billed 250.0 kW, contract says 200.0 kW              |   52.5  |
| EE04           | energy_mismatch              | FT-B-2025-000025 | 2025-09-01 to 2025-09-30 | 10.0% kWh vs meter                                   |  728.1  |
| EE05           | price_mismatch               | FA 2025/00013    | 2025-04-01 to 2025-04-30 | Unit price up to 11.63% off (fixed contract)         |   89.45 |
| EE05           | arithmetic_error             | FT-B-2025-000033 | 2025-11-01 to 2025-11-30 | lines 1270.41, net 1270.41, VAT 292.19, total 1700.0 |  137.4  |
| EE06           | missing_invoice              | nan              | 2025-08-01 to 2025-08-31 | 12121.0 kWh metered, not invoiced                    | 1366.21 |
| EE06           | period_overlap               | FT-B-2025-000030 | 2025-09-25 to 2025-10-31 | Starts 2025-09-30 + overlap of 6 days                |  261.92 |

## Energy cost and tariff periods

| station_code   |   energy_cost_eur |   ponta_pct |   shift_saving_eur |   eur_per_m3 |
|:---------------|------------------:|------------:|-------------------:|-------------:|
| EE01           |             89124 |         1.9 |               1110 |       0.0421 |
| EE02           |             17031 |         4   |                193 |       0.0304 |
| EE03           |             37075 |         1.7 |                463 |       0.0541 |
| EE04           |             80500 |         2.3 |                857 |       0.0305 |
| EE05           |             20954 |         2.7 |                346 |       0.0421 |
| EE06           |             12014 |         2.5 |                 90 |       0.0271 |

`shift_saving_eur` is an upper bound: what ponta energy would have cost at each station's
average vazio price, if the tank could always absorb the shift.
