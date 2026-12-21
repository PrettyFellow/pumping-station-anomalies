select
    invoice_number,
    line_no,
    line_type,
    tariff_period as tariff_period_code,
    unit,
    quantity,
    unit_price,
    amount
from {{ source('silver', 'invoice_line') }}
