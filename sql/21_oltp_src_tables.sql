-- 21_oltp_src_tables.sql — Raw copy of the 4 OLTP tables in the warehouse, the sources of dbt.
-- Run: ops/bootstrap_db.sh (psql -d novashop_olap, role postgres, then engineer). Replayable.
-- Good when: the final query lists 4 tables in schema oltp_src, all owned by engineer.
-- Same columns and types as sql/20_oltp_tables.sql, without keys nor checks: production
-- already enforces them, and the dbt tests check the keys again on this side.
-- etl/warehouse.py empties and refills these tables; it never drops them (dbt views read them).

-- Objects belong to the current role: create them as engineer, not as postgres.
set role engineer;

create table if not exists oltp_src.categories (
    categorie_id integer,
    libelle text,
    updated_at timestamp,
    date_traitement timestamp
);

create table if not exists oltp_src.produits (
    produit_id integer,
    libelle text,
    categorie_id integer,
    prix numeric(10, 2),
    updated_at timestamp,
    date_traitement timestamp
);

create table if not exists oltp_src.clients (
    client_id integer,
    nom text,
    prenom text,
    email text,
    telephone text,
    adresse text,
    ville text,
    code_postal text,
    date_naissance date,
    updated_at timestamp,
    date_traitement timestamp
);

create table if not exists oltp_src.ventes (
    vente_id integer,
    date_vente date,
    client_id integer,
    produit_id integer,
    quantite integer,
    montant numeric(10, 2),
    date_traitement timestamp
);

select
    c.relname as table_name,
    c.relowner::regrole as table_owner
from pg_class as c
inner join pg_namespace as n on c.relnamespace = n.oid
where n.nspname = 'oltp_src' and c.relkind = 'r'
order by c.relname;
