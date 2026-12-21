select station_code, error_type, left(cast(billing_month as string), 7) as billing_month, invoice_number
from {{ source('silver', 'gt_billing_errors') }}
