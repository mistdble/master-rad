#!/bin/bash
set -euo pipefail
psql --username "$POSTGRES_USER" --dbname postgres --set=ON_ERROR_STOP=1 \
  --set=migrator_password="$(cat /run/secrets/migrator_password)" \
  --set=runtime_password="$(cat /run/secrets/runtime_password)" <<'SQL'
CREATE ROLE arm_migrator LOGIN PASSWORD :'migrator_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE ROLE arm_runtime LOGIN PASSWORD :'runtime_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE DATABASE ai_request_manager OWNER arm_migrator;
REVOKE ALL ON DATABASE ai_request_manager FROM PUBLIC;
GRANT CONNECT ON DATABASE ai_request_manager TO arm_runtime;
SQL
