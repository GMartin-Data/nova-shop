-- 11_olap_schemas.sql — Warehouse schemas (raw copy, history, staging, marts), owned by engineer.
-- Run: ops/bootstrap_db.sh (psql -d novashop_olap, role postgres, then engineer). Replayable.
-- Good when: the final query shows the 4 schemas owned by engineer.
-- The dev_* schemas are not created here: dbt creates them for its dev target.

-- Objects belong to the current role: create them as engineer, not as postgres.
set role engineer;

create schema if not exists oltp_src;
create schema if not exists snapshots;
create schema if not exists staging;
create schema if not exists marts;

select
    nspname as schema_name,
    nspowner::regrole as schema_owner
from pg_namespace
where nspname in ('oltp_src', 'snapshots', 'staging', 'marts')
order by nspname;
