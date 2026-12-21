select holiday_date, holiday_name_pt, holiday_name_en, is_national
from {{ source('silver', 'holidays') }}
