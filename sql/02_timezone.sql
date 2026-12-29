-- 02_timezone.sql — One clock for the whole chain: both databases run in Europe/Paris.
-- Run: ops/bootstrap_db.sh (psql -d postgres, role postgres, after the databases exist).
-- Replayable. Applies to sessions opened afterwards, not to the current one.
-- Good when: the final query lists TimeZone=Europe/Paris for the 2 databases.
-- Why: the ETL stamps date_traitement with the local time of its host. The server defaults
-- to UTC, so the snapshot dates (valide_du) would be one or two hours behind.

alter database novashop_oltp set timezone to 'Europe/Paris';
alter database novashop_olap set timezone to 'Europe/Paris';

select
    d.datname as database_name,
    s.setconfig as database_config
from pg_db_role_setting as s
inner join pg_database as d on s.setdatabase = d.oid
where s.setrole = 0 and d.datname in ('novashop_oltp', 'novashop_olap')
order by d.datname;
