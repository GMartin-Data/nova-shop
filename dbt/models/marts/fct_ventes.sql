-- One row per sale, insert only. A sale keeps the version current when it was loaded:
-- a full refresh would link every sale to the versions current today, so it is disabled.
{{ config(
    materialized='incremental',
    incremental_strategy='append',
    full_refresh=false
) }}

with ventes as (
    select * from {{ ref('stg_ventes') }}
),

clients as (
    select * from {{ ref('dim_client') }}
    where est_courant
),

produits as (
    select * from {{ ref('dim_produit') }}
    where est_courant
)

-- Left joins: a sale without its client or product must never disappear silently. The
-- relationships tests on the source stop the build before such a sale is inserted.
select
    ventes.vente_id,
    clients.client_sk,
    produits.produit_sk,
    ventes.date_id,
    ventes.quantite,
    ventes.montant
from ventes
left join clients on ventes.client_id = clients.client_id
left join produits on ventes.produit_id = produits.produit_id
{% if is_incremental() %}
    where not exists (
        select 1 from {{ this }} as deja
        where deja.vente_id = ventes.vente_id
    )
{% endif %}
