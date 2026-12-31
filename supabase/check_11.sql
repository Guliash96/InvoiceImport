-- Synthetic employees, transient limits, no external calls or changes after rollback.
begin;
do $$
declare a uuid:=gen_random_uuid(); b uuid:=gen_random_uuid(); f uuid; r jsonb; x jsonb; id uuid:=gen_random_uuid();
begin
 select c.id into strict f from public.companies c limit 1;
 insert into auth.users(id,email,email_confirmed_at) values(a,a||'@example.invalid',now()),(b,b||'@example.invalid',now());
 insert into public.staff_roles(user_id,role) values(a,'admin');
 perform set_config('request.jwt.claim.sub',a::text,true);
 x:=jsonb_build_object('uid',b,'role','accountant','active',true,'ai',true,'approve',false,'export',false,
 'monthly',40000,'daily',40000,'documents',1,'pages',2,'firms',jsonb_build_array(f));
 perform public.workspace('member',x);
 if has_function_privilege('authenticated','public.ai_service(text,uuid,jsonb)','execute') or
 has_function_privilege('anon','public.workspace(text,jsonb)','execute') then raise exception 'grant';end if;
 perform set_config('request.jwt.claim.sub',b::text,true);
 set local role authenticated;
 if (select count(*) from public.companies)<>1 or (public.workspace('profile')->>'ai')::boolean is not true then raise exception 'active access';end if;
 reset role;
 if not private.allowed(b,f,'ai') or private.allowed(b,f,'approve') or private.allowed(b,f,'export') then raise exception 'permission';end if;
 begin perform public.workspace('member',x);raise exception 'member';exception when insufficient_privilege then null;end;
 begin perform public.approve_invoice(f,gen_random_uuid(),1,'{}');raise exception 'approve';exception when insufficient_privilege then null;end;
 begin perform public.issue_batch(f,'[]');raise exception 'issue';exception when insufficient_privilege then null;end;
 begin perform public.ai_service('key',b,'{}');raise exception 'key';exception when insufficient_privilege then null;end;
 if public.workspace('profile')->>'users' is not null then raise exception 'privacy';end if;
 update private.ai_config set secret_id=null where singleton;
 if not exists(select from vault.secrets where name='invoice_gemini') then
 perform public.ai_service('key',a,jsonb_build_object('secret',gen_random_uuid()::text));
 perform public.ai_service('key',a,jsonb_build_object('secret',gen_random_uuid()::text));
 if not (public.ai_service('check',a,'{}') ? 'key') or public.workspace('profile') ? 'key' then raise exception 'key isolation';end if;
 end if;
 update private.ai_config set secret_id=gen_random_uuid(),model='gemini-3.5-flash-lite',monthly=100000000000;
 r:=jsonb_build_object('firm',f,'model','gemini-3.5-flash-lite','digest',repeat('a',64),'input',100,'id',id,'pages',2);
 if public.ai_service('reserve',b,r)<>'{}' then raise exception 'reserve'; end if;
 if public.ai_service('reserve',b,r||jsonb_build_object('id',gen_random_uuid()))->>'error' is distinct from 'limit' then raise exception 'double';end if;
 perform public.ai_service('settle',b,jsonb_build_object('id',id,'state','ok','input',100,'output',20,'elapsed',300));
 if public.ai_service('reserve',b,r||jsonb_build_object('id',gen_random_uuid(),'digest',repeat('b',64)))->>'error' is distinct from 'limit' then raise exception 'docs';end if;
 id:=gen_random_uuid();
 perform public.ai_service('reserve',b,r||jsonb_build_object('id',id));
 perform public.ai_service('settle',b,jsonb_build_object('id',id,'state','unknown','elapsed',500));
 perform public.workspace('events',jsonb_build_object('firm',f,'rows',jsonb_build_array(jsonb_build_object('action','intake','digest',repeat('a',64),'pages',2,'kind','advance','source',repeat('c',64),'direction','purchase'))));
 perform public.workspace('events',jsonb_build_object('firm',f,'rows',jsonb_build_array(jsonb_build_object('action','edit','digest',repeat('a',64),'kind','advance','direction','purchase'))));
 r:=public.workspace('analytics',jsonb_build_object('uid',a,'start',current_date-1,'end',current_date+1))->'rows'->0;
 if not r @> '{"edits":1,"calls":2,"spent":80,"reserved":30311,"invoices":1,"pages":2,"retries":1,"errors":1,"advances":1,"pdfs":1}' then raise exception 'analytics %',r;end if;
 perform set_config('request.jwt.claim.sub',a::text,true);
 perform public.workspace('member',x||'{"firms":[]}');
 if private.allowed(b,f) then raise exception 'revoke';end if;
 perform public.workspace('member',x||'{"active":false}');
 perform set_config('request.jwt.claim.sub',b::text,true);
 set local role authenticated;
 if exists(select from public.companies) then raise exception 'rls';end if;
 begin perform public.workspace('profile');raise exception 'inactive';exception when insufficient_privilege then null;end;
 reset role;
end$$;
select 'pass' as rights_limits_usage;
rollback;
