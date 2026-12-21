-- One row per 15-minute interval (UTC) with its Lisbon local time and ERSE tariff period.
-- Summer schedule while legal summer time is in force (local = UTC + 1h).
with spine as (
    {{ quarter_hour_spine() }}
),
local as (
    select
        interval_start_utc,
        cast({{ to_local('interval_start_utc') }} as timestamp) as interval_start_local
    from spine
),
typed as (
    select
        interval_start_utc,
        interval_start_local,
        cast(interval_start_local as date)                                     as local_date,
        hour(interval_start_local) * 4 + floor(minute(interval_start_local) / 15) as time_key,
        case when {{ minutes_between('interval_start_utc', 'interval_start_local') }} > 0
             then 'summer' else 'winter' end                                  as season,
        case {{ dow0('interval_start_local') }}
             when 0 then 'sunday' when 6 then 'saturday' else 'weekday' end    as day_type,
        lpad(cast(hour(interval_start_local) as string), 2, '0') || ':'
            || lpad(cast(minute(interval_start_local) as string), 2, '0')     as local_hhmm
    from local
)
select
    t.interval_start_utc,
    t.interval_start_local,
    t.local_date,
    {{ date_key('t.local_date') }} as date_key,
    cast(t.time_key as int)         as time_key,
    t.season,
    t.day_type,
    c.tariff_period_code
from typed t
join {{ ref('erse_weekly_cycle') }} c
  on c.season = t.season
 and c.day_type = t.day_type
 and t.local_hhmm >= c.start_time
 and t.local_hhmm <  c.end_time
