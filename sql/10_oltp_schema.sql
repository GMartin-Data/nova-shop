-- 10_oltp_schema.sql — Schema oltp of the production database, owned by engineer.
-- Run: ops/bootstrap_db.sh (psql -d novashop_oltp, role postgres, then engineer). Replayable.
-- Good when: the final query shows schema oltp owned by engineer.

-- Objects belong to the current role: create them as engineer, not as postgres.
set role engineer;

create schema if not exists oltp;

select
    nspname as schema_name,
    nspowner::regrole as schema_owner
from pg_namespace
where nspname = 'oltp';
