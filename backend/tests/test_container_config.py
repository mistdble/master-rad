import pytest
from sqlalchemy.engine import make_url
from scripts.container_entrypoint import configure_environment


def test_container_secret_configuration_does_not_need_plaintext_url_in_docker_env(tmp_path,monkeypatch):
    password=tmp_path/'db'
    password.write_text('synthetic-container-password',encoding='utf-8')
    credentials=tmp_path/'credentials'
    credentials.write_text('[]',encoding='utf-8')
    for key,value in {'ARM_DB_PASSWORD_FILE':str(password),'ARM_DB_HOST':'db','ARM_DB_PORT':'5432',
                      'ARM_DB_NAME':'ai_request_manager','ARM_DB_USER':'arm_runtime',
                      'ARM_DATABASE_URL':'','ARM_CREDENTIALS_JSON':'',
                      'ARM_BOOTSTRAP_CREDENTIALS_FILE':str(credentials),'ARM_PROCESSOR':'rule_based'}.items():
        monkeypatch.setenv(key,value)
    monkeypatch.delenv('OPENAI_API_KEY_FILE',raising=False)
    configure_environment()
    import os
    url=make_url(os.environ['ARM_DATABASE_URL'])
    assert url.host=='db' and url.username=='arm_runtime'
    assert url.password=='synthetic-container-password'


def test_ai_container_cannot_start_without_explicit_ai_secret(tmp_path,monkeypatch):
    password=tmp_path/'db'
    password.write_text('synthetic-db-password',encoding='utf-8')
    for key,value in {'ARM_DB_PASSWORD_FILE':str(password),'ARM_DB_HOST':'db','ARM_DB_PORT':'5432',
                      'ARM_DB_NAME':'ai_request_manager','ARM_DB_USER':'arm_runtime','ARM_DATABASE_URL':'',
                      'ARM_PROCESSOR':'openai'}.items():
        monkeypatch.setenv(key,value)
    monkeypatch.delenv('ARM_BOOTSTRAP_CREDENTIALS_FILE',raising=False)
    monkeypatch.delenv('OPENAI_API_KEY_FILE',raising=False)
    with pytest.raises(SystemExit,match='requires the OpenAI secret'):
        configure_environment()
