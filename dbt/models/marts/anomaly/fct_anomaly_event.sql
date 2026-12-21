-- Grain: one detected anomaly event, operational (Python detectors) or billing (SQL audit).
-- Each event is matched to the synthetic ground truth so precision and recall can be measured.
with ops as (
    select
        e.station_code,
        e.pump_code,
        e.anomaly_type,
        'operational_rules'                          as detection_source,
        e.detector,
        cast(e.start_date as date)                   as start_date,
        cast(e.end_date as date)                     as end_date,
        cast(null as string)                         as invoice_number,
        e.evidence,
        e.max_z                                      as score,
        cast(null as double)                         as amount_at_stake_eur
    from {{ source('detections', 'operational_events') }} e
),
bill as (
    select
        station_code,
        cast(null as string),
        finding_type,
        'billing_audit',
        'sql_rule',
        period_start,
        period_end,
        invoice_number,
        detail,
        cast(null as double),
        amount_at_stake_eur
    from {{ ref('mart_billing_findings') }}
),
ev as (
    select * from ops
    union all
    select * from bill
),
matched as (
    select
        ev.*,
        coalesce(
            -- operational: same station and type, overlapping the incident (small tolerance)
            (select min(g.start_date) from {{ ref('stg_gt_incidents') }} g
              where g.station_code = ev.station_code and g.anomaly_type = ev.anomaly_type
                and ev.start_date <= {{ dbt.dateadd('day', 7, 'g.end_date') }}
                and ev.end_date >= {{ dbt.dateadd('day', -3, 'g.start_date') }}),
            null) as matched_incident_start,
        (select count(*) from {{ ref('stg_gt_billing_errors') }} b
          where b.station_code = ev.station_code and b.error_type = ev.anomaly_type
            and b.billing_month = cast(year(ev.end_date) as string) || '-'
                                  || lpad(cast(month(ev.end_date) as string), 2, '0')) as matched_billing_errors
    from ev
)
select
    row_number() over (order by m.station_code, m.start_date, m.anomaly_type) as anomaly_event_key,
    s.station_key,
    p.pump_key,
    m.anomaly_type                                   as anomaly_type_key,
    {{ date_key('m.start_date') }}                   as start_date_key,
    {{ date_key('m.end_date') }}                     as end_date_key,
    m.start_date,
    m.end_date,
    datediff('day', m.start_date, m.end_date) + 1    as duration_days,
    m.detection_source,
    m.detector,
    m.invoice_number,
    m.evidence,
    m.score,
    m.amount_at_stake_eur,
    m.matched_incident_start,
    case when m.detection_source = 'billing_audit' then m.matched_billing_errors > 0
         else m.matched_incident_start is not null end as is_true_positive,
    case when m.matched_incident_start is not null
         then datediff('day', m.matched_incident_start, m.start_date) end as detection_delay_days
from matched m
join {{ ref('dim_station') }} s on s.station_code = m.station_code
left join {{ ref('dim_pump') }} p on p.station_code = m.station_code and p.pump_code = m.pump_code
