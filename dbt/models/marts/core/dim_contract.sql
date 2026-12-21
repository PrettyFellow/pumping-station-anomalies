-- Slowly changing dimension, type 2: one row per contract version with its validity.
-- Facts join on cpe + date between valid_from and valid_to, so a July change in contracted
-- power is applied from July only, and the billing audit compares against the right version.
select
    row_number() over (order by c.cpe, c.valid_from) as contract_key,
    c.contract_id,
    c.cpe,
    s.station_code,
    c.supplier_code,
    c.supplier_name,
    c.pricing,
    c.contracted_power_kw,
    c.valid_from,
    coalesce(c.valid_to, date '9999-12-31')          as valid_to,
    c.valid_to is null                               as is_current,
    row_number() over (partition by c.cpe order by c.valid_from) as version
from {{ ref('stg_contracts') }} c
left join {{ ref('stg_stations') }} s on s.cpe = c.cpe
