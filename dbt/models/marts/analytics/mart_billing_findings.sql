-- Billing audit: one row per finding. Every rule is a plain, explainable SQL check;
-- amount_at_stake_eur estimates what the error costs (positive = overbilled).
{% set e_tol = var('energy_tolerance_pct') %}
{% set s_tol = var('split_tolerance_pct') %}
{% set p_tol = var('price_tolerance_pct') %}
{% set a_tol = var('amount_tolerance_eur') %}
with inv as (
    select i.*, st.station_code, c.contracted_power_kw, c.pricing,
           lag(i.period_end) over (partition by i.station_key order by i.period_start, i.issue_date_key) as prev_period_end,
           lag(i.period_start) over (partition by i.station_key order by i.period_start, i.issue_date_key) as prev_period_start
    from {{ ref('fct_invoice') }} i
    join {{ ref('dim_station') }} st using (station_key)
    left join {{ ref('dim_contract') }} c using (contract_key)
),
rec as (
    select invoice_number,
           sum(invoiced_kwh)                                          as invoiced_kwh,
           sum(metered_kwh)                                           as metered_kwh,
           sum(invoiced_energy_eur)                                   as invoiced_energy_eur,
           sum(invoiced_kwh * expected_unit_price)                    as repriced_energy_eur,
           sum(metered_kwh * coalesce(invoiced_unit_price, expected_unit_price)) as energy_at_metered_eur,
           max(abs(kwh_difference_pct))                               as max_period_diff_pct,
           max(abs(unit_price_difference_pct))                        as max_price_diff_pct
    from {{ ref('mart_invoice_reconciliation') }}
    group by 1
),
lines as (
    select invoice_number,
           sum(amount)                                                   as sum_lines,
           max(abs(amount - round(quantity * unit_price, 2)))            as max_line_error,
           sum(case when line_type = 'contracted_power' then quantity end) as contracted_kw_days,
           sum(case when line_type = 'contracted_power' then amount end)   as contracted_power_eur,
           max(case when line_type = 'contracted_power' then unit_price end) as contracted_power_price
    from {{ ref('fct_invoice_line') }}
    group by 1
),
findings as (
    -- 1. the same period billed again on another invoice
    select i.invoice_number, i.station_key, i.station_code, i.period_start, i.period_end,
           'duplicate_invoice' as finding_type,
           'Same period as an earlier invoice' as detail,
           i.total_amount as amount_at_stake_eur
    from inv i
    where i.period_start = i.prev_period_start and i.period_end = i.prev_period_end

    union all
    -- 2. period starts before the previous one ended (but is not a duplicate)
    select i.invoice_number, i.station_key, i.station_code, i.period_start, i.period_end,
           'period_overlap',
           'Starts ' || cast(i.prev_period_end as string) || ' + overlap of '
               || cast(datediff('day', i.period_start, i.prev_period_end) + 1 as string) || ' days',
           (datediff('day', i.period_start, i.prev_period_end) + 1) * 1.0 / i.period_days * i.net_amount
    from inv i
    where i.period_start <= i.prev_period_end
      and not (i.period_start = i.prev_period_start and i.period_end = i.prev_period_end)

    union all
    -- 3. estimated reading
    select i.invoice_number, i.station_key, i.station_code, i.period_start, i.period_end,
           'estimated_reading',
           'Estimated: ' || cast(round(r.invoiced_kwh) as string) || ' kWh billed vs '
               || cast(round(r.metered_kwh) as string) || ' kWh metered',
           r.invoiced_energy_eur - r.energy_at_metered_eur
    from inv i join rec r using (invoice_number)
    where i.reading_type = 'estimated'

    union all
    -- 4. real reading but total energy differs from the meter
    select i.invoice_number, i.station_key, i.station_code, i.period_start, i.period_end,
           'energy_mismatch',
           cast(round(100 * (r.invoiced_kwh - r.metered_kwh) / r.metered_kwh, 1) as string)
               || '% kWh vs meter',
           r.invoiced_energy_eur - r.energy_at_metered_eur
    from inv i join rec r using (invoice_number)
    where i.reading_type = 'real'
      and abs(r.invoiced_kwh - r.metered_kwh) / r.metered_kwh * 100 > {{ e_tol }}

    union all
    -- 5. total right, split across tariff periods wrong
    select i.invoice_number, i.station_key, i.station_code, i.period_start, i.period_end,
           'wrong_tariff_split',
           'Up to ' || cast(round(r.max_period_diff_pct, 1) as string) || '% per period',
           r.invoiced_energy_eur - r.energy_at_metered_eur
    from inv i join rec r using (invoice_number)
    where i.reading_type = 'real'
      and abs(r.invoiced_kwh - r.metered_kwh) / r.metered_kwh * 100 <= {{ e_tol }}
      and r.max_period_diff_pct > {{ s_tol }}

    union all
    -- 6. unit price differs from contract terms (fixed) or the OMIE formula (indexed)
    select i.invoice_number, i.station_key, i.station_code, i.period_start, i.period_end,
           'price_mismatch',
           'Unit price up to ' || cast(round(r.max_price_diff_pct, 2) as string) || '% off ('
               || i.pricing || ' contract)',
           r.invoiced_energy_eur - r.repriced_energy_eur
    from inv i join rec r using (invoice_number)
    where r.max_price_diff_pct > {{ p_tol }}

    union all
    -- 7. contracted power billed is not the one in the valid contract version (SCD2)
    select i.invoice_number, i.station_key, i.station_code, i.period_start, i.period_end,
           'contracted_power_not_updated',
           'Billed ' || cast(round(l.contracted_kw_days / i.period_days) as string)
               || ' kW, contract says ' || cast(round(i.contracted_power_kw) as string) || ' kW',
           l.contracted_power_eur - i.contracted_power_kw * i.period_days * l.contracted_power_price
    from inv i join lines l using (invoice_number)
    where abs(l.contracted_kw_days / i.period_days - i.contracted_power_kw) > 0.5

    union all
    -- 8. the invoice does not add up
    select i.invoice_number, i.station_key, i.station_code, i.period_start, i.period_end,
           'arithmetic_error',
           'lines ' || cast(round(l.sum_lines, 2) as string) || ', net ' || cast(i.net_amount as string)
               || ', VAT ' || cast(i.vat_amount as string) || ', total ' || cast(i.total_amount as string),
           i.total_amount - round(l.sum_lines * (1 + i.vat_rate), 2)
    from inv i join lines l using (invoice_number)
    where abs(l.sum_lines - i.net_amount) > {{ a_tol }}
       or abs(round(i.net_amount * i.vat_rate, 2) - i.vat_amount) > {{ a_tol }}
       or abs(i.net_amount + i.vat_amount - i.total_amount) > {{ a_tol }}
       or l.max_line_error > {{ a_tol }}

    union all
    -- 9. a month with metered energy and no invoice covering it
    select null, m.station_key, st.station_code, min(m.local_date), max(m.local_date),
           'missing_invoice',
           cast(round(sum(m.grid_kwh)) as string) || ' kWh metered, not invoiced',
           sum(m.energy_cost_eur)
    from {{ ref('fct_station_15min') }} m
    join {{ ref('dim_station') }} st using (station_key)
    where not exists (
        select 1 from inv i
        where i.station_key = m.station_key and m.local_date between i.period_start and i.period_end)
    group by m.station_key, st.station_code, year(m.local_date), month(m.local_date)
    having sum(m.grid_kwh) > 0
)
select
    f.*,
    cast(floor({{ date_key('f.period_end') }} / 100) as int) as billing_year_month,
    d.anomaly_type_name,
    d.recommended_action
from findings f
left join {{ ref('dim_anomaly_type') }} d on d.anomaly_type_key = f.finding_type
