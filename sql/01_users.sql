-- 01_users.sql — Named (human) users, members of a group role. Phase 5 adds the others.
-- Run: ops/bootstrap_db.sh (psql -d postgres, role postgres). Replayable.
-- Good when: the final query shows greg, with login, member of engineer.
-- No password here (public repository): set by ops/set_passwords.sh.

do $$
begin
    if not exists (select from pg_roles where rolname = 'greg') then
        create role greg login;
    end if;
end
$$;

grant engineer to greg;

-- Like etl_service: what greg creates (dbt dev models included) is owned by engineer.
alter role greg set role engineer;

select
    r.rolname,
    r.rolcanlogin,
    coalesce(string_agg(g.rolname, ',' order by g.rolname), '') as member_of
from pg_roles as r
left join pg_auth_members as m on r.oid = m.member
left join pg_roles as g on m.roleid = g.oid
where r.rolname = 'greg'
group by r.rolname, r.rolcanlogin;
