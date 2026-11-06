from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event

from fastapi.testclient import TestClient
import pytest

from reqproc.config import load_domain_config
from reqproc.llm.base import LLMResponse
from reqproc.models import IssueCode, ProcessingResult, ValidationIssue, ValidationResult
from reqproc.systems.agentic import AgenticProcessor
from arm_api.main import create_app
from arm_api.settings import Settings
from arm_api.worker import Worker

TOKEN_A = "a" * 40
TOKEN_B = "b" * 40
HEAD_A = {"X-API-Key": TOKEN_A}
HEAD_B = {"X-API-Key": TOKEN_B}
PAYLOAD = {
    "external_id": "message-001", "subject": "Pristup folderu",
    "text": "Potreban je pristup deljenom folderu za jednog korisnika.",
}


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as instance:
        yield instance


def receive(client, headers=HEAD_A):
    response = client.post("/v1/requests", json=PAYLOAD, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def run_once(settings, factory=None):
    worker = Worker(settings, factory, heartbeat=False)
    try:
        return worker.run_once()
    finally:
        worker.close()


def process(client, settings, path, factory=None):
    queued = client.post(path + "/process", headers=HEAD_A)
    assert queued.status_code == 202, queued.text
    assert queued.json()["status"] == "queued"
    assert run_once(settings, factory)
    return client.get(path, headers=HEAD_A)


def test_end_to_end_persistence_and_human_approval(settings):
    with TestClient(create_app(settings)) as client:
        row = receive(client)
        path = f"/v1/requests/{row['id']}"
        assert client.post(path + "/review", headers=HEAD_A, json={
            "decision": "approve", "expected_version": 1, "draft": "OK",
        }).status_code == 409
        processed = process(client, settings, path)
        assert processed.status_code == 200, processed.text
        result = processed.json()
        assert result["status"] == "awaiting_review"
        assert result["result"]["system"] == "rule_based"
        assert result["draft_kind"] == "template"
        assert result["result"]["trace"]["llm_calls"] == 0
        approved = client.post(path + "/review", headers=HEAD_A, json={
            "expected_version": result["version"], "decision": "approve",
            "draft": "Proverićemo prava pristupa pre izmene naloga.",
        })
        assert approved.status_code == 200, approved.text
        assert approved.json()["status"] == "approved"
        assert client.post(path + "/process", headers=HEAD_A).status_code == 409
        # No sending operation exists in this release.
        assert client.post(path + "/send", headers=HEAD_A).status_code == 404
    with TestClient(create_app(settings)) as restarted:
        saved = restarted.get(path, headers=HEAD_A).json()
        assert saved == approved.json()
        actions = restarted.get(path + "/audit", headers=HEAD_A).json()
        assert [entry["action"] for entry in actions] == [
            "received", "queued", "processing_started", "processed", "approved",
        ]
        assert actions[0]["actor_id"] == actions[1]["actor_id"] == actions[-1]["actor_id"] == "operator-a"


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}])
def test_access_requires_valid_credentials(client, headers):
    assert client.get("/v1/requests", headers=headers).status_code == 401
    assert client.post("/v1/requests", json=PAYLOAD, headers=headers).status_code == 401


@pytest.mark.parametrize("operation", ["get", "audit", "job", "process", "review"])
def test_other_tenant_cannot_access_request(client, operation):
    row = receive(client)
    path = f"/v1/requests/{row['id']}"
    if operation == "get":
        response = client.get(path, headers=HEAD_B)
    elif operation == "audit":
        response = client.get(path + "/audit", headers=HEAD_B)
    elif operation == "job":
        response = client.get(path + "/job", headers=HEAD_B)
    elif operation == "process":
        response = client.post(path + "/process", headers=HEAD_B)
    else:
        response = client.post(path + "/review", headers=HEAD_B, json={
            "expected_version": 1, "decision": "approve", "draft": "Forbidden",
        })
    assert response.status_code == 404
    assert client.get("/v1/requests", headers=HEAD_B).json() == []


def test_idempotency_and_tenant_scoping(client):
    first = receive(client)
    assert receive(client)["id"] == first["id"]
    assert len(client.get("/v1/requests", headers=HEAD_A).json()) == 1
    conflict = client.post("/v1/requests", headers=HEAD_A, json={**PAYLOAD, "text": "Different"})
    assert conflict.status_code == 409
    assert receive(client, HEAD_B)["id"] != first["id"]
    assert len(client.get(f"/v1/requests/{first['id']}/audit", headers=HEAD_A).json()) == 1


def test_oversized_subject_and_body_never_construct_processor(settings):
    calls = []
    def factory():
        calls.append(True)
        raise AssertionError("Must not construct provider")
    with TestClient(create_app(settings)) as client:
        response = client.post("/v1/requests", headers=HEAD_A, json={
            **PAYLOAD, "subject": "x" * 100, "text": "x" * 3999,
        })
        assert response.status_code == 413
        assert client.get("/v1/requests", headers=HEAD_A).json() == []
        assert not run_once(settings, factory)
        assert calls == []


@pytest.mark.parametrize("change", [{"text": " "}, {"external_id": " "}, {"tenant_id": "firm-b"}])
def test_invalid_input_rejected(client, change):
    assert client.post("/v1/requests", headers=HEAD_A, json={**PAYLOAD, **change}).status_code == 422


def test_stale_review_cannot_overwrite_new_draft(client, settings):
    row = receive(client)
    path = f"/v1/requests/{row['id']}"
    processed = process(client, settings, path).json()
    review = {"expected_version": processed["version"], "decision": "revise", "draft": "First edit"}
    edited = client.post(path + "/review", headers=HEAD_A, json=review)
    assert edited.status_code == 200
    assert edited.json()["status"] == "awaiting_review"
    assert client.post(path + "/review", headers=HEAD_A, json={
        **review, "decision": "approve", "draft": "Stale edit",
    }).status_code == 409
    assert client.get(path, headers=HEAD_A).json()["draft"] == "First edit"


def test_processing_exception_is_persisted_and_retryable(settings):
    class Broken:
        def process(self, request):
            raise RuntimeError("secret-do-not-expose")
    with TestClient(create_app(settings)) as client:
        row = receive(client)
        path = f"/v1/requests/{row['id']}"
        response = process(client, settings, path, lambda: Broken())
        assert response.status_code == 200
        assert response.json()["status"] == "failed"
        assert "secret-do-not-expose" not in response.text
        assert client.post(path + "/review", headers=HEAD_A, json={
            "expected_version": response.json()["version"], "decision": "approve", "draft": "OK",
        }).status_code == 409
    with TestClient(create_app(settings)) as client:
        assert process(client, settings, path).json()["status"] == "awaiting_review"


def test_provider_failure_cannot_be_approved(settings):
    class ProviderFailure:
        def process(self, request):
            return ProcessingResult(request_id=request.request_id, domain="it_support", system="agentic",
                validation=ValidationResult(issues=[ValidationIssue(code=IssueCode.API_FAILURE)]))
    with TestClient(create_app(settings)) as client:
        row = receive(client)
        response = process(client, settings, f"/v1/requests/{row['id']}", lambda: ProviderFailure())
        assert response.json()["status"] == "failed"
        assert response.json()["draft"] is None


def test_parallel_processing_claim_prevents_second_call(settings):
    started, release = Event(), Event()
    calls = []
    class Blocking:
        def process(self, request):
            calls.append(request.request_id)
            started.set()
            assert release.wait(10), "Test worker did not release"
            return ProcessingResult(request_id=request.request_id, system="agentic", domain="it_support")
    with TestClient(create_app(settings)) as client, ThreadPoolExecutor() as pool:
        row = receive(client)
        path = f"/v1/requests/{row['id']}/process"
        assert client.post(path, headers=HEAD_A).status_code == 202
        first = pool.submit(run_once, settings, lambda: Blocking())
        try:
            assert started.wait(5)
            assert not run_once(settings, lambda: Blocking())
            assert client.post(path, headers=HEAD_A).status_code == 202
        finally:
            release.set()
        assert first.result(timeout=5)
        assert client.get(path.removesuffix('/process'), headers=HEAD_A).json()["status"] == "awaiting_review"
        assert len(calls) == 1


def test_existing_agentic_core_through_api_with_fake_provider(settings):
    class FakeProvider:
        name, model = "test", "fake"
        def complete_structured(self, *, schema, **kwargs):
            values = {name: None for name in schema.model_fields}
            values.update(category="access_request", issue="pristup folderu", affected_users=1, evidence=[])
            return LLMResponse(parsed=schema.model_validate(values), provider=self.name, model=self.model)
        def complete_text(self, **kwargs):
            return LLMResponse(text="Potrebna je dodatna informacija.", provider=self.name, model=self.model)
    config = load_domain_config(settings.domain_path)
    ai_settings = replace(settings, processor="openai")
    with TestClient(create_app(ai_settings)) as client:
        row = receive(client)
        result = process(client, ai_settings, f"/v1/requests/{row['id']}",
                         lambda: AgenticProcessor(config, FakeProvider())).json()
        assert result["status"] == "awaiting_review"
        assert result["result"]["system"] == "agentic"
        assert result["result"]["trace"]["provider"] == "test"
        assert result["result"]["classification"]["category"] == "access_request"


@pytest.mark.parametrize("raw", ["{}", "broken", '[{"token":"short"}]'])
def test_environment_credentials_fail_closed(monkeypatch, raw):
    monkeypatch.setenv("ARM_CREDENTIALS_JSON", raw)
    with pytest.raises(ValueError):
        Settings.from_env()


def test_environment_parsing_does_not_echo_secrets(monkeypatch):
    monkeypatch.setenv("ARM_CREDENTIALS_JSON", '[{"token":"secret-never-echo"}]')
    with pytest.raises(ValueError) as error:
        Settings.from_env()
    assert "secret-never-echo" not in str(error.value)
