select
    tariff_period_code                 as tariff_period_key,
    tariff_period_name_pt,
    tariff_period_name_en,
    price_rank,
    cast(is_outside_vazio as boolean)  as is_outside_vazio
from {{ ref('tariff_periods') }}
