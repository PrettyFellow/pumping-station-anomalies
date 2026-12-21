with d as ({{ date_spine() }})
select
    {{ date_key('d.date_day') }}                         as date_key,
    d.date_day                                           as date_day,
    year(d.date_day)                                     as year,
    quarter(d.date_day)                                  as quarter,
    month(d.date_day)                                    as month,
    cast(floor({{ date_key('d.date_day') }} / 100) as int) as year_month_key,
    weekofyear(d.date_day)                               as iso_week,
    {{ dow0('d.date_day') }}                             as day_of_week_sun0,
    {{ dow0('d.date_day') }} in (0, 6)                   as is_weekend,
    h.holiday_date is not null                           as is_holiday,
    h.holiday_name_pt                                    as holiday_name,
    case when month(d.date_day) in (6, 7, 8, 9) then 'summer'
         when month(d.date_day) in (12, 1, 2) then 'winter' else 'mid' end as climate_season
from d
left join {{ ref('stg_holidays') }} h on h.holiday_date = d.date_day
