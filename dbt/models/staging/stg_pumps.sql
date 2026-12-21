select
    station_code || '-' || pump_code as pump_id,
    station_code, pump_code, role_default, rated_flow_m3h, rated_head_m, rated_efficiency,
    motor_kw
from {{ source('silver', 'pumps') }}
