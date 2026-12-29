-- 22_lots_charges.sql — Batches whose whole chain has succeeded, written by etl/lots.py.
-- Run: ops/bootstrap_db.sh (psql -d novashop_olap, role postgres, then engineer). Replayable.
-- Good when: the final query shows oltp_src.lots_charges owned by engineer.
-- The DAG reads it to choose the next batch: the snapshots must see the batches in order.

-- Objects belong to the current role: create them as engineer, not as postgres.
set role engineer;

create table if not exists oltp_src.lots_charges (
    lot text primary key,
    date_traitement timestamp not null
);

select
    c.relname as table_name,
    c.relowner::regrole as table_owner
from pg_class as c
where c.oid = 'oltp_src.lots_charges'::regclass;
