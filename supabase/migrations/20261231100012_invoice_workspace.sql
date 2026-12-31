-- Owner explicitly approved changes to Supabase schema, RLS, RPC permissions, roles,
-- companies, budget, analytics, Vault, Edge deployment and synthetic user tests.
-- InvoiceImport 1.1. Financial amounts are integer micro-USD. Warsaw calendar.
create table private.ai_config(
 singleton boolean primary key default true check(singleton),
 model text not null default 'gemini-3.5-flash-lite' check(model in ('gemini-3.5-flash-lite','gemini-3.1-flash-lite')),
 retries int not null default 2 check(retries between 0 and 2),
 automatic boolean not null default false,
 monthly bigint not null default 25000000 check(monthly between 0 and 100000000000),
 secret_id uuid
);
insert into private.ai_config default values;
create table private.permissions(
 uid uuid primary key references auth.users on delete cascade,
 active boolean not null default true, ai boolean not null default false,
 approve boolean not null default true, export boolean not null default true,
 monthly bigint not null default 25000000 check(monthly between 0 and 100000000000),
 daily bigint not null default 5000000 check(daily between 0 and 100000000000),
 documents int not null default 1000 check(documents>=0),
 pages int not null default 3000 check(pages>=0)
);
insert into private.permissions(uid,ai) select user_id,role='admin' from public.staff_roles;
insert into public.company_users(company_id,user_id) select c.id,s.user_id from public.companies c cross join public.staff_roles s where s.role='manager' on conflict do nothing;
create table private.calls(
 id uuid primary key, uid uuid not null, firm uuid not null, digest text not null, document text not null,
 started timestamptz not null default clock_timestamp(), model text not null,
 pages int not null check(pages between 1 and 30), retry boolean not null,
 hold bigint not null check(hold>=0), cost bigint check(cost>=0), input int, output int, elapsed int,
 state text not null default 'pending'
);
create index calls_month on private.calls(started,uid);
create index calls_doc on private.calls(uid,firm,digest,started);
create table private.activity(
 uid uuid not null, firm uuid not null, digest text not null,
 at_time timestamptz not null default clock_timestamp(), action text not null,
 kind text, direction text, pages int, source text
);
create index activity_summary on private.activity(at_time,uid,firm);
create unique index activity_once on private.activity(uid,firm,digest,action) where action in ('intake','duplicate');
alter table private.activity enable row level security;
alter table private.calls enable row level security;
alter table private.permissions enable row level security;
alter table private.ai_config enable row level security;
revoke all on private.activity,private.calls,private.permissions,private.ai_config from public,anon,authenticated;

create function private.allowed(u uuid, f uuid default null, op text default 'read')
returns boolean language sql stable security definer set search_path='' as $$
 select exists(select from public.staff_roles s left join private.permissions p on p.uid=s.user_id
 where s.user_id=u and coalesce(p.active,true)
 and (f is null or s.role='admin' or exists(select from public.company_users m where m.user_id=u and m.company_id=f))
 and case op when 'admin' then s.role='admin' when 'ai' then p.ai
 when 'approve' then p.approve and s.role<>'assistant'
 when 'export' then p.export and s.role<>'assistant'
 when 'write' then s.role<>'assistant' when 'read' then true else false end)
$$;
revoke all on function private.allowed from public,anon,authenticated;
create function private.can_access(f uuid) returns boolean language sql stable security definer set search_path='' as $$
 select private.allowed(auth.uid(),f) $$;
revoke all on function private.can_access from public,anon;
grant execute on function private.can_access to authenticated;
do $$declare t text; d text; name text; guard text;
begin
 foreach t in array array['companies','accounts','contractors','contractor_ids','import_batches','invoices','invoice_items','postings','audit_log','test_ids','company_users','staff_roles','hidden_companies'] loop
 execute format('create policy workspace_access on public.%I as restrictive for select to authenticated using (private.can_access(%s))',t,
 case when t='companies' then 'id' when t='staff_roles' then 'null' else 'company_id' end);
 end loop;
 -- Retain the existing business validation inside each SECURITY DEFINER function.
 foreach name in array array['approve_invoice','issue_batch','import_result','lock_review','save_invoice','save_visibility','add_company'] loop
 select pg_get_functiondef(p.oid) into strict d from pg_proc p where p.pronamespace='private'::regnamespace and proname=name;
 guard:=format('if not private.allowed(auth.uid(),%s,%L) then raise exception ''denied'' using errcode=''42501''; end if;',
 case when name in ('save_visibility','add_company') then 'null' else 'firm' end,
 case when name='approve_invoice' then 'approve' when name in ('issue_batch','import_result') then 'export' else 'write' end);
 if d !~* '\mbegin\M' then raise exception 'guard';end if;
 execute regexp_replace(d,'\mbegin\M','begin '||guard,'i');
 end loop;
end$$;
revoke execute on function public.grant_manager,private.grant_manager,public.assign_company,private.assign_company from public,anon,authenticated;

create function private.track_invoice() returns trigger language plpgsql security definer set search_path='' as $$
declare a text;
begin
 a:=case when tg_op='INSERT' then 'saved'
 when new.outcome='accepted' and old.outcome is distinct from new.outcome then 'accepted'
 when new.batch_id is not null and old.batch_id is distinct from new.batch_id then 'exported'
 when new.approval is not null and old.approval is distinct from new.approval then 'approved'
 when new.fields is distinct from old.fields then 'saved' end;
 if a is not null and auth.uid() is not null then
 insert into private.activity(uid,firm,digest,action,kind,direction) values(auth.uid(),new.company_id,new.digest,a,new.fields->'fields'->>'kind',
 case when new.seller_nip=(select nip from public.companies where id=new.company_id) then 'sale' else 'purchase' end);
 end if;
 return new;
end$$;
revoke all on function private.track_invoice from public,anon,authenticated;
create trigger usage_events after insert or update on public.invoices for each row execute function private.track_invoice();

create function private.balance(u uuid) returns jsonb language sql stable security definer set search_path='' set timezone='Europe/Warsaw' as $$
 with usage as (select coalesce(sum(coalesce(cost,hold)),0) org,
 coalesce(sum(coalesce(cost,hold)) filter(where uid=u),0) person,
 coalesce(sum(coalesce(cost,hold)) filter(where uid=u and started>=current_date),0) today
 from private.calls where started>=date_trunc('month',current_timestamp))
 select jsonb_build_object('remaining',greatest(0,least(c.monthly-org,p.monthly-person,p.daily-today)),
 'percent',least(100,ceil(100*greatest(coalesce(org/nullif(c.monthly,0),1),coalesce(person/nullif(p.monthly,0),1),coalesce(today/nullif(p.daily,0),1)))),
 'orgLeft',greatest(0,c.monthly-org),'orgLimit',c.monthly,'personalLeft',greatest(0,p.monthly-person),'dayLeft',greatest(0,p.daily-today),
 'forecast',round((case when private.allowed(u,null,'admin') then org else person end)*extract(day from date_trunc('month',current_date)+interval '1 month - 1 day')/extract(day from current_date)))
 from usage cross join private.ai_config c left join private.permissions p on p.uid=u
$$;
revoke all on function private.balance from public,anon,authenticated;

create function private.workspace(op text, args jsonb) returns jsonb language plpgsql security definer
 set search_path='' set timezone='Europe/Warsaw' as $$
declare u uuid:=auth.uid(); f uuid:=(args->>'firm')::uuid; target uuid:=(args->>'uid')::uuid;
 admin boolean:=private.allowed(u,null,'admin'); a date; b date; res jsonb;
begin
 if not private.allowed(u,f) then raise exception 'denied' using errcode='42501';end if;
 if op='events' then
 if f is null or jsonb_array_length(args->'rows')>500 then raise exception 'invalid';end if;
 insert into private.activity(uid,firm,digest,action,kind,direction,pages,source)
 select u,f,digest,action,kind,direction,pages,source from jsonb_to_recordset(args->'rows') r(digest text,action text,kind text,direction text,pages int,source text)
 where digest ~ '^[0-9a-f]{64}$' and source ~ '^[0-9a-f]{64}$' and action in ('intake','duplicate','edit','recognized')
 and pages between 1 and 10000 and length(kind)<=20 and length(direction)<=20
 on conflict do nothing;
 return '{}'::jsonb;
 elsif op='analytics' then
 if not admin then target:=u; end if;
 a:=(args->>'start')::date;b:=(args->>'end')::date;
 if a is null or b is null or b<a or b-a>3660 then raise exception 'range';end if;
 with logs as (
 select (started::date) as day,firm,document as digest, 'call' as action,pages,input,output,cost,hold,state,elapsed,retry,null::text as kind,null::text as direction,null::text as source,started ts
 from private.calls where started>=a and started<b+1 and (target is null or uid=target) and (f is null or firm=f)
 union all select at_time::date,firm,digest,action,pages,null,null,null,null,null,null,null,kind,direction,source,at_time
 from private.activity where at_time>=a and at_time<b+1 and (target is null or uid=target) and (f is null or firm=f)
 ), docs as (select day,firm,digest,max(pages) pages,max(source) source,
 (array_agg(kind order by ts desc) filter(where kind is not null))[1] kind,
 (array_agg(direction order by ts desc) filter(where direction is not null))[1] direction,
 bool_or(action='duplicate') dup, bool_or(action='approved') approved,bool_or(action='exported') exported,bool_or(action='accepted') imported,
 count(*) filter(where action='edit') edits,count(*) filter(where action='call') calls,sum(input) inp,sum(output) outp,sum(cost) usd,
 sum(hold) filter(where cost is null) reserved,count(*) filter(where retry) retries,count(*) filter(where state in ('error','unknown') or (state='pending' and ts<now()-interval '3 minutes')) errors,
 sum(elapsed) ms,count(elapsed) timed
 from logs group by day,firm,digest), totals as (
 select day,count(distinct(firm,digest)) invoices,count(distinct(firm,source)) filter(where source is not null) pdfs,
 sum(calls) calls,sum(inp) inputs,sum(outp) outputs,sum(usd) spent,sum(reserved) reserved,sum(retries) retries,sum(errors) errors,
 round(sum(ms)/nullif(sum(timed),0)) duration,sum(edits) edits,
 count(distinct(firm,digest)) filter(where dup) duplicates,count(distinct(firm,digest)) filter(where approved) approved,
 count(distinct(firm,digest)) filter(where exported) exported,count(distinct(firm,digest)) filter(where imported) imported
 from docs group by grouping sets ((day),())
 ), unique_docs as (
 select s.day,d.firm,d.digest,max(d.pages) pages,
 (array_agg(d.kind order by d.day desc) filter(where d.kind is not null))[1] kind,
 (array_agg(d.direction order by d.day desc) filter(where d.direction is not null))[1] direction
 from docs d cross join lateral (values(d.day),(null::date)) s(day) group by s.day,d.firm,d.digest
 ), kinds as (select day,sum(pages) pages,count(*) filter(where direction='purchase') purchases,count(*) filter(where direction='sale') sales,
 count(*) filter(where kind='advance') advances,count(*) filter(where kind='correction') corrections,count(*) filter(where kind='proforma') proformas
 from unique_docs group by day)
 select jsonb_agg(to_jsonb(t)||coalesce(to_jsonb(k),'{}') order by t.day nulls first) into res from totals t left join kinds k on k.day is not distinct from t.day;
 return jsonb_build_object('rows',res,'budget',private.balance(u));
 elsif op='member' and admin then
 perform from private.ai_config for update;
 if target=u and (args->>'role' is distinct from 'admin' or (args->>'active')::boolean is not true) then raise exception 'self' using errcode='42501';end if;
 insert into public.staff_roles(user_id,role) values(target,args->>'role') on conflict(user_id) do update set role=excluded.role;
 insert into private.permissions values(target,(args->>'active')::boolean,(args->>'ai')::boolean,(args->>'approve')::boolean,
 (args->>'export')::boolean,(args->>'monthly')::bigint,(args->>'daily')::bigint,(args->>'documents')::int,(args->>'pages')::int)
 on conflict(uid) do update set active=excluded.active,ai=excluded.ai,approve=excluded.approve,export=excluded.export,
 monthly=excluded.monthly,daily=excluded.daily,documents=excluded.documents,pages=excluded.pages;
 delete from public.company_users where user_id=target;
 insert into public.company_users(company_id,user_id) select value::uuid,target from jsonb_array_elements_text(args->'firms');
 elsif op='settings' and admin then
 update private.ai_config set model=args->>'model',monthly=(args->>'monthly')::bigint,retries=(args->>'retries')::int,automatic=(args->>'automatic')::boolean;
 elsif op<>'profile' then raise exception 'denied' using errcode='42501';end if;
 return (select jsonb_build_object('uid',u,'role',s.role,'ai',coalesce(p.ai,false),'approve',private.allowed(u,null,'approve'),'export',private.allowed(u,null,'export'),
 'configured',c.secret_id is not null,'model',c.model,'automatic',c.automatic,'monthly',c.monthly,'retries',c.retries,'budget',private.balance(u),
 'users',case when admin then (select jsonb_agg(jsonb_build_object('uid',x.id,'email',x.email,'role',r.role,
 'firms',array(select company_id from public.company_users where user_id=x.id))||coalesce(to_jsonb(m),'{}') order by x.email)
 from auth.users x left join public.staff_roles r on r.user_id=x.id left join private.permissions m on m.uid=x.id
 where x.deleted_at is null and not x.is_anonymous and x.email_confirmed_at is not null) end)
 from public.staff_roles s cross join private.ai_config c left join private.permissions p on p.uid=s.user_id where s.user_id=u);
end$$;
create function public.workspace(op text,args jsonb default '{}') returns jsonb language sql security invoker set search_path='' as $$select private.workspace(op,args)$$;
revoke all on function private.workspace,public.workspace from public,anon;
grant execute on function private.workspace,public.workspace to authenticated;

-- Only the Edge Function can set the key or create and settle calls.
create function private.ai_service(op text,u uuid,args jsonb) returns jsonb language plpgsql security definer
 set search_path='' set timezone='Europe/Warsaw' as $$
declare c private.ai_config; p private.permissions; f uuid:=(args->>'firm')::uuid; rid uuid:=(args->>'id')::uuid;
 d text:=args->>'digest'; pg int:=(args->>'pages')::int; amount bigint; docs int; sheets int; again boolean;
 k text; inp int:=(args->>'input')::int; outp int:=(args->>'output')::int; status text:=args->>'state';
begin
 select * into strict c from private.ai_config for update;
 if op='settle' then
 if status not in ('ok','error','unknown','rejected') or status is null then raise exception 'state';end if;
 update private.calls set state=case when status='rejected' then 'error' else status end,
 input=inp, output=outp, elapsed=(args->>'elapsed')::int,
 cost=case when status='rejected' then 0 when inp>0 and outp>=0 then
 case when model='gemini-3.5-flash-lite' then (inp::bigint*3+outp::bigint*25+9)/10 else (inp::bigint+outp::bigint*6+3)/4 end end
 where id=rid and uid=u and state='pending';
 if not found then raise exception 'missing';end if;
 return private.balance(u);
 end if;
 if op in ('key','check') then
 if not private.allowed(u,null,'admin') then raise exception 'denied' using errcode='42501';end if;
 if op='key' then
 k:=args->>'secret';
 if k is null or length(k) not between 20 and 256 then raise exception 'invalid';end if;
 if c.secret_id is null then update private.ai_config set secret_id=vault.create_secret(k,'invoice_gemini');
 else perform vault.update_secret(c.secret_id,k);end if;
 return '{}'::jsonb;
 end if;
 elsif op in ('prepare','reserve') then
 if f is null or not private.allowed(u,f,'ai') then raise exception 'denied' using errcode='42501';end if;
 if (private.balance(u)->>'remaining')::bigint<=0 then return '{"error":"limit"}';end if;
 else raise exception 'invalid';end if;
 if c.secret_id is null then return '{"error":"missing_key"}';end if;
 if op='reserve' then
 if c.model is distinct from args->>'model' or inp is null or inp not between 1 and 32768 or d is null or d !~ '^[0-9a-f]{64}$' then return '{"error":"size"}';end if;
 select * into strict p from private.permissions where uid=u;
 select count(*),coalesce(sum(n),0),coalesce(bool_or(h=d and company=f),false) into docs,sheets,again
 from (select digest h,firm company,max(pages) n from private.calls where uid=u and started>=date_trunc('month',current_timestamp) group by firm,digest) q;
 -- Reserve the full permitted input window and maximum output, including thinking.
 amount:=case when c.model='gemini-3.5-flash-lite' then 30311 else 20480 end;
 if docs+(case when again then 0 else 1 end)>p.documents or sheets+(case when again then 0 else pg end)>p.pages
 or amount>(private.balance(u)->>'remaining')::bigint then return '{"error":"limit"}';end if;
 insert into private.calls(id,uid,firm,digest,document,model,pages,retry,hold) values(rid,u,f,d,coalesce(args->>'document',d),c.model,pg,again,amount);
 return '{}'::jsonb;
 end if;
 select decrypted_secret into strict k from vault.decrypted_secrets where id=c.secret_id;
 return jsonb_build_object('key',k,'model',c.model,'retries',c.retries);
end$$;
create function public.ai_service(op text,u uuid,args jsonb) returns jsonb language sql security invoker set search_path='' as $$select private.ai_service(op,u,args)$$;
revoke all on function private.ai_service,public.ai_service from public,anon,authenticated;
grant usage on schema private to service_role;
grant execute on function private.ai_service,public.ai_service to service_role;
notify pgrst,'reload schema';

