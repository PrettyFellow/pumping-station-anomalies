select
    invoice_number,
    supplier_code,
    cpe,
    contract_id,
    issue_date,
    period_start,
    period_end,
    datediff('day', period_start, period_end) + 1 as period_days,
    reading_type,
    net_amount,
    vat_rate,
    vat_amount,
    total_amount
from {{ source('silver', 'invoice_header') }}
