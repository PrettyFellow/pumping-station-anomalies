select distinct supplier_code as supplier_key, supplier_name
from {{ ref('stg_contracts') }}
