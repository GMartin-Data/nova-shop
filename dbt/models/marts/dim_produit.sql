-- Type 2: one row per version.
with versions as (
    select * from {{ ref('snap_produits') }}
)

select
    dbt_scd_id as produit_sk,
    produit_id,
    libelle,
    prix,
    categorie_id,
    dbt_valid_from as valide_du,
    dbt_valid_to as valide_au,
    dbt_valid_to is null as est_courant
from versions
