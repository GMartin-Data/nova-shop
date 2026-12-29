with source as (
    select * from {{ source('oltp_src', 'ventes') }}
)

select
    vente_id,
    date_vente,
    client_id,
    produit_id,
    quantite,
    montant,
    to_char(date_vente, 'YYYYMMDD')::integer as date_id
from source
