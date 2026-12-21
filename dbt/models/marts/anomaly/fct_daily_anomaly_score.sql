-- Grain: one station x one day. Continuous scores behind the events (for the dashboard),
-- plus the unsupervised Isolation Forest score as a second opinion.
select
    s.station_key,
    {{ date_key('cast(d.local_date as date)') }} as date_key,
    cast(d.local_date as date)                   as local_date,
    d.leak_z,
    d.ponta_z,
    d.tanphi_z,
    d.logger_grid_z,
    greatest(coalesce(d.se_z_B1, -99), coalesce(d.se_z_B2, -99), coalesce(d.se_z_B3, -99)) as max_pump_se_z,
    d.iforest_score,
    d.iforest_flag,
    d.iforest_top_feature
from {{ source('detections', 'daily_scores') }} d
join {{ ref('dim_station') }} s on s.station_code = d.station_code
