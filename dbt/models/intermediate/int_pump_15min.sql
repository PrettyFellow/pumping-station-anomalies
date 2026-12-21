-- Per pump and 15 minutes; `runs_alone` marks intervals where this pump was the only one
-- running for the whole interval, so station flow and power belong to it alone.
with p as (
    select
        station_code, pump_id, pump_code,
        {{ floor_15min('ts_utc') }} as interval_start_utc,
        sum(running) as running_samples,
        count(*)     as samples
    from {{ ref('stg_pump_status_5min') }}
    group by 1, 2, 3, 4
),
station as (
    select station_code, interval_start_utc, sum(running_samples) as station_running_samples
    from p group by 1, 2
)
select
    p.*,
    p.running_samples * 5.0 as run_minutes,
    p.running_samples = 3 and s.station_running_samples = 3 as runs_alone
from p
join station s using (station_code, interval_start_utc)
