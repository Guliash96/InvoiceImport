-- Existing approvals and test identifiers are never promoted to working ones.
do $$begin
 if exists(select from public.invoices where approval is not null or batch_id is not null)
 then raise exception 'review existing approvals before activation'; end if;
end$$;
revoke execute on function public.approve_test(uuid,uuid,int,jsonb),private.approve_test(uuid,uuid,int,jsonb),
 public.issue_test(uuid,jsonb),private.issue_test(uuid,jsonb),public.reserve_id(uuid,uuid),private.reserve_id(uuid,uuid)
 from public,anon,authenticated;

create table private.reserved_numbers(company_id uuid references public.companies, txt_id bigint,
 primary key(company_id,txt_id));
alter table private.reserved_numbers enable row level security;
revoke all on private.reserved_numbers from public,anon,authenticated;

alter table public.invoices add column outcome text check(outcome in ('accepted','rejected'));
alter table public.import_batches add column results jsonb not null default '{}';
create unique index invoice_ksef on public.invoices(company_id,upper(trim(fields->'fields'->>'ksef')))
 where nullif(trim(fields->'fields'->>'ksef'),'') is not null;
alter table public.audit_log add column changes jsonb;
create function private.record_revision() returns trigger language plpgsql security definer set search_path='' as $$
begin
 if new.fields->'fields'->>'kind'='proforma' then raise exception 'local_only'; end if;
 if nullif(trim(new.fields->'fields'->>'ksef'),'') is not null and upper(trim(new.fields->'fields'->>'ksef')) !~ '^[A-Z0-9]{10}-[0-9]{8}-[A-Z0-9]{12}-[A-Z0-9]{2}$' then raise exception 'ksef';end if;
 if tg_op='UPDATE' and old.outcome='rejected' then new.outcome:=null; end if;
 insert into public.audit_log(company_id,actor,event,changes) values(new.company_id,auth.uid(),'revision:'||new.id||':'||new.revision,
 jsonb_build_object('before',old.fields,'after',new.fields,'priorApproval',old.approval,'approval',new.approval));
 return new;
end $$;
revoke execute on function private.record_revision() from public,anon,authenticated;
create trigger revision_audit before insert or update of fields,approval on public.invoices
 for each row execute function private.record_revision();

create or replace function private.approve_invoice(firm uuid, inv uuid, expected int, choice jsonb)
returns jsonb language plpgsql security definer set search_path='' as $$
declare
 v public.invoices; p public.contractors; party uuid; n bigint; existing bigint;
 card jsonb:=choice->'card'; tax text; own text; yr int; item jsonb; line_idx int:=0;
 debit numeric:=0; credit numeric:=0; code text; val numeric; f jsonb;
begin
 perform private.lock_review(firm);
 select nip,year,next_id into own,yr,n from public.companies where id=firm;
 select * into strict v from public.invoices where company_id=firm and id=inv and revision=expected and batch_id is null for update;
 if not (select ids_ready from public.companies where id=firm) then raise exception 'id_history_required';end if;
 if choice->>'confirmed' is distinct from 'true' or choice->>'payment' is distinct from 'transfer' then raise exception 'review';end if;
 f:=v.fields->'fields';
 if (v.fields->>'checked')::boolean is not true or coalesce(v.fields->>'decision','')<>'' or f->>'currency' is distinct from 'PLN'
 or coalesce(f->>'kind','') not in ('invoice','advance') or coalesce(card->>'name','')='' then raise exception 'review';end if;
 tax:=nullif(case when v.seller_nip=own then f->>'buyer' else v.seller_nip end,'');
 if tax is distinct from nullif(card->>'nip','') or (tax is null and v.seller_nip<>own) then raise exception 'party';end if;
 party:=(choice->>'party')::uuid;
 if party is not null then
 select * into strict p from public.contractors where company_id=firm and id=party and active and not test_only and not(address ? 'needsReview');
 if p.name<>card->>'name' or nullif(regexp_replace(upper(p.nip),'^PL|[ -]','','g'),'') is distinct from tax then raise exception 'conflict';end if;
 else
 if exists(select from public.contractors where company_id=firm and
 ((tax is not null and regexp_replace(upper(nip),'^PL|[ -]','','g')=tax)
 or lower(regexp_replace(name,'[^[:alnum:]]','','g'))=lower(regexp_replace(card->>'name','[^[:alnum:]]','','g'))))
 then raise exception 'conflict';end if;
 insert into public.contractors(company_id,name,nip,active,address,test_only)
 values(firm,card->>'name',tax,true,jsonb_build_object('ulica',card->>'street','dom',card->>'house','lokal',card->>'unit',
 'kodpocz',card->>'postalCode','miejscowosc',card->>'city'),false) returning id into party;
 end if;
 select txt_id into existing from public.contractor_ids where company_id=firm and contractor_id=party;
 if found then n:=existing;
 else
 if p.fk_position is not null then raise exception 'ambiguous_id';end if;
 while n<=799999999 loop
 exit when not exists(select from private.reserved_numbers where company_id=firm and txt_id=n)
 and not exists(select from public.contractor_ids where company_id=firm and txt_id=n)
 and (select sum(substr(lpad(n::text,10,'0'),i,1)::int*(array[6,5,7,2,3,4,5,6,7])[i])%11 from generate_series(1,9)i)<>n%10
 and (select sum(substr(lpad(n::text,11,'0'),i,1)::int*(array[1,3,7,9,1,3,7,9,1,3,1])[i])%10 from generate_series(1,11)i)<>0;
 n:=n+1; end loop;
 if n>799999999 then raise exception 'no_ids'; end if;

 insert into public.contractor_ids values(firm,party,n);
 update public.companies set next_id=n+1 where id=firm;
 end if;
 delete from public.postings where company_id=firm and invoice_id=inv;
 for item in select value from jsonb_array_elements(choice->'postings') loop
 line_idx:=line_idx+1; code:=item->>'account'; val:=(item->>'amount')::numeric;
 if code ~ '^20[12]-3-1-([0-9]+|K)$' then code:=split_part(code,'-',1)||'-3-1';end if;
 if coalesce(item->>'side','') not in ('WN','MA') or val<>round(val,2) then raise exception 'amount';end if;
 if item->>'side'='WN' then debit:=debit+val;else credit:=credit+val;end if;
 insert into public.postings values(firm,inv,line_idx,yr,code,initcap(lower(item->>'side')),val);
 end loop;
 if line_idx<2 or debit<>credit or debit is distinct from (f->>'gross')::numeric then raise exception 'balance';end if;
 choice:=choice||jsonb_build_object('party',party,'txtId',n::text,'revision',expected+1);
 update public.invoices set contractor_id=party,approval=choice,revision=revision+1,changed_at=now(),changed_by=auth.uid()
 where company_id=firm and id=inv;
 insert into public.audit_log(company_id,actor,event) values(firm,auth.uid(),'approve_invoice:'||inv);
 return choice;
end $$;
create function private.issue_batch(firm uuid, docs jsonb) returns uuid language plpgsql security definer set search_path='' as $$
declare bid uuid; item jsonb;begin
 perform private.lock_review(firm);
 if coalesce(jsonb_array_length(docs),0) not between 1 and 500 then raise exception 'selection';end if;
 insert into public.import_batches(company_id,status,manifest) values(firm,'issued',docs) returning id into bid;
 for item in select value from jsonb_array_elements(docs) loop
 update public.invoices set batch_id=bid where company_id=firm and id=(item->>'id')::uuid and batch_id is null
 and revision=(item->>'revision')::int and revision=(approval->>'revision')::int;
 if not found then raise exception 'stale';end if;
 end loop;
 insert into public.audit_log(company_id,actor,event) values(firm,auth.uid(),'issue_batch:'||bid);
 return bid;end $$;
create function public.approve_invoice(firm uuid, inv uuid, expected int, choice jsonb) returns jsonb language sql security invoker set search_path='' as $$select private.approve_invoice(firm,inv,expected,choice)$$;
revoke all on function private.approve_invoice(firm uuid, inv uuid, expected int, choice jsonb),public.approve_invoice(firm uuid, inv uuid, expected int, choice jsonb) from public,anon;
grant execute on function private.approve_invoice(firm uuid, inv uuid, expected int, choice jsonb),public.approve_invoice(firm uuid, inv uuid, expected int, choice jsonb) to authenticated;
create function public.issue_batch(firm uuid, docs jsonb) returns uuid language sql security invoker set search_path='' as $$select private.issue_batch(firm,docs)$$;
revoke all on function private.issue_batch(firm uuid, docs jsonb),public.issue_batch(firm uuid, docs jsonb) from public,anon;
grant execute on function private.issue_batch(firm uuid, docs jsonb),public.issue_batch(firm uuid, docs jsonb) to authenticated;

create function private.import_result(firm uuid, bid uuid, inv uuid, decision text, reason text)
returns boolean language plpgsql security definer set search_path='' as $$
declare b public.import_batches;
begin
 perform private.lock_review(firm);
 select * into strict b from public.import_batches where company_id=firm and id=bid and status='issued' for update;
 if decision is null or decision not in ('accepted','rejected') or
 (decision='rejected' and coalesce(trim(reason),'')='') or b.results ? inv::text then raise exception 'stale';end if;
 update public.invoices set outcome=decision,revision=revision+1,changed_at=now(),changed_by=auth.uid(),
 batch_id=case when decision='accepted' then bid end,
 approval=case when decision='accepted' then approval end
 where company_id=firm and id=inv and batch_id=bid and outcome is null;
 if not found then raise exception 'stale';end if;
 if decision='rejected' then delete from public.postings where company_id=firm and invoice_id=inv;end if;
 update public.import_batches set results=results||jsonb_build_object(inv::text,jsonb_build_object('decision',decision,'reason',reason,'actor',auth.uid(),'at',now()))
 where company_id=firm and id=bid;
 insert into public.audit_log(company_id,actor,event) values(firm,auth.uid(),decision||':'||inv);
 return true;
end $$;
create function public.import_result(firm uuid, bid uuid, inv uuid, decision text, reason text)
returns boolean language sql security invoker set search_path='' as $$select private.import_result(firm,bid,inv,decision,reason)$$;
revoke all on function private.import_result(uuid,uuid,uuid,text,text),public.import_result(uuid,uuid,uuid,text,text) from public,anon;
grant execute on function private.import_result(uuid,uuid,uuid,text,text),public.import_result(uuid,uuid,uuid,text,text) to authenticated;

create function private.edit_address(firm uuid,party uuid,previous jsonb,details jsonb)
returns boolean language plpgsql security definer set search_path='' as $$
begin
 perform private.lock_review(firm);
 if exists(select from public.invoices where company_id=firm and contractor_id=party and approval is not null and outcome is null)
 or nullif(trim(details->>'miejscowosc'),'') is null or coalesce(details->>'kodpocz','') !~ '^[0-9]{2}-[0-9]{3}$'
 or (details - array['ulica','lokal','dom','kodpocz','miejscowosc']) <> '{}'::jsonb then raise exception 'conflict';end if;
 update public.contractors set address=(address-'needsReview')||details where company_id=firm and id=party and active and not test_only and address=previous;
 if not found then raise exception 'stale';end if;
 insert into public.audit_log(company_id,actor,event,changes) values(firm,auth.uid(),'address:'||party,jsonb_build_object('before',previous,'after',details));
 return true;
end $$;
create function public.edit_address(firm uuid,party uuid,previous jsonb,details jsonb)
returns boolean language sql security invoker set search_path='' as $$select private.edit_address(firm,party,previous,details)$$;
revoke all on function private.edit_address(uuid,uuid,jsonb,jsonb),public.edit_address(uuid,uuid,jsonb,jsonb) from public,anon;
grant execute on function private.edit_address(uuid,uuid,jsonb,jsonb),public.edit_address(uuid,uuid,jsonb,jsonb) to authenticated;
