from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Barrier, Event
import time

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select, update

from reqproc.models import ProcessingResult
from arm_api.job_queue import JobQueue, config_digest, utc
from arm_api.main import create_app
from arm_api.storage import audit, jobs, make_engine, requests
from arm_api.worker import Worker

HEADERS = {"X-API-Key": "a" * 40}


def enqueue(client, external_id="queue-test"):
    response = client.post("/v1/requests", headers=HEADERS, json={
        "external_id": external_id, "subject": "Pristup folderu",
        "text": "Potreban je pristup deljenom folderu za jednog korisnika.",
    })
    assert response.status_code == 201
    path = "/v1/requests/" + response.json()["id"]
    queued = client.post(path + "/process", headers=HEADERS)
    assert queued.status_code == 202
    return path, queued.json()


@pytest.fixture
def runtime(settings):
    settings = replace(settings, job_max_attempts=3, job_lease_seconds=10,
                       job_timeout_seconds=30, job_retry_seconds=1)
    clock = [datetime(2030, 1, 1, tzinfo=timezone.utc)]
    engine = make_engine(settings.database_url)
    queue = JobQueue(engine, settings, config_digest(settings.domain_path), lambda: clock[0])
    with TestClient(create_app(settings)) as client:
        yield settings, client, queue, clock
    engine.dispose()


def worker_run(settings, clock, factory=None):
    worker = Worker(settings, factory, clock=lambda: clock[0], heartbeat=False)
    try:
        return worker.run_once()
    finally:
        worker.close()


def job(client, path):
    response = client.get(path + "/job", headers=HEADERS)
    assert response.status_code == 200
    return response.json()


def test_api_enqueues_without_model_and_restart_preserves_queue(runtime):
    settings, client, queue, clock = runtime
    path, row = enqueue(client)
    assert row["status"] == "queued" and row["result"] is None
    duplicate = client.post(path + "/process", headers=HEADERS)
    assert duplicate.status_code == 202 and duplicate.json()["version"] == row["version"]
    assert job(client, path)["attempts"] == 0
    with TestClient(create_app(settings)) as restarted:
        assert restarted.get(path, headers=HEADERS).json()["status"] == "queued"
    assert worker_run(settings, clock)
    saved = client.get(path, headers=HEADERS).json()
    assert saved["status"] == "awaiting_review"
    assert job(client, path)["status"] == "succeeded"
    assert not worker_run(settings, clock)
    with queue.engine.connect() as connection:
        assert len(connection.execute(select(jobs)).all()) == 1


def test_retry_backoff_is_bounded_and_manual_retry_starts_new_generation(runtime):
    settings, client, queue, clock = runtime
    class Broken:
        def process(self, request):
            raise RuntimeError("secret-must-not-appear")
    path, row = enqueue(client)
    for attempt in (1, 2, 3):
        assert worker_run(settings, clock, lambda: Broken())
        state = job(client, path)
        assert state["attempts"] == attempt
        assert "secret-must-not-appear" not in json.dumps(state)
        if attempt < 3:
            assert state["status"] == "retry_wait"
            assert not worker_run(settings, clock, lambda: Broken())
            duplicate = client.post(path + "/process", headers=HEADERS)
            assert duplicate.status_code == 202 and duplicate.json()["status"] == "retry_wait"
            assert job(client, path)["attempts"] == attempt
            clock[0] += timedelta(seconds=2 ** (attempt - 1))
    assert state["status"] == "dead" and state["last_error_code"] == "processor_error"
    assert client.get(path, headers=HEADERS).json()["status"] == "failed"
    assert not worker_run(settings, clock)
    assert client.post(path + "/process", headers=HEADERS).status_code == 202
    assert job(client, path)["generation"] == 2
    assert job(client, path)["attempts"] == 0
    assert worker_run(settings, clock)
    assert job(client, path)["status"] == "succeeded"
    actions = [x["action"] for x in client.get(path + "/audit", headers=HEADERS).json()]
    assert actions.count("processing_started") == 4
    assert actions.count("retry_scheduled") == 2 and actions.count("manual_retry") == 1


def test_expired_worker_cannot_commit_or_resurrect_lease(runtime):
    settings, client, queue, clock = runtime
    path, row = enqueue(client)
    old = queue.claim("old-worker")
    assert old is not None
    clock[0] += timedelta(seconds=11)
    assert not queue.finish(old, result={"marker": "old"}, draft="Old result")
    assert not queue.renew(old)
    assert queue.recover_expired() == 1
    clock[0] += timedelta(seconds=1)
    current = queue.claim("new-worker")
    assert current.job["attempts"] == 2
    assert current.job["lease_token"] != old.job["lease_token"]
    assert not queue.finish(old, result={"marker": "old"}, draft="Old result")
    assert queue.finish(current, result={"marker": "new"}, draft="New result")
    saved = client.get(path, headers=HEADERS).json()
    assert saved["result"] == {"marker": "new"}
    assert saved["status"] == "awaiting_review"
    assert not queue.finish(current, result={"marker": "duplicate"}, draft="Duplicate")


def test_renewal_never_exceeds_attempt_deadline(runtime):
    settings, client, queue, clock = runtime
    path, row = enqueue(client)
    claim = queue.claim("renewing-worker")
    deadline = utc(claim.job["deadline_at"])
    for _ in range(3):
        clock[0] += timedelta(seconds=8)
        assert queue.renew(claim)
    assert utc(datetime.fromisoformat(job(client, path)["lease_until"])) <= deadline
    clock[0] += timedelta(seconds=7)
    assert not queue.renew(claim)
    assert not queue.finish(claim, result={}, draft="Too late")
    assert queue.recover_expired() == 1


def test_final_expired_attempt_is_terminal(runtime):
    settings, client, queue, clock = runtime
    path, row = enqueue(client)
    with queue.engine.begin() as connection:
        connection.execute(update(jobs).values(max_attempts=1))
    claim = queue.claim("crashed-final-worker")
    clock[0] += timedelta(seconds=11)
    assert queue.recover_expired() == 1
    assert job(client, path)["status"] == "dead"
    assert client.get(path, headers=HEADERS).json()["status"] == "failed"
    assert queue.claim("another-worker") is None


def test_two_concurrent_workers_claim_one_job_once(runtime):
    settings, client, queue, clock = runtime
    enqueue(client)
    barrier = Barrier(2)
    def claim(name):
        barrier.wait(timeout=5)
        return queue.claim(name)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(claim, name) for name in ("one", "two")]
        claimed = [future.result(timeout=10) for future in futures]
    assert sum(value is not None for value in claimed) == 1


def test_postgres_skips_locked_job_and_claims_another(runtime):
    settings, client, queue, clock = runtime
    if queue.engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL row-lock behavior")
    path1, row1 = enqueue(client, "locked")
    path2, row2 = enqueue(client, "unlocked")
    with ThreadPoolExecutor(max_workers=1) as pool:
        with queue.engine.begin() as connection:
            connection.execute(select(jobs).where(jobs.c.request_id == row1["id"]).with_for_update()).one()
            future = pool.submit(queue.claim, "parallel-worker")
            claimed = future.result(timeout=3)
            assert claimed.request["id"] == row2["id"]


def test_configuration_change_requires_manual_retry_without_provider_call(runtime):
    settings, client, queue, clock = runtime
    path, row = enqueue(client)
    calls = []
    def factory():
        calls.append(True)
        raise AssertionError("Provider must not be built")
    assert worker_run(replace(settings, processor="openai"), clock, factory)
    state = job(client, path)
    assert state["status"] == "dead" and state["last_error_code"] == "configuration_changed"
    assert state["attempts"] == 1 and calls == []


def test_worker_rechecks_input_limit_before_provider(runtime):
    settings, client, queue, clock = runtime
    path, row = enqueue(client)
    with queue.engine.begin() as connection:
        connection.execute(update(requests).where(requests.c.id == row["id"]).values(text="x" * 5000))
    calls = []
    def factory():
        calls.append(True)
        raise AssertionError("Provider must not be built")
    assert worker_run(settings, clock, factory)
    assert job(client, path)["last_error_code"] == "input_too_long"
    assert job(client, path)["status"] == "dead" and calls == []


def test_live_heartbeat_keeps_long_running_attempt_owned(settings):
    settings = replace(settings, job_lease_seconds=2, job_timeout_seconds=8)
    started, release = Event(), Event()
    class Blocking:
        def process(self, request):
            started.set()
            assert release.wait(8)
            return ProcessingResult(request_id=request.request_id, system="rule_based", domain="it_support")
    worker = Worker(settings, lambda: Blocking())
    try:
        with TestClient(create_app(settings)) as client, ThreadPoolExecutor() as pool:
            path, row = enqueue(client)
            future = pool.submit(worker.run_once)
            try:
                assert started.wait(5)
                time.sleep(2.3)
                assert worker.queue.recover_expired() == 0
            finally:
                release.set()
            assert future.result(timeout=5)
            assert job(client, path)["status"] == "succeeded"
    finally:
        worker.close()


def test_abrupt_worker_process_exit_preserves_and_recovers_job(runtime):
    settings, client, queue, clock = runtime
    path, row = enqueue(client)
    env = dict(os.environ)
    env.pop("OPENAI_API_KEY", None)
    url = settings.database_url
    env.update(ARM_DATABASE_URL=url.render_as_string(hide_password=False) if hasattr(url, 'render_as_string') else url,
               ARM_CREDENTIALS_JSON=json.dumps([{"token":"a"*40,"tenant_id":"firm-a","actor_id":"operator-a"}]),
               ARM_PROCESSOR="rule_based", ARM_DOMAIN_PATH=str(settings.domain_path),
               ARM_JOB_LEASE_SECONDS="2", ARM_JOB_TIMEOUT_SECONDS="10", ARM_JOB_MAX_ATTEMPTS="3",
               ARM_JOB_RETRY_SECONDS="1")
    result = subprocess.run([sys.executable, "-m", "tests.crash_worker"],
                            cwd=Path(__file__).resolve().parents[1], env=env,
                            capture_output=True, timeout=20,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert result.returncode == 17
    assert job(client, path)["status"] == "running"
    assert job(client, path)["attempts"] == 1
    assert queue.recover_expired() == 1
    clock[0] += timedelta(seconds=1)
    assert worker_run(settings, clock)
    assert job(client, path)["status"] == "succeeded"
    assert job(client, path)["attempts"] == 2
    assert client.get(path, headers=HEADERS).json()["status"] == "awaiting_review"


def test_enqueue_rolls_back_request_and_job_together(runtime, monkeypatch):
    settings, client, queue, clock = runtime
    created = client.post('/v1/requests', headers=HEADERS, json={
        'external_id':'atomic-enqueue', 'text':'Potreban pristup folderu.',
    }).json()
    path = '/v1/requests/' + created['id']
    def broken_audit(*args):
        raise RuntimeError('simulated-audit-outage')
    monkeypatch.setattr('arm_api.job_queue.write_audit', broken_audit)
    with pytest.raises(RuntimeError, match='simulated-audit-outage'):
        client.post(path + '/process', headers=HEADERS)
    assert client.get(path, headers=HEADERS).json()['status'] == 'received'
    with queue.engine.connect() as connection:
        assert connection.execute(select(jobs)).first() is None


def test_result_and_job_roll_back_together_on_audit_failure(runtime, monkeypatch):
    settings, client, queue, clock = runtime
    path, row = enqueue(client)
    claim = queue.claim('atomic-worker')
    def broken_audit(*args):
        raise RuntimeError('simulated-audit-outage')
    with monkeypatch.context() as patch:
        patch.setattr('arm_api.job_queue.write_audit', broken_audit)
        with pytest.raises(RuntimeError, match='simulated-audit-outage'):
            queue.finish(claim, result={'ok':True}, draft='Test')
    assert client.get(path, headers=HEADERS).json()['status'] == 'processing'
    assert job(client, path)['status'] == 'running'
    assert queue.finish(claim, result={'ok':True}, draft='Test')


@pytest.mark.parametrize('overrides', [
    {'job_max_attempts':0}, {'job_max_attempts':11}, {'job_lease_seconds':0},
    {'job_retry_seconds':0}, {'job_lease_seconds':61,'job_timeout_seconds':60},
])
def test_worker_limits_reject_unbounded_or_invalid_configuration(settings, overrides):
    with pytest.raises(ValueError):
        replace(settings, **overrides)
