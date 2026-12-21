-- Invoice vs utility meter vs datalogger, per invoice and tariff period.
-- The "expected" side is rebuilt from the 15-minute meter curve, the ERSE cycle,
-- the contract version (SCD2) and the OMIE price: an independent re-billing.
with inv as (
    select * from {{ ref('fct_invoice') }}
),
billed as (
    select invoice_number, tariff_period_key,
           sum(case when line_type = 'active_energy' then quantity end)   as invoiced_kwh,
           sum(case when line_type = 'active_energy' then amount end)     as invoiced_energy_eur,
           max(case when line_type = 'active_energy' then unit_price end) as invoiced_unit_price,
           sum(case when line_type = 'adjustment' then quantity end)      as adjustment_kwh
    from {{ ref('fct_invoice_line') }}
    where tariff_period_key is not null and line_type in ('active_energy', 'adjustment')
    group by 1, 2
),
metered as (
    select i.invoice_number, f.tariff_period_key,
           sum(f.grid_kwh)                                           as metered_kwh,
           sum(f.logger_kwh)                                         as logger_kwh,
           sum(f.energy_cost_eur)                                    as expected_energy_eur,
           sum(f.energy_cost_eur) / nullif(sum(f.grid_kwh), 0)       as expected_unit_price,
           sum(case when f.meter_is_estimated then f.grid_kwh end)  as metered_estimated_kwh
    from inv i
    join {{ ref('fct_station_15min') }} f
      on f.station_key = i.station_key
     and f.local_date between i.period_start and i.period_end
    group by 1, 2
)
select
    i.invoice_number,
    i.station_key,
    i.contract_key,
    i.supplier_key,
    i.period_start,
    i.period_end,
    i.reading_type,
    m.tariff_period_key,
    b.invoiced_kwh,
    m.metered_kwh,
    m.logger_kwh,
    b.adjustment_kwh,
    b.invoiced_kwh - m.metered_kwh                                    as kwh_difference,
    100 * (b.invoiced_kwh - m.metered_kwh) / nullif(m.metered_kwh, 0) as kwh_difference_pct,
    b.invoiced_unit_price,
    m.expected_unit_price,
    100 * (b.invoiced_unit_price - m.expected_unit_price)
        / nullif(m.expected_unit_price, 0)                            as unit_price_difference_pct,
    b.invoiced_energy_eur,
    m.expected_energy_eur,
    m.metered_estimated_kwh
from inv i
join metered m on m.invoice_number = i.invoice_number
left join billed b on b.invoice_number = i.invoice_number and b.tariff_period_key = m.tariff_period_key
