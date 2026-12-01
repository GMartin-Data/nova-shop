-- 00_roles.sql — Base roles: groups engineer and analyst, service accounts etl_service and dbt_ro.
-- Run: ops/bootstrap_db.sh (psql -d postgres, role postgres). Replayable.
-- Good when: the final query lists the 4 roles and etl_service is a member of engineer.
-- No password here (public repository): service passwords are set by ops/set_passwords.sh.

-- create role has no "if not exists": guard each creation.
do $$
begin
    if not exists (select from pg_roles where rolname = 'engineer') then
        create role engineer nologin;
    end if;
    if not exists (select from pg_roles where rolname = 'analyst') then
        create role analyst nologin;
    end if;
    if not exists (select from pg_roles where rolname = 'etl_service') then
        create role etl_service login;
    end if;
    if not exists (select from pg_roles where rolname = 'dbt_ro') then
        create role dbt_ro login;
    end if;
end
$$;

-- Defaults give both options: INHERIT (privileges used automatically) and SET (set role).
-- The explicit form "with inherit true, set true" (PostgreSQL 16+) is not parsed by sqlfluff.
grant engineer to etl_service;

-- Every session of etl_service starts as engineer, so whatever it creates (ETL tables,
-- dbt models in prod) is owned by engineer, not by the service account.
alter role etl_service set role engineer;

select
    r.rolname,
    r.rolcanlogin,
    r.rolsuper,
    coalesce(string_agg(g.rolname, ',' order by g.rolname), '') as member_of
from pg_roles as r
left join pg_auth_members as m on r.oid = m.member
left join pg_roles as g on m.roleid = g.oid
where r.rolname in ('engineer', 'analyst', 'etl_service', 'dbt_ro')
group by r.rolname, r.rolcanlogin, r.rolsuper
order by r.rolname;
