-- How much each station pays for pumping in ponta, and what moving that energy to vazio
-- would save at the station's own prices (an upper bound: tank capacity permitting).
with m as (
    select
        f.station_key,
        cast(floor(f.date_key / 100) as int)                              as year_month,
        sum(f.grid_kwh)                                                    as grid_kwh,
        sum(case when f.tariff_period_key = 'P' then f.grid_kwh end)       as ponta_kwh,
        sum(case when f.tariff_period_key = 'P' then f.energy_cost_eur end) as ponta_cost_eur,
        sum(case when f.tariff_period_key in ('VN', 'SV') then f.energy_cost_eur end)
          / nullif(sum(case when f.tariff_period_key in ('VN', 'SV') then f.grid_kwh end), 0) as vazio_price,
        sum(f.energy_cost_eur)                                             as energy_cost_eur,
        sum(f.volume_pumped_m3)                                            as volume_pumped_m3
    from {{ ref('fct_station_15min') }} f
    group by 1, 2
)
select
    m.*,
    m.ponta_kwh / nullif(m.grid_kwh, 0)                       as ponta_share,
    m.ponta_cost_eur - m.ponta_kwh * m.vazio_price            as shift_saving_eur,
    m.energy_cost_eur / nullif(m.volume_pumped_m3, 0)         as energy_cost_eur_m3
from m
