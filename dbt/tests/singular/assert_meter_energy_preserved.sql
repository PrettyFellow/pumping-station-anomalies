-- No energy lost or duplicated between silver and the fact table.
select s.cpe, s.kwh_silver, f.kwh_fact
from (select cpe, sum(active_kwh) as kwh_silver from {{ ref('stg_meter_15min') }} group by 1) s
join (select st.cpe, sum(f.grid_kwh) as kwh_fact
      from {{ ref('fct_station_15min') }} f join {{ ref('dim_station') }} st using (station_key)
      group by 1) f using (cpe)
where abs(s.kwh_silver - f.kwh_fact) > 0.01
