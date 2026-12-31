do $$ declare t text; begin
foreach t in array array['companies','accounts','contractors','contractor_ids','import_batches','invoices','invoice_items','postings','audit_log'] loop
 execute format('alter policy member on public.%I using (exists(select from public.staff_roles where user_id=(select auth.uid()) and role in (''manager'',''admin'')) or %I in (select company_id from public.company_users where user_id=(select auth.uid())))',t,case when t='companies' then 'id' else 'company_id' end);
end loop; end $$;
create table public.hidden_companies (
 user_id uuid not null default auth.uid() references public.staff_roles on delete cascade,
 company_id uuid not null references public.companies on delete cascade,primary key(user_id,company_id));
create index hidden_by_company on public.hidden_companies(company_id);
alter table public.hidden_companies enable row level security;
revoke all on public.hidden_companies from public,anon,authenticated;
grant select on public.hidden_companies to authenticated;
create policy own on public.hidden_companies for select to authenticated using(user_id=(select auth.uid()));
create function private.save_visibility(hidden uuid[]) returns void language plpgsql security definer set search_path='' as $$
begin
 if not exists(select from public.staff_roles where user_id=auth.uid() and role in ('manager','admin') for update)
 then raise exception 'role_required' using errcode='42501';end if;
 delete from public.hidden_companies where user_id=auth.uid();
 insert into public.hidden_companies(user_id,company_id) select auth.uid(),unnest(hidden);
end $$;
create function public.save_visibility(hidden uuid[]) returns void language sql security invoker set search_path='' as $$select private.save_visibility(hidden)$$;
revoke all on function private.save_visibility(uuid[]),public.save_visibility(uuid[]) from public,anon;
grant execute on function private.save_visibility(uuid[]),public.save_visibility(uuid[]) to authenticated;
create or replace function private.assign_company(firm uuid, employee_email text) returns void language plpgsql security definer set search_path='' as $$
declare employee uuid;
begin
 if not exists(select from public.staff_roles s
 where s.user_id=auth.uid() and s.role in ('admin','manager'))
 then raise exception 'role_required' using errcode='42501'; end if;
 select id into strict employee from auth.users where lower(email)=lower(trim(employee_email))
 and email_confirmed_at is not null and deleted_at is null and not is_anonymous;
 insert into public.staff_roles(user_id,role) values(employee,'accountant') on conflict do nothing;
 insert into public.company_users(company_id,user_id) values(firm,employee) on conflict do nothing;
 if found then
 insert into public.audit_log(company_id,actor,event) values(firm,auth.uid(),'assigned:'||employee::text);
 end if;
end $$;
create or replace function public.assign_company(firm uuid,employee_email text) returns void language sql security invoker set search_path='' as $$select private.assign_company(firm,employee_email)$$;
revoke all on function private.assign_company(uuid,text),public.assign_company(uuid,text) from public,anon;
grant execute on function private.assign_company(uuid,text),public.assign_company(uuid,text) to authenticated;
create or replace function private.reserve_id(firm uuid,party uuid) returns bigint language plpgsql security definer set search_path='' as $$
declare n bigint; ready boolean; existing bigint; begin
 if not exists(select from public.staff_roles s where s.user_id=auth.uid() and
 (s.role in ('admin','manager') or (s.role='accountant' and exists(select from public.company_users m where m.user_id=s.user_id and m.company_id=firm))))
 then raise exception 'role_required' using errcode='42501'; end if;
 select next_id,ids_ready into n,ready from public.companies where id=firm for update;
 if not exists(select from public.contractors where company_id=firm and id=party and active) then raise exception 'invalid_card'; end if;
 select txt_id into existing from public.contractor_ids where company_id=firm and contractor_id=party;
 if found then return existing; end if;
 if ready is not true then raise exception 'id_history_required'; end if;
 while n<=799999999 loop
 exit when not exists(select from public.contractor_ids where company_id=firm and txt_id=n)
 and (select sum(substr(lpad(n::text,10,'0'),i,1)::int*(array[6,5,7,2,3,4,5,6,7])[i])%11 from generate_series(1,9)i)<>n%10
 and (select sum(substr(lpad(n::text,11,'0'),i,1)::int*(array[1,3,7,9,1,3,7,9,1,3,1])[i])%10 from generate_series(1,11)i)<>0;
 n:=n+1; end loop;
 if n>799999999 then raise exception 'no_ids'; end if;
 insert into public.contractor_ids values(firm,party,n);
 update public.companies set next_id=n+1 where id=firm;
 insert into public.audit_log(company_id,actor,event) values(firm,auth.uid(),'reserve_id');
 return n; end $$;
