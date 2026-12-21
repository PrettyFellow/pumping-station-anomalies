-- How well did detection do? Scored against the injected ground truth, per anomaly type.
-- recall    = incidents (or erroneous invoices) found / incidents injected
-- precision = events that match an injected incident / events raised
with gt as (
    select anomaly_type, 'operational' as domain, station_code, start_date, end_date
    from {{ ref('stg_gt_incidents') }}
    union all
    select error_type, 'billing', station_code,
           cast(billing_month || '-01' as date), cast(billing_month || '-01' as date)
    from {{ ref('stg_gt_billing_errors') }}
),
ev as (
    select e.*, s.station_code
    from {{ ref('fct_anomaly_event') }} e
    join {{ ref('dim_station') }} s using (station_key)
),
gt_found as (
    select
        g.anomaly_type, g.domain, g.station_code, g.start_date,
        exists (
            select 1 from ev
            where ev.station_code = g.station_code and ev.anomaly_type_key = g.anomaly_type
              and ev.is_true_positive
              and (   (g.domain = 'operational' and ev.matched_incident_start = g.start_date)
                   or (g.domain = 'billing' and year(ev.end_date) = year(g.start_date)
                       and month(ev.end_date) = month(g.start_date)))
        ) as found
    from gt g
),
recall as (
    select anomaly_type, domain, count(*) as injected, sum(case when found then 1 else 0 end) as found
    from gt_found group by 1, 2
),
prec as (
    select anomaly_type_key as anomaly_type,
           count(*)                                                    as events_raised,
           sum(case when is_true_positive then 1 else 0 end)           as events_true,
           avg(case when is_true_positive then detection_delay_days end) as avg_delay_days
    from ev group by 1
),
iforest as (
    -- would the unsupervised model alone have noticed each incident? (>= 1 flagged day inside)
    select g.anomaly_type,
           sum(case when exists (
                   select 1 from {{ ref('fct_daily_anomaly_score') }} d
                   join {{ ref('dim_station') }} s using (station_key)
                   where s.station_code = g.station_code and d.iforest_flag
                     and d.local_date between g.start_date and g.end_date) then 1 else 0 end)
               as iforest_found
    from gt g where g.domain = 'operational' group by 1
)
select
    coalesce(r.anomaly_type, p.anomaly_type)            as anomaly_type,
    coalesce(r.domain, t.domain)                        as domain,
    coalesce(r.injected, 0)                             as injected,
    coalesce(r.found, 0)                                as found,
    coalesce(p.events_raised, 0)                        as events_raised,
    coalesce(p.events_true, 0)                          as events_true,
    r.found * 1.0 / nullif(r.injected, 0)               as recall,
    p.events_true * 1.0 / nullif(p.events_raised, 0)    as precision,
    p.avg_delay_days,
    i.iforest_found
from recall r
full outer join prec p on p.anomaly_type = r.anomaly_type
left join {{ ref('dim_anomaly_type') }} t on t.anomaly_type_key = coalesce(r.anomaly_type, p.anomaly_type)
left join iforest i on i.anomaly_type = coalesce(r.anomaly_type, p.anomaly_type)
