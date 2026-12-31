"""Two real PostgreSQL connections to an isolated loopback-only cluster."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os, socket, subprocess, tempfile, uuid
from threading import Barrier

bin_path=Path(os.environ["ProgramFiles"])/"PostgreSQL/18/bin"
migration=Path("supabase/migrations/20261231100012_invoice_workspace.sql").read_text(encoding="utf-8-sig")
def section(start,end):
    return migration[migration.index(start):migration.index(end,migration.index(start))]
def invoke(cmd,*args,data=None):
    result=subprocess.run([bin_path/(cmd+".exe"),*args],check=True,input=data,
        encoding="utf-8",stdout=subprocess.PIPE if cmd=="psql" else subprocess.DEVNULL,timeout=45,creationflags=subprocess.CREATE_NO_WINDOW).stdout
    return (result or "").strip()

with socket.socket() as sock:
    sock.bind(("127.0.0.1",0))
    port=str(sock.getsockname()[1])
with tempfile.TemporaryDirectory(dir="build") as root:
    db=Path(root).resolve()/"db"
    user="s"+uuid.uuid4().hex
    invoke("initdb","-D",db,"-U",user,"-A","trust","-E","UTF8","--locale=C")
    def sql(statement):
        return invoke("psql","-X","-h","127.0.0.1","-p",port,"-U",user,"-d","postgres","-Atq","-v","ON_ERROR_STOP=1",data=statement)
    invoke("pg_ctl","-D",db,"-l",db.parent/"local.log","-o",f"-h 127.0.0.1 -p {port}","-w","start")
    try:
        uid,firm=uuid.uuid4(),uuid.uuid4()
        sql(f"""create schema private;create schema auth;
        create role anon;create role authenticated;
        create table auth.users(id uuid primary key);
        create table public.staff_roles(user_id uuid,role text);
        create table public.company_users(user_id uuid,company_id uuid);
        insert into auth.users values('{uid}');
        insert into public.staff_roles values('{uid}','admin');
        {section('create table private.ai_config','insert into public.company_users')}
        {section('create table private.calls','create function private.can_access')}
        {section('create function private.balance','create function private.workspace')}
        {section('create function private.ai_service','create function public.ai_service')}
        update private.ai_config set monthly=40000,secret_id=gen_random_uuid();""")
        start=Barrier(2)
        def reserve(i):
            start.wait()
            return sql(f"""begin;
            select private.ai_service('reserve','{uid}',jsonb_build_object('id',gen_random_uuid(),'firm','{firm}',
            'digest',repeat('{i}',64),'input',100,'pages',1,'model','gemini-3.5-flash-lite'));
            select pg_sleep(0.5);commit;""")
        with ThreadPoolExecutor(2) as pool:
            result=list(pool.map(reserve,[1,2]))
        assert sorted(result)==['{"error": "limit"}','{}'],result
        assert sql("select count(*) from private.calls;")=="1"
        print("PASS 2 sessions, 1 reservation, 1 rejected")
    finally:
        invoke("pg_ctl","-D",db,"-m","fast","-w","stop")

