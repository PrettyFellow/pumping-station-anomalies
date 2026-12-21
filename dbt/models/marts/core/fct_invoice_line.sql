-- Grain: one invoice line. invoice_number is a degenerate dimension.
-- contract_key = the contract version valid at the start of the billed period (SCD2 as-of).
select
    h.invoice_number,
    l.line_no,
    s.station_key,
    c.contract_key,
    h.supplier_code                       as supplier_key,
    {{ date_key('h.issue_date') }}        as issue_date_key,
    {{ date_key('h.period_start') }}      as period_start_date_key,
    {{ date_key('h.period_end') }}        as period_end_date_key,
    l.tariff_period_code                  as tariff_period_key,
    l.line_type,
    l.unit,
    l.quantity,
    l.unit_price,
    l.amount,
    h.reading_type
from {{ ref('stg_invoice_line') }} l
join {{ ref('stg_invoice_header') }} h using (invoice_number)
join {{ ref('dim_station') }} s on s.cpe = h.cpe
left join {{ ref('dim_contract') }} c
  on c.cpe = h.cpe and h.period_start >= c.valid_from and h.period_start < c.valid_to
