-- One row per day between the first and the last sale; empty, without error, before any sale.
with bornes as (
    select
        min(date_vente) as premiere,
        max(date_vente) as derniere
    from {{ ref('stg_ventes') }}
),

jours as (
    select generate_series(premiere, derniere, interval '1 day')::date as date_complete
    from bornes
)

select
    date_complete,
    to_char(date_complete, 'YYYYMMDD')::integer as date_id,
    extract(year from date_complete)::integer as annee,
    extract(quarter from date_complete)::integer as trimestre,
    extract(month from date_complete)::integer as mois,
    extract(isodow from date_complete)::integer as jour_semaine
from jours
