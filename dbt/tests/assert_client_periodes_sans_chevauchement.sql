-- Each version ends exactly when the next one starts: no overlap, no gap. Good when: no row.
with versions as (
    select
        client_id,
        valide_du,
        valide_au,
        lead(valide_du) over (partition by client_id order by valide_du) as debut_suivante
    from {{ ref('dim_client') }}
)

select *
from versions
where valide_au <= valide_du or valide_au is distinct from debut_suivante
