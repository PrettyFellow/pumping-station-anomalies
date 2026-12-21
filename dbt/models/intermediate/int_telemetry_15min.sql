-- Datalogger 5-minute samples rolled up to the 15-minute grain of the meter and the tariff.
with s as (
    select *, {{ floor_15min('ts_utc') }} as interval_start_utc
    from {{ ref('stg_telemetry_5min') }}
),
pumps as (
    select
        station_code,
        {{ floor_15min('ts_utc') }} as interval_start_utc,
        sum(running) * 5.0           as pump_run_minutes,
        max(running)                 as any_pump_running
    from {{ ref('stg_pump_status_5min') }}
    group by 1, 2
)
select
    s.station_code,
    s.interval_start_utc,
    count(*)                                   as logger_samples,
    sum(s.flow_m3h) * 5.0 / 60                 as volume_pumped_m3,
    sum(s.power_kw) * 5.0 / 60                 as logger_kwh,
    avg(s.pressure_bar)                        as avg_pressure_bar,
    avg(s.level_m)                             as avg_level_m,
    min(s.level_m)                             as min_level_m,
    max(s.flow_m3h)                            as max_flow_m3h,
    max(s.flow_m3h) - min(s.flow_m3h)          as flow_range_m3h,
    -- the level at the start of the interval, used for the tank mass balance
    min_by(s.level_m, s.ts_utc)                as level_start_m,
    p.pump_run_minutes,
    p.any_pump_running
from s
left join pumps p
  on p.station_code = s.station_code and p.interval_start_utc = s.interval_start_utc
group by s.station_code, s.interval_start_utc, p.pump_run_minutes, p.any_pump_running
