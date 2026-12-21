-- Grain: one station x one 15-minute interval (UTC), for every interval of the period,
-- even when the logger or the meter sent nothing (so gaps are visible, not invisible).
-- Integrates the three worlds: datalogger (operations), utility meter (billing) and market.
with grid as (
    select s.station_key, s.station_code, s.cpe, s.tank_area_m2, q.*
    from {{ ref('dim_station') }} s
    cross join {{ ref('int_quarter_hours') }} q
),
t as (
    select *,
        lead(level_start_m) over (partition by station_code order by interval_start_utc) as level_next_m,
        lead(interval_start_utc) over (partition by station_code order by interval_start_utc) as next_interval
    from {{ ref('int_telemetry_15min') }}
),
joined as (
    select
        g.*,
        t.logger_samples, t.volume_pumped_m3, t.logger_kwh, t.avg_pressure_bar, t.avg_level_m,
        t.min_level_m, t.max_flow_m3h, t.flow_range_m3h, t.pump_run_minutes,
        -- tank mass balance: what the town consumed = pumped - stored
        case when t.next_interval = {{ add_minutes('t.interval_start_utc', 15) }}
             then t.volume_pumped_m3 - g.tank_area_m2 * (t.level_next_m - t.level_start_m)
        end                                                  as demand_m3,
        m.active_kwh                                         as grid_kwh,
        m.reactive_kvarh                                     as grid_kvarh,
        m.is_estimated                                       as meter_is_estimated,
        p.omie_price_eur_mwh,
        p.is_price_filled,
        w.temperature_c,
        c.contract_key,
        c.pricing,
        e.fixed_energy_eur_kwh,
        e.access_tariff_eur_kwh,
        e.index_loss_factor,
        e.index_margin_eur_kwh
    from grid g
    left join t
      on t.station_code = g.station_code and t.interval_start_utc = g.interval_start_utc
    left join {{ ref('stg_meter_15min') }} m
      on m.cpe = g.cpe and m.interval_start_utc = g.interval_start_utc
    left join {{ ref('int_market_price_15min') }} p
      on p.interval_start_utc = g.interval_start_utc
    left join {{ ref('stg_weather_hourly') }} w
      on w.station_code = g.station_code and w.ts_utc = date_trunc('hour', g.interval_start_utc)
    left join {{ ref('dim_contract') }} c
      on c.cpe = g.cpe and g.local_date >= c.valid_from and g.local_date < c.valid_to
    left join {{ ref('energy_price_terms') }} e
      on e.pricing = c.pricing and e.tariff_period_code = g.tariff_period_code
)
select
    station_key,
    date_key,
    time_key,
    tariff_period_code                                       as tariff_period_key,
    contract_key,
    interval_start_utc,
    interval_start_local,
    local_date,
    coalesce(logger_samples, 0)                              as logger_samples,
    volume_pumped_m3,
    demand_m3,
    logger_kwh,
    grid_kwh,
    grid_kvarh,
    meter_is_estimated,
    avg_pressure_bar,
    avg_level_m,
    min_level_m,
    max_flow_m3h,
    flow_range_m3h,
    pump_run_minutes,
    omie_price_eur_mwh,
    is_price_filled,
    temperature_c,
    case when pricing = 'fixed' then fixed_energy_eur_kwh
         else omie_price_eur_mwh / 1000 * index_loss_factor + index_margin_eur_kwh
              + access_tariff_eur_kwh end                    as energy_price_eur_kwh,
    grid_kwh * case when pricing = 'fixed' then fixed_energy_eur_kwh
         else omie_price_eur_mwh / 1000 * index_loss_factor + index_margin_eur_kwh
              + access_tariff_eur_kwh end                    as energy_cost_eur
from joined
