select
    contract_id, cpe, supplier_code, supplier_name, pricing,
    cast(contracted_power_kw as double)  as contracted_power_kw,
    cast(valid_from as date)             as valid_from,
    cast(valid_to as date)               as valid_to
from {{ source('silver', 'contracts') }}
