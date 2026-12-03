-- 20_oltp_tables.sql — OLTP tables (types, primary and foreign keys) and the rejects table.
-- Run: ops/bootstrap_db.sh (psql -d novashop_oltp, role postgres, then engineer). Replayable.
-- Good when: the final query lists 5 tables in schema oltp, all owned by engineer.
-- "if not exists" never alters an existing table: to change a definition, drop the table
-- and replay the batches (they are the source of truth).
-- The check constraints are a safety net: the ETL rejects bad rows first, with a reason.

-- Objects belong to the current role: create them as engineer, not as postgres.
set role engineer;

create table if not exists oltp.categories (
    categorie_id integer primary key,
    libelle text not null check (libelle <> ''),
    updated_at timestamp not null,
    date_traitement timestamp not null
);

create table if not exists oltp.produits (
    produit_id integer primary key,
    libelle text not null check (libelle <> ''),
    categorie_id integer not null references oltp.categories (categorie_id),
    prix numeric(10, 2) not null check (prix > 0),
    updated_at timestamp not null,
    date_traitement timestamp not null
);

create table if not exists oltp.clients (
    client_id integer primary key,
    nom text not null,
    prenom text not null,
    email text not null,
    telephone text,
    adresse text,
    ville text,
    code_postal text check (code_postal ~ '^[0-9]{5}$'),
    date_naissance date,
    updated_at timestamp not null,
    date_traitement timestamp not null
);

create table if not exists oltp.ventes (
    vente_id integer primary key,
    date_vente date not null,
    client_id integer not null references oltp.clients (client_id),
    produit_id integer not null references oltp.produits (produit_id),
    quantite integer not null check (quantite > 0),
    montant numeric(10, 2) not null check (montant > 0),
    date_traitement timestamp not null
);

-- One row per rejected CSV line, kept as read (text values), with the first failed rule.
create table if not exists oltp.rejets (
    rejet_id bigint generated always as identity primary key,
    lot text not null,
    fichier text not null,
    numero_ligne integer not null,
    donnees jsonb not null,
    motif text not null,
    date_traitement timestamp not null,
    -- Replaying a batch must not duplicate its rejects (insert ... on conflict do nothing).
    unique (lot, fichier, numero_ligne)
);

select
    c.relname as table_name,
    c.relowner::regrole as table_owner
from pg_class as c
inner join pg_namespace as n on c.relnamespace = n.oid
where n.nspname = 'oltp' and c.relkind = 'r'
order by c.relname;
