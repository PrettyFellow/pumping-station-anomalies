select
    row_number() over (order by s.station_code) as station_key,
    s.station_code,
    s.station_name,
    s.municipality,
    s.latitude,
    s.longitude,
    s.datalogger_vendor,
    s.tank_area_m2,
    s.static_head_m,
    s.cpe,
    p.installed_pumps,
    p.installed_motor_kw,
    s.commissioned_date
from {{ ref('stg_stations') }} s
left join (
    select station_code, count(*) as installed_pumps, sum(motor_kw) as installed_motor_kw
    from {{ ref('stg_pumps') }} group by 1
) p using (station_code)
