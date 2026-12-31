create schema if not exists private;
revoke all on schema private from public, anon, authenticated;
grant usage on schema private to authenticated;
create table public.staff_roles(
 user_id uuid primary key references auth.users on delete cascade,
 role text not null check(role in ('admin','manager','accountant','assistant')));
create table public.companies(
 id uuid primary key default gen_random_uuid(), name text not null check(length(btrim(name)) between 1 and 200),
 nip text unique not null check(nip ~ '^[0-9]{10}$'), year int not null check(year between 1900 and 2200),
 created_by uuid not null, created_at timestamptz not null default now(), ids_ready boolean not null default false,
 next_id bigint not null default 700000001 check(next_id between 700000001 and 800000000));
create table public.company_users(
 company_id uuid references public.companies on delete cascade,
 user_id uuid references public.staff_roles on delete cascade, primary key(company_id,user_id));
create index memberships_user on public.company_users(user_id,company_id);
create table public.accounts(
 company_id uuid references public.companies, year int not null, code text check(code ~ '^[0-9]{3}(-[0-9]+)*$'),
 name text not null check(btrim(name)<>''), details jsonb not null, primary key(company_id,year,code));
create table public.contractors(
 company_id uuid references public.companies, id uuid default gen_random_uuid(), fk_position bigint check(fk_position>0),
 name text not null check(btrim(name)<>''), nip text, active boolean not null, address jsonb not null default '{}',
 primary key(company_id,id), unique(company_id,fk_position));
create index contractors_nip on public.contractors(company_id,nip);
create table public.contractor_ids(
 company_id uuid, contractor_id uuid, txt_id bigint not null check(txt_id between 65536 and 99999999999),
 primary key(company_id,contractor_id), unique(company_id,txt_id),
 foreign key(company_id,contractor_id) references public.contractors);
create table public.import_batches(company_id uuid references public.companies,id uuid default gen_random_uuid(),
 created_at timestamptz default now(), status text not null default 'draft',primary key(company_id,id));
create table public.invoices(company_id uuid references public.companies,id uuid default gen_random_uuid(),
 contractor_id uuid not null,batch_id uuid, seller_nip text not null, number text not null, issued date not null,
 digest text not null, fields jsonb not null,primary key(company_id,id),unique(company_id,digest),
 foreign key(company_id,contractor_id) references public.contractors,
 foreign key(company_id,batch_id) references public.import_batches);
create unique index invoice_identity on public.invoices(company_id,seller_nip,extract(year from issued),upper(regexp_replace(trim(number),'[[:space:]]+',' ','g')));
create index invoice_contractor on public.invoices(company_id,contractor_id);
create index invoice_batch on public.invoices(company_id,batch_id);
create table public.invoice_items(company_id uuid, invoice_id uuid,line_no int,details jsonb not null,
 primary key(company_id,invoice_id,line_no),foreign key(company_id,invoice_id) references public.invoices);
create table public.postings(company_id uuid,invoice_id uuid,line_no int,year int not null,account text not null,
 side text not null check(side in ('Wn','Ma')),amount numeric(19,2) not null check(amount>0),
 primary key(company_id,invoice_id,line_no),foreign key(company_id,invoice_id) references public.invoices,
 foreign key(company_id,year,account) references public.accounts);
create index postings_account on public.postings(company_id,year,account);
create table public.audit_log(company_id uuid references public.companies,id bigint generated always as identity,
 actor uuid not null, event text not null, created_at timestamptz not null default now(),primary key(company_id,id));

do $$ declare t text; begin
foreach t in array array['staff_roles','companies','company_users','accounts','contractors','contractor_ids','import_batches','invoices','invoice_items','postings','audit_log'] loop
 execute format('alter table public.%I enable row level security',t);
 execute format('revoke all on public.%I from public,anon,authenticated',t);
 execute format('grant select on public.%I to authenticated',t);
 if t in ('company_users','staff_roles') then
 execute format('create policy own on public.%I for select to authenticated using (user_id=(select auth.uid()))',t);
 else
 execute format('create policy member on public.%I for select to authenticated using (%I in (select company_id from public.company_users where user_id=(select auth.uid())))',t,case when t='companies' then 'id' else 'company_id' end);
 end if;
end loop; end $$;

create function private.bootstrap_admin() returns trigger language plpgsql security definer set search_path='' as $$
begin
 if new.email_confirmed_at is not null and lower(new.email)='REPLACE_WITH_VERIFIED_ADMIN_EMAIL'
 and not exists(select 1 from public.staff_roles where role='admin') then
 insert into public.staff_roles values(new.id,'admin') on conflict do nothing;
 end if;
 return new;
end $$;
revoke all on function private.bootstrap_admin() from public,anon,authenticated;
create trigger first_admin after insert or update of email_confirmed_at on auth.users
 for each row execute function private.bootstrap_admin();

create function private.add_company(payload jsonb) returns uuid language plpgsql security definer set search_path='' as $$
declare uid uuid:=auth.uid(); cid uuid; tax text:=payload->>'nip'; yr int:=(payload->>'year')::int;
begin
 if not exists(select from public.staff_roles where user_id=uid and role in ('admin','manager')) then
 raise exception 'role_required' using errcode='42501'; end if;
 if payload->>'planNip' is distinct from tax or payload->>'directoryNip' is distinct from tax
 or (payload->>'planYear')::int is distinct from yr or coalesce(jsonb_array_length(payload->'accounts'),0)<1
 or coalesce(jsonb_array_length(payload->'contractors'),0)<1 or tax !~ '^[0-9]{10}$' or tax=repeat(left(tax,1),10)
 or (select sum(substr(tax,i,1)::int * (array[6,5,7,2,3,4,5,6,7])[i])%11 from generate_series(1,9) i)<>right(tax,1)::int
 then raise exception 'invalid_sources'; end if;
 insert into public.companies(name,nip,year,created_by) values(trim(payload->>'name'),tax,yr,uid) returning id into cid;
 insert into public.company_users select cid,user_id from public.staff_roles where user_id=uid or role='admin';
 insert into public.accounts select cid,yr,a->>'code',a->>'name',a from jsonb_array_elements(payload->'accounts') a;
 insert into public.contractors(company_id,fk_position,name,nip,active,address)
 select cid,coalesce((c->>'position')::bigint,0),c->>'name',nullif(c->>'nip',''),(c->>'active')::boolean,c->'address'
 from jsonb_array_elements(payload->'contractors') c;
 insert into public.audit_log(company_id,actor,event) values(cid,uid,'company_created');
 return cid;
end $$;
create function public.add_company(payload jsonb) returns uuid language sql security invoker set search_path='' as $$ select private.add_company(payload) $$;
revoke all on function private.add_company(jsonb),public.add_company(jsonb) from public,anon;
grant execute on function private.add_company(jsonb),public.add_company(jsonb) to authenticated;
