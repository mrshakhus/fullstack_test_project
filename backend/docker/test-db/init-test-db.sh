#!/usr/bin/env bash

# Образ PostgreSQL может source-ить этот файл: настройки shell ограничены subshell.
(
    set -euo pipefail

    : "${TEST_POSTGRES_HOST:?Set TEST_POSTGRES_HOST}"
    : "${TEST_POSTGRES_PORT:?Set TEST_POSTGRES_PORT}"
    : "${TEST_POSTGRES_USER:?Set TEST_POSTGRES_USER}"
    : "${TEST_POSTGRES_PASSWORD:?Set TEST_POSTGRES_PASSWORD}"
    : "${TEST_POSTGRES_DB:?Set TEST_POSTGRES_DB}"
    : "${POSTGRES_PASSWORD:?Set the test administrator password}"

    if [[ ! -f /.dockerenv || "${PGDATA:-}" != /var/lib/postgresql/data ]]; then
        printf '%s\n' 'Run this initializer only inside the test PostgreSQL container.' >&2
        exit 1
    fi

    if [[ "$TEST_POSTGRES_PASSWORD" == "$POSTGRES_PASSWORD" ]]; then
        printf '%s\n' 'Test role and administrator passwords must differ.' >&2
        exit 1
    fi

    # Только локальный socket контейнера; секреты поступают в psql через окружение.
    psql -X --host /var/run/postgresql --port 5432 --username postgres \
        --dbname postgres --set ON_ERROR_STOP=1 <<'SQL'
\getenv test_user TEST_POSTGRES_USER
\getenv test_password TEST_POSTGRES_PASSWORD
\getenv test_db TEST_POSTGRES_DB

CREATE ROLE :"test_user" LOGIN PASSWORD :'test_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE DATABASE :"test_db" OWNER :"test_user";
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
REVOKE CONNECT ON DATABASE template1 FROM PUBLIC;
REVOKE ALL ON DATABASE :"test_db" FROM PUBLIC;
SQL
)
