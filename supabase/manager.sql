create function private.grant_manager(employee_email text) returns void language plpgsql security definer set search_path='' as $$
declare employee uuid;
begin
 if not exists(select from public.staff_roles where user_id=auth.uid() and role='admin') then
 raise exception 'role_required' using errcode='42501'; end if;
 select id into strict employee from auth.users where lower(email)=lower(trim(employee_email))
 and email_confirmed_at is not null and deleted_at is null and not is_anonymous;
 insert into public.staff_roles(user_id,role) values(employee,'manager')
 on conflict(user_id) do update set role='manager' where public.staff_roles.role<>'admin';
end $$;
create function public.grant_manager(employee_email text) returns void language sql security invoker set search_path='' as $$select private.grant_manager(employee_email)$$;
revoke all on function private.grant_manager(text),public.grant_manager(text) from public,anon;
grant execute on function private.grant_manager(text),public.grant_manager(text) to authenticated;
