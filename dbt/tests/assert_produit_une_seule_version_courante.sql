-- Exactly one current version per produit. Good when: no row.
select produit_id
from {{ ref('dim_produit') }}
group by produit_id
having count(*) filter (where est_courant) <> 1
