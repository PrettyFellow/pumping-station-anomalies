-- Every local day is fully classified: 92 (spring DST), 96 or 100 (autumn DST) quarter hours,
-- and weekdays always contain ponta.
select local_date, count(*) as quarter_hours,
       sum(case when tariff_period_code = 'P' then 1 else 0 end) as ponta_qh, day_type
from {{ ref('int_quarter_hours') }}
group by local_date, day_type
having count(*) not in (92, 96, 100)
    or (day_type = 'weekday' and sum(case when tariff_period_code = 'P' then 1 else 0 end) = 0)
    or (day_type <> 'weekday' and sum(case when tariff_period_code = 'P' then 1 else 0 end) > 0)
