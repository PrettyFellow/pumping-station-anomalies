-- OMIE price on the full spine. A missing market day (OMIE publishes no file now and then)
-- carries the last known price forward, which is also what the supplier billed.
select
    q.interval_start_utc,
    coalesce(m.price_pt_eur_mwh,
             last_value(m.price_pt_eur_mwh ignore nulls) over (
                 order by q.interval_start_utc rows between unbounded preceding and current row)
    ) as omie_price_eur_mwh,
    m.price_pt_eur_mwh is null as is_price_filled
from {{ ref('int_quarter_hours') }} q
left join {{ ref('stg_market_price_15min') }} m using (interval_start_utc)
