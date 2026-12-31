-- Reuse the F2 ID range and checksum exclusions in a separate test namespace.
alter table public.contractors add column test_only boolean not null default false;
alter table public.companies add column test_next bigint not null default 700000001;
alter table public.invoices add column approval jsonb;
alter table public.import_batches add column manifest jsonb;
create table public.test_ids(
 company_id uuid, contractor_id uuid, txt_id bigint not null,
 primary key(company_id,contractor_id),unique(company_id,txt_id),
 foreign key(company_id,contractor_id) references public.contractors);
alter table public.test_ids enable row level security;
revoke all on public.test_ids from public,anon,authenticated;
grant select on public.test_ids to authenticated;
create policy member on public.test_ids for select to authenticated using(company_id in (select id from public.companies));
create function private.lock_review(firm uuid) returns void language plpgsql security definer set search_path='' as $$
begin

 if not exists(select from public.staff_roles s where s.user_id=auth.uid() and
 (s.role in ('admin','manager') or (s.role='accountant' and exists(select from public.company_users m where m.user_id=s.user_id and m.company_id=firm))))
 then raise exception 'role_required' using errcode='42501'; end if;

 perform from public.companies where id=firm for update;
 if not found then raise exception 'firm';end if;
end $$;
revoke all on function private.lock_review(uuid) from public,anon,authenticated;

create function private.approve_test(firm uuid, inv uuid, expected int, choice jsonb)
returns jsonb language plpgsql security definer set search_path='' as $$
declare
 v public.invoices; p public.contractors; party uuid; n bigint; existing bigint;
 card jsonb:=choice->'card'; tax text; own text; yr int; item jsonb; i int:=0;
 debit numeric:=0; credit numeric:=0; code text; val numeric; f jsonb;
begin
 perform private.lock_review(firm);
 select nip,year,test_next into own,yr,n from public.companies where id=firm;
 select * into strict v from public.invoices where company_id=firm and id=inv and revision=expected and batch_id is null for update;
 f:=v.fields->'fields';
 if (v.fields->>'checked')::boolean is not true or coalesce(v.fields->>'decision','')<>'' or f->>'currency' is distinct from 'PLN'
 or coalesce(f->>'kind','') not in ('invoice','advance') or coalesce(card->>'name','')='' then raise exception 'review';end if;
 tax:=nullif(case when v.seller_nip=own then f->>'buyer' else v.seller_nip end,'');
 if tax is distinct from nullif(card->>'nip','') or (tax is null and v.seller_nip<>own) then raise exception 'party';end if;
 party:=(choice->>'party')::uuid;
 if party is not null then
 select * into strict p from public.contractors where company_id=firm and id=party and (active or test_only) and not(address ? 'needsReview');
 if p.name<>card->>'name' or nullif(regexp_replace(upper(p.nip),'^PL|[ -]','','g'),'') is distinct from tax then raise exception 'conflict';end if;
 else
 if exists(select from public.contractors where company_id=firm and
 ((tax is not null and regexp_replace(upper(nip),'^PL|[ -]','','g')=tax)
 or lower(regexp_replace(name,'[^[:alnum:]]','','g'))=lower(regexp_replace(card->>'name','[^[:alnum:]]','','g'))))
 then raise exception 'conflict';end if;
 insert into public.contractors(company_id,name,nip,active,address,test_only)
 values(firm,card->>'name',tax,false,jsonb_build_object('ulica',card->>'street','dom',card->>'house','lokal',card->>'unit',
 'kodpocz',card->>'postalCode','miejscowosc',card->>'city'),true) returning id into party;
 end if;
 select txt_id into existing from public.test_ids where company_id=firm and contractor_id=party;
 if found then n:=existing;
 else
 while n<=799999999 loop
 exit when not exists(select from public.test_ids where company_id=firm and txt_id=n)
 and (select sum(substr(lpad(n::text,10,'0'),i,1)::int*(array[6,5,7,2,3,4,5,6,7])[i])%11 from generate_series(1,9)i)<>n%10
 and (select sum(substr(lpad(n::text,11,'0'),i,1)::int*(array[1,3,7,9,1,3,7,9,1,3,1])[i])%10 from generate_series(1,11)i)<>0;
 n:=n+1; end loop;
 if n>799999999 then raise exception 'no_ids'; end if;

 insert into public.test_ids values(firm,party,n);
 update public.companies set test_next=n+1 where id=firm;
 end if;
 delete from public.postings where company_id=firm and invoice_id=inv;
 for item in select value from jsonb_array_elements(choice->'postings') loop
 i:=i+1; code:=item->>'account'; val:=(item->>'amount')::numeric;
 if code ~ '^20[12]-3-1-([0-9]+|K)$' then code:=split_part(code,'-',1)||'-3-1';end if;
 if val<>round(val,2) then raise exception 'amount';end if;
 if item->>'side'='WN' then debit:=debit+val;else credit:=credit+val;end if;
 insert into public.postings values(firm,inv,i,yr,code,initcap(lower(item->>'side')),val);
 end loop;
 if i<2 or debit<>credit or debit is distinct from (f->>'gross')::numeric then raise exception 'balance';end if;
 choice:=choice||jsonb_build_object('party',party,'txtId',n::text,'revision',expected+1);
 update public.invoices set contractor_id=party,approval=choice,revision=revision+1,changed_at=now(),changed_by=auth.uid()
 where company_id=firm and id=inv;
 insert into public.audit_log(company_id,actor,event) values(firm,auth.uid(),'approve_test:'||inv);
 return choice;
end $$;
create function private.issue_test(firm uuid, docs jsonb) returns uuid language plpgsql security definer set search_path='' as $$
declare bid uuid; item jsonb;begin
 perform private.lock_review(firm);
 if coalesce(jsonb_array_length(docs),0) not between 1 and 500 then raise exception 'selection';end if;
 insert into public.import_batches(company_id,status,manifest) values(firm,'test_created',docs) returning id into bid;
 for item in select value from jsonb_array_elements(docs) loop
 update public.invoices set batch_id=bid where company_id=firm and id=(item->>'id')::uuid and batch_id is null
 and revision=(item->>'revision')::int and revision=(approval->>'revision')::int;
 if not found then raise exception 'stale';end if;
 end loop;
 insert into public.audit_log(company_id,actor,event) values(firm,auth.uid(),'test_batch:'||bid);
 return bid;end $$;
create function public.approve_test(firm uuid, inv uuid, expected int, choice jsonb) returns jsonb language sql security invoker set search_path='' as $$select private.approve_test(firm,inv,expected,choice)$$;
revoke all on function private.approve_test(firm uuid, inv uuid, expected int, choice jsonb),public.approve_test(firm uuid, inv uuid, expected int, choice jsonb) from public,anon;
grant execute on function private.approve_test(firm uuid, inv uuid, expected int, choice jsonb),public.approve_test(firm uuid, inv uuid, expected int, choice jsonb) to authenticated;
create function public.issue_test(firm uuid, docs jsonb) returns uuid language sql security invoker set search_path='' as $$select private.issue_test(firm,docs)$$;
revoke all on function private.issue_test(firm uuid, docs jsonb),public.issue_test(firm uuid, docs jsonb) from public,anon;
grant execute on function private.issue_test(firm uuid, docs jsonb),public.issue_test(firm uuid, docs jsonb) to authenticated;
create function private.invalidate_review() returns trigger language plpgsql security definer set search_path='' as $$
begin
 new.approval:=null;
 delete from public.postings where company_id=old.company_id and invoice_id=old.id;
 return new;
end $$;
revoke all on function private.invalidate_review() from public,anon,authenticated;
create trigger changed_review before update of fields on public.invoices for each row execute function private.invalidate_review();
