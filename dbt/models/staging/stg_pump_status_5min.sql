select
    station_code,
    station_code || '-' || pump_code as pump_id,
    pump_code,
    cast(ts_utc as timestamp)          as ts_utc,
    cast(running as int)               as running
from {{ source('silver', 'pump_status_5min') }}
