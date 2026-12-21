select
    cast(interval_start_utc as timestamp) as interval_start_utc,
    market_date,
    price_pt_eur_mwh,
    source_resolution_min
from {{ source('silver', 'market_price_15min') }}
