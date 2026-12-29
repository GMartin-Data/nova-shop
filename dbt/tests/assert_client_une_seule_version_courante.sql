-- Exactly one current version per client. Good when: no row.
select client_id
from {{ ref('dim_client') }}
group by client_id
having count(*) filter (where est_courant) <> 1
