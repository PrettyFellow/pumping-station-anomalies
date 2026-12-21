-- 96 quarter hours of the local day. Tariff period is NOT here: it depends on the season
-- and the day type, so it sits on the facts as its own dimension.
with slots as (
    select distinct time_key from {{ ref('int_quarter_hours') }}
)
select
    time_key,
    cast(floor(time_key / 4) as int)                      as hour_of_day,
    cast((time_key % 4) * 15 as int)                      as minute_of_hour,
    lpad(cast(cast(floor(time_key / 4) as int) as string), 2, '0') || ':'
        || lpad(cast(cast((time_key % 4) * 15 as int) as string), 2, '0') as hhmm,
    time_key between 8 and 19                             as is_night_window,   -- 02:00-04:59
    case when time_key < 24 then 'night' when time_key < 48 then 'morning'
         when time_key < 76 then 'afternoon' else 'evening' end as day_part
from slots
