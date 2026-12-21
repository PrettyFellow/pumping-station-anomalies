select
    anomaly_type_code as anomaly_type_key,
    domain,
    anomaly_type_name,
    detection_method,
    recommended_action
from {{ ref('anomaly_types') }}
