{#- Real schema names (marts, snapshots...) for the prod target only; every other target keeps
    the dbt default, <target schema>_<layer> (dev_marts), so development never writes there. -#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if target.name == 'prod' and custom_schema_name is not none -%}
        {{ custom_schema_name | trim }}
    {%- else -%}
        {{ default__generate_schema_name(custom_schema_name, node) }}
    {%- endif -%}
{%- endmacro %}
