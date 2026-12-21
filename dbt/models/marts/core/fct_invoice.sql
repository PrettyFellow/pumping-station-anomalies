-- Grain: one invoice (header). Totals as printed by the supplier.
select
    h.invoice_number,
    s.station_key,
    c.contract_key,
    h.supplier_code                       as supplier_key,
    {{ date_key('h.issue_date') }}        as issue_date_key,
    {{ date_key('h.period_start') }}      as period_start_date_key,
    {{ date_key('h.period_end') }}        as period_end_date_key,
    h.period_start,
    h.period_end,
    h.period_days,
    h.reading_type,
    h.contract_id                         as contract_id_on_invoice,
    h.net_amount,
    h.vat_rate,
    h.vat_amount,
    h.total_amount
from {{ ref('stg_invoice_header') }} h
join {{ ref('dim_station') }} s on s.cpe = h.cpe
left join {{ ref('dim_contract') }} c
  on c.cpe = h.cpe and h.period_start >= c.valid_from and h.period_start < c.valid_to
