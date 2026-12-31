begin;
insert into auth.users(id,email) values ('11111111-1111-4111-8111-111111111111','test@example.invalid'),('22222222-2222-4222-8222-222222222222','other@example.invalid');
insert into public.staff_roles values ('11111111-1111-4111-8111-111111111111','manager'),('22222222-2222-4222-8222-222222222222','accountant');
set local role authenticated;
set local request.jwt.claim.sub='11111111-1111-4111-8111-111111111111';
do $$declare c uuid; d jsonb:='{"checked":true,"fields":{"seller":"0000000017","buyer":"0000000023","number":"test","issue":"2026-03-01","items":[{"description":"test"}]}}'; res jsonb;
begin
 c:=public.add_company('{"name":"Test","nip":"0000000017","planNip":"0000000017","directoryNip":"0000000017","year":2026,"planYear":2026,"accounts":[{"code":"401","name":"Test"}],"contractors":[{"name":"Test","nip":"0000000023","position":42,"active":true,"address":{}}]}');
 res:=public.save_invoice(c,repeat('a',64),0,d);
 if res->>'matched'<>'true' then raise exception 'no match';end if;
 res:=public.save_invoice(c,repeat('a',64),1,d);
 if res->>'revision'<>'2' or (select count(*) from public.invoice_items where company_id=c)<>1 then raise exception 'revision';end if;
 begin perform public.save_invoice(c,repeat('a',64),1,d);raise exception 'stale allowed';exception when unique_violation then null;end;
 begin perform public.save_invoice(c,repeat('b',64),0,d);raise exception 'duplicate allowed';exception when unique_violation then null;end;
 perform set_config('request.jwt.claim.sub','22222222-2222-4222-8222-222222222222',true);
 if exists(select from public.invoices where company_id=c) then raise exception 'leak';end if;
 begin perform public.save_invoice(c,repeat('a',64),2,d);raise exception 'access';exception when insufficient_privilege then null;end;
end $$;select 'ok' as invoice_checks;rollback;