-- 11_olap_schemas.sql — Warehouse schemas (raw copy, history, staging, marts), owned by engineer.
-- Run: ops/bootstrap_db.sh (psql -d novashop_olap, role postgres, then engineer). Replayable.
-- Good when: the final query shows the 7 schemas owned by engineer.
-- dbt would create the dev_* schemas by itself, but sql/30_access.sql needs them to exist:
-- the rights on future tables are attached to a schema.

-- Objects belong to the current role: create them as engineer, not as postgres.
set role engineer;

create schema if not exists oltp_src;
create schema if not exists snapshots;
create schema if not exists staging;
create schema if not exists marts;

create schema if not exists dev_snapshots;
create schema if not exists dev_staging;
create schema if not exists dev_marts;

select
    nspname as schema_name,
    nspowner::regrole as schema_owner
from pg_namespace
where
    nspname in (
        'oltp_src', 'snapshots', 'staging', 'marts',
        'dev_snapshots', 'dev_staging', 'dev_marts'
    )
order by nspname;
