-- Preserve the installed access checks. Use the invoice NIP in the approval
-- without changing the existing contractor, FK position or TXT identifier.
do $migration$
declare
 d text := pg_get_functiondef('private.approve_invoice(uuid,uuid,integer,jsonb)'::regprocedure);
 old_guard text := $old$if p.name<>card->>'name' or nullif(regexp_replace(upper(p.nip),'^PL|[ -]','','g'),'') is distinct from tax then raise exception 'conflict';end if;$old$;
 new_guard text := $body$
 if p.name is distinct from card->>'name' then raise exception 'conflict'; end if;
 if nullif(btrim(p.nip),'') is null and tax is not null then
   declare
     roleprefix text := case when v.seller_nip=own then 'buyer' else 'seller' end;
     src jsonb;
     stored jsonb;
     addr jsonb;
     fld text;
     actual text;
     wanted text;
   begin
     if tax !~ '^[0-9]{10}$' or tax=repeat(left(tax,1),10)
        or (select sum(substr(tax,i,1)::int*(array[6,5,7,2,3,4,5,6,7])[i])%11
            from generate_series(1,9) i) <> right(tax,1)::int
        or coalesce(p.address->>'krajKod','PL') <> 'PL'
        or f->>(roleprefix||'Country') is distinct from 'PL'
        or exists(select from public.contractors c where c.company_id=firm and c.id<>p.id and not c.test_only
          and (regexp_replace(upper(c.nip),'^PL|[ .-]','','g')=tax
            or (lower(regexp_replace(c.name,'[^[:alnum:]]','','g'))=lower(regexp_replace(p.name,'[^[:alnum:]]','','g'))
                and lower(regexp_replace(btrim(c.address->>'miejscowosc'),'[[:space:]]+',' ','g'))
                  = lower(regexp_replace(btrim(p.address->>'miejscowosc'),'[[:space:]]+',' ','g')))))
        or exists(select from public.invoices prior where prior.company_id=firm and prior.contractor_id=p.id
             and prior.approval->'card'->>'nip' is not null and prior.approval->'card'->>'nip'<>tax)
     then raise exception 'conflict'; end if;
     src := jsonb_build_object('name',f->>(roleprefix||'Name'),'street',f->>(roleprefix||'Street'),
       'house',f->>(roleprefix||'House'),'unit',f->>(roleprefix||'Unit'),
       'postalCode',f->>(roleprefix||'PostalCode'),'city',f->>(roleprefix||'City'));
     stored := jsonb_build_object('name',p.name,'street',p.address->>'ulica','house',p.address->>'dom',
       'unit',p.address->>'lokal','postalCode',p.address->>'kodpocz','city',p.address->>'miejscowosc');
     if coalesce(src->>'unit','')='' and coalesce(stored->>'unit','')<>''
        and regexp_replace(src->>'house','[[:space:]]*/[[:space:]]*','/','g')
            = (stored->>'house')||'/'||(stored->>'unit') then
       src := src || jsonb_build_object('house',stored->>'house','unit',stored->>'unit');
     end if;
     foreach addr in array array[src,card] loop
       foreach fld in array array['name','street','house','unit','postalCode','city'] loop
         actual := lower(regexp_replace(btrim(coalesce(addr->>fld,'')),'[[:space:]]+',' ','g'));
         wanted := lower(regexp_replace(btrim(coalesce(stored->>fld,'')),'[[:space:]]+',' ','g'));
         if fld='street' then
           actual := regexp_replace(actual,'^(ul[.][ ]*|(ul|ulica) +)','');
           wanted := regexp_replace(wanted,'^(ul[.][ ]*|(ul|ulica) +)','');
         elsif fld='postalCode' then
           actual := replace(actual,'-','');
           wanted := replace(wanted,'-','');
           if wanted !~ '^[0-9]{5}$' then raise exception 'conflict'; end if;
         elsif fld='name' then
           actual := regexp_replace(actual,'[^[:alnum:]]','','g');
           wanted := regexp_replace(wanted,'[^[:alnum:]]','','g');
         end if;
         if actual<>wanted or (fld<>'unit' and wanted='') then raise exception 'conflict'; end if;
       end loop;
     end loop;
   end;
 elsif nullif(regexp_replace(upper(p.nip),'^PL|[ .-]','','g'),'') is distinct from tax then
   raise exception 'conflict';
 end if;
$body$;
begin
 if position(old_guard in d)=0 or position('private.allowed' in d)=0 then
   raise exception 'Unexpected approve_invoice definition';
 end if;
 execute replace(d,old_guard,new_guard);
end
$migration$;
