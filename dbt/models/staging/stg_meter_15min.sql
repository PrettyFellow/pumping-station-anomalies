select
    cpe,
    cast(interval_start_utc as timestamp) as interval_start_utc,
    local_date,
    period_index,
    active_kwh,
    reactive_kvarh,
    reading_type,
    reading_type = 'E'                    as is_estimated
from {{ source('silver', 'meter_15min') }}
