-- Grain: one pump x one local day. "alone" measures use only the intervals where this pump
-- ran by itself, so station flow and power can be attributed to it: that is what makes
-- wear on one pump visible even when its neighbour is healthy.
with p as (
    select
        p.*,
        q.local_date,
        q.date_key,
        t.volume_pumped_m3,
        t.logger_kwh,
        t.avg_pressure_bar,
        t.logger_samples
    from {{ ref('int_pump_15min') }} p
    join {{ ref('int_quarter_hours') }} q using (interval_start_utc)
    left join {{ ref('int_telemetry_15min') }} t using (station_code, interval_start_utc)
),
starts as (
    select pump_id, cast({{ to_local('ts_utc') }} as date) as local_date, count(*) as starts
    from (
        select pump_id, ts_utc, running,
               lag(running) over (partition by pump_id order by ts_utc) as prev_running
        from {{ ref('stg_pump_status_5min') }}
    ) x
    where running = 1 and coalesce(prev_running, 0) = 0
    group by 1, 2
)
select
    dp.pump_key,
    dp.station_key,
    p.date_key,
    p.local_date,
    sum(p.run_minutes) / 60.0                                               as run_hours,
    coalesce(max(s.starts), 0)                                              as starts,
    sum(case when p.runs_alone then 1 else 0 end) / 4.0                     as alone_hours,
    sum(case when p.runs_alone then p.volume_pumped_m3 end)                 as alone_volume_m3,
    sum(case when p.runs_alone then p.logger_kwh end)                       as alone_kwh,
    sum(case when p.runs_alone then p.logger_kwh end)
      / nullif(sum(case when p.runs_alone then p.volume_pumped_m3 end), 0)  as alone_specific_energy_kwh_m3,
    avg(case when p.runs_alone then p.avg_pressure_bar end)                 as alone_avg_pressure_bar,
    sum(case when p.runs_alone then p.volume_pumped_m3 end)
      / nullif(sum(case when p.runs_alone then 1 else 0 end) / 4.0, 0)      as alone_flow_m3h
from p
join {{ ref('dim_pump') }} dp on dp.pump_id = p.pump_id
left join starts s on s.pump_id = p.pump_id and s.local_date = p.local_date
group by dp.pump_key, dp.station_key, p.date_key, p.local_date
