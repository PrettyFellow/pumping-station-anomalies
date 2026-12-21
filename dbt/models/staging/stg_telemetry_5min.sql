select
    station_code,
    cast(ts_utc as timestamp)       as ts_utc,
    flow_m3h,
    pressure_bar,
    level_m,
    power_kw,
    datalogger_vendor
from {{ source('silver', 'telemetry_5min') }}
