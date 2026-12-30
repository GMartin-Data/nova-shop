-- 01_users.sql — Named (human) users, members of a group role: greg and nora are engineers,
-- lea and samir analysts. The groups carry the rights (sql/30_access.sql), never the users.
-- Run: ops/bootstrap_db.sh (psql -d postgres, role postgres). Replayable.
-- Good when: the final query shows the 4 users, with login, each member of one group.
-- No password here (public repository): set by ops/set_passwords.sh.

do $$
begin
    if not exists (select from pg_roles where rolname = 'greg') then
        create role greg login;
    end if;
    if not exists (select from pg_roles where rolname = 'nora') then
        create role nora login;
    end if;
    if not exists (select from pg_roles where rolname = 'lea') then
        create role lea login;
    end if;
    if not exists (select from pg_roles where rolname = 'samir') then
        create role samir login;
    end if;
end
$$;

grant engineer to greg, nora;
grant analyst to lea, samir;

-- Like etl_service: what an engineer creates (dbt dev models included) is owned by engineer.
-- Nothing similar for the analysts: they create nothing.
alter role greg set role engineer;
alter role nora set role engineer;

select
    r.rolname,
    r.rolcanlogin,
    coalesce(string_agg(g.rolname, ',' order by g.rolname), '') as member_of
from pg_roles as r
left join pg_auth_members as m on r.oid = m.member
left join pg_roles as g on m.roleid = g.oid
where r.rolname in ('greg', 'nora', 'lea', 'samir')
group by r.rolname, r.rolcanlogin
order by r.rolname;
