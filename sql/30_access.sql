-- 30_access.sql — Access rights: who connects to which database, who reads which schema.
-- Run: ops/bootstrap_db.sh (psql -d novashop_olap, role postgres, then engineer). Replayable.
-- Good when: ops/check_access.sh passes; here, the final query lists 5 default privileges:
-- analyst on marts, dbt_ro on oltp_src and the 3 dev_* schemas.
-- Rights go to the group analyst, never to a person. engineer needs none: it owns everything.

-- Only the owner of an object gives rights on it: engineer is enough, no superuser needed.
set role engineer;

-- Every new database lets PUBLIC (any role) connect and create temporary tables.
-- Database rights are shared by the whole server: novashop_oltp can be set from here.
revoke all on database novashop_oltp from public;
revoke all on database novashop_olap from public;
grant connect on database novashop_olap to analyst, dbt_ro;

-- The analysts read marts only: snapshots and oltp_src hold phone numbers and birth dates.
grant usage on schema marts to analyst;
grant select on all tables in schema marts to analyst;

-- dbt_ro serves development: the raw copy and the dev schemas, not the real warehouse.
grant usage on schema oltp_src, dev_snapshots, dev_staging, dev_marts to dbt_ro;
grant select on all tables in schema oltp_src, dev_snapshots, dev_staging, dev_marts to dbt_ro;

-- dbt drops and recreates its tables at each build, and a grant dies with its table. These
-- rules give the right at creation, to every table or view that engineer will create there.
alter default privileges for role engineer in schema marts
grant select on tables to analyst;
alter default privileges for role engineer in schema oltp_src, dev_snapshots, dev_staging, dev_marts
grant select on tables to dbt_ro;

select
    n.nspname as schema_name,
    d.defaclrole::regrole as created_by,
    d.defaclacl as default_privileges
from pg_default_acl as d
inner join pg_namespace as n on d.defaclnamespace = n.oid
order by n.nspname;
