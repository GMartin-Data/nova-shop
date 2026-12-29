-- Type 2: one row per version. No phone nor birth date: the analysts do not need them.
with versions as (
    select * from {{ ref('snap_clients') }}
)

select
    dbt_scd_id as client_sk,
    client_id,
    nom,
    prenom,
    email,
    adresse,
    ville,
    code_postal,
    dbt_valid_from as valide_du,
    dbt_valid_to as valide_au,
    dbt_valid_to is null as est_courant
from versions
