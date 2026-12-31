create or replace function private.approve_test(firm uuid, inv uuid, expected int, choice jsonb)
returns jsonb language plpgsql security definer set search_path='' as $$
declare
 v public.invoices; p public.contractors; party uuid; n bigint; existing bigint;
 card jsonb:=choice->'card'; tax text; own text; yr int; item jsonb; line_idx int:=0;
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
 line_idx:=line_idx+1; code:=item->>'account'; val:=(item->>'amount')::numeric;
 if code ~ '^20[12]-3-1-([0-9]+|K)$' then code:=split_part(code,'-',1)||'-3-1';end if;
 if val<>round(val,2) then raise exception 'amount';end if;
 if item->>'side'='WN' then debit:=debit+val;else credit:=credit+val;end if;
 insert into public.postings values(firm,inv,line_idx,yr,code,initcap(lower(item->>'side')),val);
 end loop;
 if line_idx<2 or debit<>credit or debit is distinct from (f->>'gross')::numeric then raise exception 'balance';end if;
 choice:=choice||jsonb_build_object('party',party,'txtId',n::text,'revision',expected+1);
 update public.invoices set contractor_id=party,approval=choice,revision=revision+1,changed_at=now(),changed_by=auth.uid()
 where company_id=firm and id=inv;
 insert into public.audit_log(company_id,actor,event) values(firm,auth.uid(),'approve_test:'||inv);
 return choice;
end $$;
