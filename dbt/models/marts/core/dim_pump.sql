select
    row_number() over (order by p.pump_id) as pump_key,
    p.pump_id,
    s.station_key,
    p.station_code,
    p.pump_code,
    p.role_default,
    p.rated_flow_m3h,
    p.rated_head_m,
    p.rated_efficiency,
    p.motor_kw,
    -- hydraulic energy at the best efficiency point, kWh per m3, for comparison
    9.81 * p.rated_head_m / 3600 / (p.rated_efficiency * 0.93) as rated_specific_energy_kwh_m3
from {{ ref('stg_pumps') }} p
join {{ ref('dim_station') }} s using (station_code)
