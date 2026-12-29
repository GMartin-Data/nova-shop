with source as (
    select * from {{ source('oltp_src', 'categories') }}
)

select
    categorie_id,
    libelle
from source
