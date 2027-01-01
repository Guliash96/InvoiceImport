-- Keep existing model options, limits, call history and privileges.
alter table private.ai_config drop constraint ai_config_model_check,
 add constraint ai_config_model_check check(model in ('gemini-3.8-flash','gemini-3.5-flash-lite','gemini-3.1-flash-lite')),
 alter column model set default 'gemini-3.8-flash';

-- Prices in micro-USD. Charge by the model recorded on each call, including calls in flight.
do $migration$
declare
 d text := pg_get_functiondef('private.ai_service(text,uuid,jsonb)'::regprocedure);
 old_cost text := $s$case when model='gemini-3.5-flash-lite' then$s$;
 old_hold text := $s$case when c.model='gemini-3.5-flash-lite' then 30311$s$;
begin
 if position(old_cost in d)=0 or position(old_hold in d)=0 or position('gemini-3.8-flash' in d)>0 then
  raise exception 'Unexpected ai_service definition';
 end if;
 d:=replace(d,old_cost,$s$case when model='gemini-3.8-flash' then
 ((inp::bigint*30 + outp::bigint*150 - least(inp::bigint,greatest(0,coalesce((args->>'cached')::bigint,0)))*27 + 19)/20)
 when model='gemini-3.5-flash-lite' then$s$);
 -- Maximum 32768 input and 8192 output tokens.
 d:=replace(d,old_hold,$s$case when c.model='gemini-3.8-flash' then 110592 when c.model='gemini-3.5-flash-lite' then 30311$s$);
 execute d;
 update private.ai_config set model='gemini-3.8-flash' where singleton and model='gemini-3.5-flash-lite';
 if not found then raise exception 'Model changed during rollout'; end if;
end $migration$;
