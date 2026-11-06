"""Synthetic durable smoke test including a restart of the project-owned cluster."""
from dataclasses import replace
import json
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy import text

from arm_api.main import create_app
from arm_api.settings import Settings
from arm_api.storage import make_engine
from arm_api.migrations import HEAD_REVISION
from arm_api.worker import Worker
from scripts.local_postgres import ENV, DATA, PORT, run_binary, start, validate_state


def main():
    validate_state()
    load_dotenv(ENV, override=True)
    settings = replace(Settings.from_env(), processor="rule_based")
    import os
    token = json.loads(os.environ["ARM_CREDENTIALS_JSON"])[0]["token"]
    headers = {"X-API-Key": token}
    external_id = "phase3-postgresql-verification-" + uuid4().hex
    with TestClient(create_app(settings)) as client:
        created = client.post("/v1/requests", headers=headers, json={
            "external_id": external_id, "subject": "SINTETICKA PROVERA — pristup folderu",
            "text": "Test podaci: potreban je pristup deljenom folderu za jednog korisnika.",
        })
        assert created.status_code == 201
        request_id = created.json()["id"]
        path = f"/v1/requests/{request_id}"
        processed = client.post(path + "/process", headers=headers)
        assert processed.status_code == 202
        worker = Worker(settings)
        try:
            assert worker.run_once()
        finally:
            worker.close()
        processed = client.get(path, headers=headers)
        assert processed.json()["status"] == "awaiting_review"
        assert processed.json()["result"]["trace"]["llm_calls"] == 0
        approved = client.post(path + "/review", headers=headers, json={
            "expected_version": processed.json()["version"], "decision": "approve",
            "draft": "Sintetička tehnička provera. Poruka se ne šalje.",
        })
        assert approved.status_code == 200
        assert approved.json()["status"] == "approved"

    engine = make_engine(settings.database_url)
    try:
        with engine.connect() as connection:
            server_before = connection.execute(text("SELECT pg_postmaster_start_time()")).scalar_one()
            version = connection.execute(text("SHOW server_version")).scalar_one()
            listen = connection.execute(text("SHOW listen_addresses")).scalar_one()
            assert listen == "127.0.0.1"
            role = dict(connection.execute(text(
                "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolreplication "
                "FROM pg_roles WHERE rolname=current_user"
            )).mappings().one())
            assert role["rolname"] == "arm_app"
            assert not any(role[key] for key in ("rolsuper", "rolcreatedb", "rolcreaterole", "rolreplication"))
    finally:
        engine.dispose()
    # Only the validated project data directory is controlled. No installed service is stopped.
    run_binary("pg_ctl", "-D", DATA, "-m", "fast", "-w", "-t", "20", "stop")
    start()
    with TestClient(create_app(settings)) as client:
        saved = client.get(path, headers=headers)
        assert saved.status_code == 200
        assert saved.json() == approved.json()
        audit = client.get(path + "/audit", headers=headers).json()
        assert [entry["action"] for entry in audit] == [
            "received", "queued", "processing_started", "processed", "approved",
        ]
    engine = make_engine(settings.database_url)
    try:
        with engine.connect() as connection:
            server_after = connection.execute(text("SELECT pg_postmaster_start_time()")).scalar_one()
            assert server_after > server_before
            leftover_test_schemas = connection.execute(text(
                "SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'arm_test_%'"
            )).scalar_one()
            assert leftover_test_schemas == 0
    finally:
        engine.dispose()
    evidence = {
        "server_version": version, "host": "127.0.0.1", "port": PORT,
        "database": "ai_request_manager", "application_role": role,
        "bind_addresses": listen, "schema_revision": HEAD_REVISION,
        "synthetic_request_id": request_id, "external_id": external_id,
        "saved_status": "approved", "audit_entries_after_restart": len(audit),
        "postgresql_started_before": server_before.isoformat(),
        "postgresql_started_after": server_after.isoformat(),
        "persistence_after_server_restart_verified": True,
        "leftover_test_schemas": leftover_test_schemas,
        "live_ai_calls": 0, "outgoing_emails": 0,
    }
    target = Path(__file__).resolve().parents[4] / "reports/faza-3/postgresql-restart-verification-latest.json"
    target.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print("PostgreSQL server restart verified: approved request and 5 audit entries persisted.")
    print("Application role is not a superuser; no leftover test schemas; zero live AI calls.")


if __name__ == "__main__":
    main()
