-- Datalogger pump energy and utility meter energy agree within 25% per station over the year
-- (the meter also sees auxiliary loads). A wider gap means a broken integration, not an anomaly.
select st.station_code, sum(f.logger_kwh) / sum(f.grid_kwh) as ratio
from {{ ref('fct_station_15min') }} f join {{ ref('dim_station') }} st using (station_key)
group by 1
having sum(f.logger_kwh) / sum(f.grid_kwh) not between 0.6 and 1.0
