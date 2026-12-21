select station_code, anomaly_type, cast(start_date as date) as start_date,
       cast(end_date as date) as end_date, pump_code, magnitude
from {{ source('silver', 'gt_incidents') }}
