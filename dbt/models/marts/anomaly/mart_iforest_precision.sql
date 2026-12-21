-- Unsupervised second opinion: of the days the Isolation Forest flagged, how many fall inside
-- an injected operational incident?
select
    count(*)                                                        as flagged_days,
    sum(case when g.station_code is not null then 1 else 0 end)     as flagged_days_in_incident,
    sum(case when g.station_code is not null then 1 else 0 end) * 1.0 / count(*) as day_precision
from {{ ref('fct_daily_anomaly_score') }} d
join {{ ref('dim_station') }} s using (station_key)
left join {{ ref('stg_gt_incidents') }} g
  on g.station_code = s.station_code and d.local_date between g.start_date and g.end_date
where d.iforest_flag
