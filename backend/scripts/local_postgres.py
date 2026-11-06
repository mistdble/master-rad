"""Project-owned Windows PostgreSQL cluster. Never modifies an installed service."""
import argparse
import json
from pathlib import Path
import secrets
import socket
import subprocess
import sys

from dotenv import dotenv_values, set_key, unset_key
import psycopg
from psycopg import sql
from sqlalchemy.engine import URL

from arm_api.migrations import upgrade_database

BACKEND = Path(__file__).resolve().parents[1]
LOCAL = BACKEND / ".local-postgres"
DATA = LOCAL / "data"
ENV = BACKEND / ".env"
ADMIN_ENV = LOCAL / "admin.env"
STATE = LOCAL / "instance.json"
BIN = Path(r"C:\Program Files\PostgreSQL\18\bin")
PORT = 55433
ADMIN = "arm_admin"
APP_USER = "arm_app"
DATABASE = "ai_request_manager"


def run_binary(name, *arguments, check=True):
    # A file avoids inherited PIPE handles keeping pg_ctl's parent blocked on Windows.
    with (LOCAL / "setup.log").open("a", encoding="utf-8") as log:
        result = subprocess.run(
            [str(BIN / (name + ".exe")), *map(str, arguments)],
            stdout=log, stderr=subprocess.STDOUT, text=True, timeout=45,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    if check and result.returncode != 0:
        # Commands use password files, never password arguments.
        raise RuntimeError("PostgreSQL command failed; inspect .local-postgres/setup.log")
    return result


def validate_state():
    if not STATE.is_file():
        raise RuntimeError("Project cluster is not initialized; use init")
    state = json.loads(STATE.read_text(encoding="utf-8"))
    if state != {"data": str(DATA), "port": PORT, "database": DATABASE}:
        raise RuntimeError("Local instance identity differs; refusing to control another cluster")


def is_running():
    return run_binary("pg_ctl", "-D", DATA, "status", check=False).returncode == 0


def start():
    validate_state()
    if is_running():
        return
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", PORT))
        except OSError:
            raise RuntimeError("Project PostgreSQL port is already in use; no other server will be stopped") from None
    run_binary("pg_ctl", "-D", DATA, "-l", LOCAL / "server.log",
               "-o", f"-h 127.0.0.1 -p {PORT}", "-w", "-t", "20", "start")


def initialize():
    if not (BIN / "initdb.exe").is_file():
        raise RuntimeError("PostgreSQL 18 binaries not found at configured location")
    LOCAL.mkdir(exist_ok=True)
    values = dotenv_values(ENV) if ENV.is_file() else {}
    private = dotenv_values(ADMIN_ENV) if ADMIN_ENV.is_file() else {}
    password_keys = ("ARM_LOCAL_PG_ADMIN_PASSWORD", "ARM_LOCAL_PG_APP_PASSWORD")
    for key in password_keys:
        values[key] = private.get(key) or values.get(key)
    if STATE.exists():
        validate_state()
        if not all(values.get(key) for key in password_keys):
            raise RuntimeError("Existing local instance credentials missing; no password will be reset")
    else:
        if DATA.exists() and any(DATA.iterdir()):
            raise RuntimeError("Unrecognized data directory is not empty; refusing to modify it")
        values["ARM_LOCAL_PG_ADMIN_PASSWORD"] = secrets.token_urlsafe(32)
        values["ARM_LOCAL_PG_APP_PASSWORD"] = secrets.token_urlsafe(32)
        ENV.touch(exist_ok=True)
        STATE.write_text(json.dumps({"data": str(DATA), "port": PORT, "database": DATABASE}, indent=2), encoding="utf-8")

    ADMIN_ENV.touch(exist_ok=True)
    for key in password_keys:
        set_key(ADMIN_ENV, key, values[key])
        # The API process needs only the application URL, never the cluster admin password.
        if key in dotenv_values(ENV):
            unset_key(ENV, key)

    if not (DATA / "PG_VERSION").is_file():
        password_file = LOCAL / "init-password.tmp"
        try:
            password_file.write_text(values["ARM_LOCAL_PG_ADMIN_PASSWORD"] + "\n", encoding="utf-8")
            run_binary("initdb", "-D", DATA, "-U", ADMIN, "--encoding=UTF8", "--locale=C",
                       "--auth-host=scram-sha-256", "--auth-local=scram-sha-256",
                       "--pwfile", password_file)
        finally:
            password_file.unlink(missing_ok=True)
    start()
    with psycopg.connect(host="127.0.0.1", port=PORT, user=ADMIN,
                         password=values["ARM_LOCAL_PG_ADMIN_PASSWORD"],
                         dbname="postgres", connect_timeout=5, autocommit=True) as connection:
        if connection.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (APP_USER,)).fetchone() is None:
            connection.execute(sql.SQL(
                "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION"
            ).format(sql.Identifier(APP_USER), sql.Literal(values["ARM_LOCAL_PG_APP_PASSWORD"])))
        db = connection.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=%s", (DATABASE,),
        ).fetchone()
        if db is None:
            connection.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(
                sql.Identifier(DATABASE), sql.Identifier(APP_USER),
            ))
        elif db[0] != APP_USER:
            raise RuntimeError("Database has an unexpected owner; refusing to modify it")
        connection.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(DATABASE)))

    url = URL.create("postgresql+psycopg", username=APP_USER,
                     password=values["ARM_LOCAL_PG_APP_PASSWORD"], host="127.0.0.1",
                     port=PORT, database=DATABASE).render_as_string(hide_password=False)
    set_key(ENV, "ARM_DATABASE_URL", url)
    set_key(ENV, "ARM_TEST_DATABASE_URL", url)
    if not values.get("ARM_CREDENTIALS_JSON") or values.get("ARM_CREDENTIALS_JSON") == "[]":
        set_key(ENV, "ARM_CREDENTIALS_JSON", json.dumps([{
            "token": secrets.token_urlsafe(32), "tenant_id": "demo", "actor_id": "operator1",
        }]))
    if not values.get("ARM_PROCESSOR"):
        set_key(ENV, "ARM_PROCESSOR", "rule_based")
    upgrade_database(url)
    from dotenv import load_dotenv
    from arm_api.settings import Settings
    from scripts.bootstrap_identity import initialize as initialize_identity
    load_dotenv(ENV, override=True)
    initialize_identity(Settings.from_env(), LOCAL / 'admin-logins.json')
    print(f"Project PostgreSQL ready at 127.0.0.1:{PORT}; database={DATABASE}")
    print("Credentials saved to ignored backend/.env; installed PostgreSQL service is unchanged.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "start", "stop", "status"))
    action = parser.parse_args().action
    if action == "init":
        initialize()
    else:
        validate_state()
        if action == "start":
            start()
        elif action == "stop" and is_running():
            run_binary("pg_ctl", "-D", DATA, "-m", "fast", "-w", "-t", "20", "stop")
        print("Project PostgreSQL is " + ("running" if is_running() else "stopped"))


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
    except Exception as error:
        print(f"Local PostgreSQL operation failed ({type(error).__name__}); credentials omitted", file=sys.stderr)
        raise SystemExit(1) from None
