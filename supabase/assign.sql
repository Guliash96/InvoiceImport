create function private.assign_company(firm uuid, employee_email text) returns void language plpgsql security definer set search_path='' as $$
declare employee uuid;
begin
 if not exists(select from public.staff_roles s join public.company_users m using(user_id)
 where s.user_id=auth.uid() and s.role in ('admin','manager') and m.company_id=firm)
 then raise exception 'role_required' using errcode='42501'; end if;
 select id into strict employee from auth.users where lower(email)=lower(trim(employee_email))
 and email_confirmed_at is not null and deleted_at is null and not is_anonymous;
 insert into public.staff_roles(user_id,role) values(employee,'accountant') on conflict do nothing;
 insert into public.company_users(company_id,user_id) values(firm,employee) on conflict do nothing;
 if found then
 insert into public.audit_log(company_id,actor,event) values(firm,auth.uid(),'assigned:'||employee::text);
 end if;
end $$;
create function public.assign_company(firm uuid,employee_email text) returns void language sql security invoker set search_path='' as $$select private.assign_company(firm,employee_email)$$;
revoke all on function private.assign_company(uuid,text),public.assign_company(uuid,text) from public,anon;
grant execute on function private.assign_company(uuid,text),public.assign_company(uuid,text) to authenticated;