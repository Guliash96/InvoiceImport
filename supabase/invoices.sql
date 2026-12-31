alter table public.invoices alter column contractor_id drop not null;
alter table public.invoices add column revision integer not null default 1,
 add column changed_by uuid, add column changed_at timestamptz not null default now();
create function private.save_invoice(firm uuid, fingerprint text, expected integer, data jsonb)
returns jsonb language plpgsql security definer set search_path='' as $$
declare own text; yr int; inv uuid; rev int; party uuid; tax text; matches int;
f jsonb:=data->'fields'; seller text:=f->>'seller'; buyer text:=f->>'buyer';
begin
 if not exists(select from public.staff_roles s where s.user_id=auth.uid() and
 (s.role in ('admin','manager') or (s.role='accountant' and exists(select from public.company_users m where m.user_id=s.user_id and m.company_id=firm))))
 then raise exception 'role_required' using errcode='42501';end if;
 select nip,year into strict own,yr from public.companies where id=firm;
 if fingerprint is null or fingerprint !~ '^[0-9a-f]{64}$' or expected is null or expected<0
 or coalesce(trim(f->>'number'),'')='' or coalesce(seller,'') !~ '^[0-9]{10}$'
 or (coalesce(seller=own,false)=coalesce(buyer=own,false))
 or extract(year from (f->>'issue')::date) is distinct from yr
 or jsonb_typeof(coalesce(f->'items','[]'))<>'array' or jsonb_typeof(data->'checked') is distinct from 'boolean'
 then raise exception 'invalid_document';end if;
 tax:=case when seller=own then buyer else seller end;
 if tax ~ '^[0-9]{10}$' then
 select count(*),(array_agg(id))[1] into matches,party from public.contractors
 where company_id=firm and active and regexp_replace(nip,'[ -]','','g')=tax and not (address ? 'needsReview');
 if matches<>1 then party:=null;end if;
 end if;
 if expected=0 then
 insert into public.invoices(company_id,digest,seller_nip,number,issued,contractor_id,fields,changed_by)
 values(firm,fingerprint,seller,f->>'number',(f->>'issue')::date,party,data,auth.uid())
 returning id,revision into inv,rev;
 else
 update public.invoices set seller_nip=seller,number=f->>'number',issued=(f->>'issue')::date,
 contractor_id=party,fields=data,changed_by=auth.uid(),changed_at=now(),revision=revision+1
 where company_id=firm and digest=fingerprint and revision=expected and batch_id is null
 returning id,revision into inv,rev;
 if not found then raise exception 'stale' using errcode='23505';end if;
 delete from public.invoice_items where company_id=firm and invoice_id=inv;
 end if;
 insert into public.invoice_items select firm,inv,ord,item from jsonb_array_elements(f->'items') with ordinality as x(item,ord);
 insert into public.audit_log(company_id,actor,event) values(firm,auth.uid(),'invoice:'||inv::text||':'||rev);
 return jsonb_build_object('revision',rev,'matched',party is not null);
end $$;
create function public.save_invoice(firm uuid,fingerprint text,expected integer,data jsonb)
returns jsonb language sql security invoker set search_path='' as $$select private.save_invoice(firm,fingerprint,expected,data)$$;
revoke all on function private.save_invoice(uuid,text,integer,jsonb), public.save_invoice(uuid,text,integer,jsonb) from public,anon;
grant execute on function private.save_invoice(uuid,text,integer,jsonb), public.save_invoice(uuid,text,integer,jsonb) to authenticated;