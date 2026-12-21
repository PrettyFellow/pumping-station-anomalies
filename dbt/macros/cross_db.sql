{# The few expressions that differ between DuckDB (local) and Spark SQL (Databricks). #}

{% macro to_local(ts) %}{{ return(adapter.dispatch('to_local')(ts)) }}{% endmacro %}
{% macro default__to_local(ts) %}from_utc_timestamp({{ ts }}, '{{ var("local_tz") }}'){% endmacro %}
{% macro duckdb__to_local(ts) %}timezone('{{ var("local_tz") }}', ({{ ts }})::timestamptz){% endmacro %}

{% macro floor_15min(ts) %}{{ return(adapter.dispatch('floor_15min')(ts)) }}{% endmacro %}
{% macro default__floor_15min(ts) %}timestamp_seconds(floor(unix_timestamp({{ ts }}) / 900) * 900){% endmacro %}
{% macro duckdb__floor_15min(ts) %}time_bucket(interval '15 minutes', {{ ts }}){% endmacro %}

{% macro add_minutes(ts, n) %}{{ return(adapter.dispatch('add_minutes')(ts, n)) }}{% endmacro %}
{% macro default__add_minutes(ts, n) %}timestampadd(MINUTE, {{ n }}, {{ ts }}){% endmacro %}
{% macro duckdb__add_minutes(ts, n) %}({{ ts }} + to_minutes(cast({{ n }} as bigint))){% endmacro %}

{% macro minutes_between(a, b) %}{{ return(adapter.dispatch('minutes_between')(a, b)) }}{% endmacro %}
{% macro default__minutes_between(a, b) %}((unix_timestamp({{ b }}) - unix_timestamp({{ a }})) / 60){% endmacro %}
{% macro duckdb__minutes_between(a, b) %}(epoch({{ b }}) - epoch({{ a }})) / 60{% endmacro %}

{% macro date_key(d) %}cast(year({{ d }}) * 10000 + month({{ d }}) * 100 + day({{ d }}) as int){% endmacro %}

{# 15-minute UTC spine covering the local-date range in vars. #}
{% macro quarter_hour_spine() %}{{ return(adapter.dispatch('quarter_hour_spine')()) }}{% endmacro %}
{% macro default__quarter_hour_spine() %}
select explode(sequence(
    to_utc_timestamp(timestamp '{{ var("start_date") }} 00:00:00', '{{ var("local_tz") }}'),
    to_utc_timestamp(date_add(date '{{ var("end_date") }}', 1), '{{ var("local_tz") }}') - interval 15 minutes,
    interval 15 minutes)) as interval_start_utc
{% endmacro %}
{% macro duckdb__quarter_hour_spine() %}
select unnest(generate_series(
    timezone('UTC', timezone('{{ var("local_tz") }}', timestamp '{{ var("start_date") }} 00:00:00')),
    timezone('UTC', timezone('{{ var("local_tz") }}', cast(date '{{ var("end_date") }}' + 1 as timestamp))) - interval 15 minutes,
    interval 15 minutes)) as interval_start_utc
{% endmacro %}

{% macro date_spine() %}{{ return(adapter.dispatch('date_spine')()) }}{% endmacro %}
{% macro default__date_spine() %}
select explode(sequence(date '{{ var("start_date") }}', date '{{ var("end_date") }}', interval 1 day)) as date_day
{% endmacro %}
{% macro duckdb__date_spine() %}
select cast(unnest(generate_series(date '{{ var("start_date") }}', date '{{ var("end_date") }}', interval 1 day)) as date) as date_day
{% endmacro %}

{# Day of week with Sunday = 0 ... Saturday = 6 on every engine. #}
{% macro dow0(d) %}{{ return(adapter.dispatch('dow0')(d)) }}{% endmacro %}
{% macro default__dow0(d) %}(dayofweek({{ d }}) - 1){% endmacro %}
{% macro duckdb__dow0(d) %}dayofweek({{ d }}){% endmacro %}
