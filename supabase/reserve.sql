create function private.reserve_id(firm uuid,party uuid) returns bigint language plpgsql security definer set search_path='' as $$
declare n bigint; ready boolean; existing bigint; begin
 if not exists(select from public.company_users m join public.staff_roles s using(user_id)
 where m.company_id=firm and m.user_id=auth.uid() and s.role in ('admin','manager','accountant'))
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
create function public.reserve_id(firm uuid,party uuid) returns bigint language sql security invoker set search_path='' as $$select private.reserve_id(firm,party)$$;
revoke all on function private.reserve_id(uuid,uuid),public.reserve_id(uuid,uuid) from public,anon;
grant execute on function private.reserve_id(uuid,uuid),public.reserve_id(uuid,uuid) to authenticated;
