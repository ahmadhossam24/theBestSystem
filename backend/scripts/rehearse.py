"""Stage 23 destructive tests ONLY on newly named disposable databases.

Requires local PostgreSQL client utilities matching the server major version;
set PG_BIN to their directory if not on PATH. The DB account needs CREATEDB.
DJANGO_DEBUG=1 and --confirm-disposable are mandatory. Existing database names
are never dropped or used as rehearsal targets.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql

BASE=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser()
parser.add_argument("--confirm-disposable", action="store_true")
args=parser.parse_args()
if not args.confirm_disposable or os.environ.get("DJANGO_DEBUG","").lower() not in {"1","true","yes"}:
    raise SystemExit("Use a DEV PostgreSQL server, DJANGO_DEBUG=1 and --confirm-disposable.")

def utility(name):
    path=shutil.which(str(Path(os.environ["PG_BIN"])/name)) if os.environ.get("PG_BIN") else shutil.which(name)
    if not path:
        raise SystemExit(f"Missing {name}; install PostgreSQL client tools of the server major version.")
    return path

dump,restore=utility("pg_dump"),utility("pg_restore")
server_env=os.environ.copy()
connection_args=dict(host=os.environ.get("POSTGRES_HOST","127.0.0.1"),
                     port=os.environ.get("POSTGRES_PORT","5432"),
                     user=os.environ.get("POSTGRES_USER","operations"),
                     password=os.environ.get("POSTGRES_PASSWORD",""),
                     dbname="postgres",connect_timeout=5)
pg_env={**server_env,"PGHOST":connection_args["host"],"PGPORT":str(connection_args["port"]),
        "PGUSER":connection_args["user"],"PGPASSWORD":connection_args["password"]}
unique=uuid4().hex[:12]
src,dst=f"stage23_src_{unique}",f"stage23_dst_{unique}"

def run(cmd, db=None, capture=False):
    env={**server_env,"POSTGRES_DB":db} if db else pg_env
    return subprocess.run(cmd,cwd=BASE,env=env,check=True,text=True,capture_output=capture).stdout

def manage(db,*args):
    run([sys.executable,"manage.py",*args],db)

def summary(db):
    return json.loads(run([sys.executable,"scripts/rehearsal_fixture.py","summary"],db,capture=True).strip())

created=[]
with psycopg.connect(**connection_args,autocommit=True) as conn:
    try:
        for name in (src,dst):
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
            created.append(name)
        manage(src,"migrate","--noinput")
        manage(src,"makemigrations","--check","--dry-run")
        # Full reverse on an empty disposable source, then reapply from scratch.
        manage(src,"migrate","operations","zero","--noinput")
        manage(src,"migrate","--noinput")
        print("PASS — empty database forward/reverse/reapply",flush=True)
        run([sys.executable,"scripts/rehearsal_fixture.py","seed"],src)
        before=summary(src)
        manage(src,"migrate","operations","0001","--noinput")
        manage(src,"migrate","--noinput")
        after=summary(src)
        if before!=after:
            raise AssertionError("Synthetic fixture changed during guard migration reverse/reapply.")
        print("PASS — populated database reverse to 0001 and reapply latest preserved all domain rows",flush=True)
        with tempfile.TemporaryDirectory(prefix="stage23-backup-") as tmp:
            archive=Path(tmp)/"synthetic.dump"
            run([dump,"--no-password","-Fc","--no-owner","--no-privileges","-d",src,"-f",str(archive)])
            run([restore,"--no-password","--exit-on-error","--no-owner","--no-privileges","-d",dst,str(archive)])
            recovered=summary(dst)
            if recovered!=before:
                raise AssertionError("Restore did not match the source fixture.")
            # Inspect actual restored SQL constraints/triggers, not only ORM row contents.
            with psycopg.connect(**{**connection_args,"dbname":dst}) as restored:
                constraints=restored.execute("SELECT count(*) FROM pg_constraint WHERE conname LIKE 'ops_%'").fetchone()[0]
                guards=restored.execute("SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'ops_guard_%'").fetchone()[0]
                assert constraints>=31 and guards>=15,(constraints,guards)
            print(f"PASS — PostgreSQL backup/restore, {archive.stat().st_size} bytes, {constraints} extra constraints and {guards} guards",flush=True)
            print("MATCHED SHA256:",before["sha256"],flush=True)
            print("MATCHED DOMAIN TABLE COUNTS:",json.dumps(before["counts"],sort_keys=True),flush=True)
    finally:
        for name in reversed(created):
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
        print("Disposable rehearsal databases removed.",flush=True)
