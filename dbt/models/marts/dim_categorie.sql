-- Type 1: rebuilt at each run, a corrected label replaces the old one.
with categories as (
    select * from {{ ref('stg_categories') }}
)

select
    categorie_id,
    libelle
from categories
