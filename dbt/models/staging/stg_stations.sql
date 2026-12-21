select
    station_code, station_name, municipality, latitude, longitude, datalogger_vendor,
    tank_area_m2, static_head_m, cpe, cast(commissioned as date) as commissioned_date
from {{ source('silver', 'stations') }}
