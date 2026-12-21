{# SCD2 integrity: the versions of one contract key never overlap in time. #}
{% test no_overlapping_versions(model) %}
select a.cpe, a.contract_key, b.contract_key as overlapping_key
from {{ model }} a
join {{ model }} b
  on a.cpe = b.cpe and a.contract_key < b.contract_key
 and a.valid_from < b.valid_to and b.valid_from < a.valid_to
{% endtest %}
