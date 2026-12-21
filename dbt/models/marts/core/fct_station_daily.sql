-- Grain: one station x one local day. The daily feature table the detectors read.
select
    f.station_key,
    f.date_key,
    f.local_date,
    sum(f.logger_samples)                                                   as logger_samples,
    sum(f.logger_samples) / (count(*) * 3.0)                                as logger_completeness,
    sum(f.volume_pumped_m3)                                                 as volume_pumped_m3,
    sum(f.demand_m3)                                                        as demand_m3,
    sum(f.logger_kwh)                                                       as logger_kwh,
    sum(f.grid_kwh)                                                         as grid_kwh,
    sum(f.grid_kvarh)                                                       as grid_kvarh,
    sum(f.logger_kwh) / nullif(sum(f.volume_pumped_m3), 0)                  as specific_energy_kwh_m3,
    sum(f.grid_kvarh) / nullif(sum(f.grid_kwh), 0)                          as grid_tan_phi,
    -- compared only where both sides are complete and pumps ran the whole interval,
    -- so logger gaps and the station's auxiliary load do not look like calibration errors
    sum(case when f.logger_samples = 3 and not f.meter_is_estimated and f.pump_run_minutes >= 15
             then f.logger_kwh end)
      / nullif(sum(case when f.logger_samples = 3 and not f.meter_is_estimated
                        and f.pump_run_minutes >= 15 then f.grid_kwh end), 0) as logger_to_grid_ratio,
    sum(case when f.tariff_period_key = 'P' then f.grid_kwh end)
      / nullif(sum(f.grid_kwh), 0)                                          as ponta_share,
    -- ponta energy the tank did not need: pumping in ponta while the tank was not low
    sum(case when f.tariff_period_key = 'P' and f.avg_level_m > 2.4 then f.grid_kwh end)
      / nullif(sum(f.grid_kwh), 0)                                          as avoidable_ponta_share,
    sum(case when f.tariff_period_key in ('VN', 'SV') then f.grid_kwh end)
      / nullif(sum(f.grid_kwh), 0)                                          as vazio_share,
    -- minimum night consumption (02:00-05:00 local) in m3/h: the classic leak indicator
    min(case when t.is_night_window then f.demand_m3 * 4 end)               as min_night_demand_m3h,
    avg(case when t.is_night_window then f.demand_m3 * 4 end)               as avg_night_demand_m3h,
    sum(f.pump_run_minutes) / 60.0                                          as pump_run_hours,
    avg(f.avg_pressure_bar)                                                 as avg_pressure_bar,
    min(f.min_level_m)                                                      as min_level_m,
    -- intervals where pumps were running but the flow reading did not move at all
    sum(case when f.pump_run_minutes > 0 and f.flow_range_m3h = 0
             and f.logger_samples = 3 then 1 else 0 end)                    as flat_flow_intervals,
    sum(f.energy_cost_eur)                                                  as energy_cost_eur,
    sum(f.energy_cost_eur) / nullif(sum(f.volume_pumped_m3), 0)             as energy_cost_eur_m3,
    avg(f.omie_price_eur_mwh)                                               as avg_omie_price_eur_mwh,
    avg(f.temperature_c)                                                    as avg_temperature_c,
    max(f.temperature_c)                                                    as max_temperature_c,
    sum(case when f.meter_is_estimated then 1 else 0 end)                   as meter_estimated_intervals
from {{ ref('fct_station_15min') }} f
join {{ ref('dim_time_of_day') }} t using (time_key)
group by f.station_key, f.date_key, f.local_date
