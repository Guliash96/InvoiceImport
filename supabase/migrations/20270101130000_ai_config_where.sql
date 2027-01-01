-- "UPDATE requires a WHERE clause": settings and the first API key could not be saved.
do $migration$
declare fn regprocedure; d text; fixed text;
begin
 foreach fn in array array['private.workspace(text,jsonb)','private.ai_service(text,uuid,jsonb)']::regprocedure[] loop
  d:=pg_get_functiondef(fn);
  fixed:=regexp_replace(d,'(update private\.ai_config set [^;]*?)(;)','\1 where singleton\2','g');
  fixed:=replace(fixed,'where singleton where singleton','where singleton');
  if fixed<>d then execute fixed; end if;
 end loop;
end $migration$;
