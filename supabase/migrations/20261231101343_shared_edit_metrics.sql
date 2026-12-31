-- Metadata for corrections to existing shared rows does not imply an uploaded PDF.
do $fix$
declare d text;
begin
 d:=pg_get_functiondef('private.workspace(text,jsonb)'::regprocedure);
 if position('and source ~' in d)=0 or position('and pages between 1 and 10000' in d)=0 then raise exception 'workspace version';end if;
 d:=replace(d,$a$and source ~ '^[0-9a-f]{64}$'$a$,$b$and (source ~ '^[0-9a-f]{64}$' or (source is null and action in ('edit','duplicate')))$b$);
 d:=replace(d,'and pages between 1 and 10000',$b$and (pages between 1 and 10000 or (pages is null and action in ('edit','duplicate')))$b$);
 execute d;
end $fix$;

