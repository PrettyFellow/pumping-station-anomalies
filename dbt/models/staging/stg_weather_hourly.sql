select
    station_code,
    cast(ts_utc as timestamp) as ts_utc,
    temperature_c,
    precipitation_mm,
    relative_humidity_pct
from {{ source('silver', 'weather_hourly') }}
