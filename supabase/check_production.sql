begin;
insert into auth.users(id,email,email_confirmed_at) values
 ('11111111-1111-4111-8111-111111111111','manager-p86@example.invalid',now()),
 ('22222222-2222-4222-8222-222222222222','book-p86@example.invalid',now());
insert into public.staff_roles values
 ('11111111-1111-4111-8111-111111111111','manager'),
 ('22222222-2222-4222-8222-222222222222','accountant');
set local role authenticated;
set local request.jwt.claim.sub='11111111-1111-4111-8111-111111111111';
select public.add_company('{"name":"Test","nip":"0000000017","planNip":"0000000017","directoryNip":"0000000017","year":2026,"planYear":2026,"accounts":[{"code":"201-3-1","name":"Test"},{"code":"702-2","name":"Test"},{"code":"221-1","name":"Test"}],"contractors":[{"name":"Test","nip":"0000000023","position":42,"active":true,"address":{}}]}');
reset role;
update public.companies set ids_ready=true where nip='0000000017';
set local role authenticated;
do $$
declare
 c uuid; v uuid; first_choice jsonb; out_id uuid; docs jsonb;
 d jsonb:='{"checked":true,"decision":"","reason":"","fields":{"kind":"invoice","currency":"PLN","seller":"0000000017","buyer":"","number":"TEST/86","issue":"2026-03-01","gross":"123.00","items":[{"description":"test"}]}}';
 choice jsonb:='{"payment":"transfer","confirmed":true,"card":{"name":"Test Osoba","street":"Test","city":"Test","house":"2","postalCode":"00-001"},"postings":[{"side":"WN","account":"201-3-1-K","amount":"123.00"},{"side":"MA","account":"702-2","amount":"100.00"},{"side":"MA","account":"221-1","amount":"23.00"}]}';
begin
 select id into strict c from public.companies where nip='0000000017';
 perform public.save_invoice(c,repeat('a',64),0,d);
 select id into strict v from public.invoices where company_id=c;
 perform set_config('request.jwt.claim.sub','22222222-2222-4222-8222-222222222222',true);
 if exists(select from public.invoices where company_id=c) then raise exception 'visibility';end if;
 begin perform public.approve_invoice(c,v,1,choice);raise exception 'access';exception when insufficient_privilege then null;end;
 perform set_config('request.jwt.claim.sub','11111111-1111-4111-8111-111111111111',true);
 perform public.assign_company(c,'book-p86@example.invalid');
 perform set_config('request.jwt.claim.sub','22222222-2222-4222-8222-222222222222',true);
 if (select count(*) from public.invoices where company_id=c)<>1 then raise exception 'assignment';end if;
 first_choice:=public.approve_invoice(c,v,1,choice);
 if (select count(*) from public.postings where company_id=c)<>3 then raise exception 'postings';end if;
 perform set_config('request.jwt.claim.sub','11111111-1111-4111-8111-111111111111',true);
 begin perform public.save_invoice(c,repeat('a',64),1,d);raise exception 'lost update';exception when unique_violation then null;end;
 perform public.save_invoice(c,repeat('a',64),2,d);
 if exists(select from public.invoices where company_id=c and approval is not null) or exists(select from public.postings where company_id=c) then raise exception 'invalidate';end if;
 if public.approve_invoice(c,v,3,first_choice)->>'txtId' is distinct from first_choice->>'txtId'
 or (select count(*) from public.contractor_ids where company_id=c)<>1 then raise exception 'reuse';end if;
 docs:=jsonb_build_array(jsonb_build_object('id',v,'revision',4));
 begin perform public.issue_batch(c,docs||docs);raise exception 'double';exception when raise_exception then if sqlerrm<>'stale' then raise;end if;end;
 out_id:=public.issue_batch(c,docs);
 if not exists(select from public.import_batches where company_id=c and id=out_id and manifest=docs) then raise exception 'manifest';end if;
 begin perform public.issue_batch(c,docs);raise exception 'double';exception when raise_exception then if sqlerrm<>'stale' then raise;end if;end;
 perform public.import_result(c,out_id,v,'rejected','synthetic');
 if not exists(select from public.invoices where id=v and company_id=c and batch_id is null and approval is null) then raise exception 'retry';end if;
 perform public.approve_invoice(c,v,5,first_choice);
 out_id:=public.issue_batch(c,jsonb_build_array(jsonb_build_object('id',v,'revision',6)));
 perform public.import_result(c,out_id,v,'accepted','');
 if not exists(select from public.invoices where id=v and company_id=c and outcome='accepted') then raise exception 'accepted';end if;
end $$;
select 'ok' as shared_checks;
rollback;
