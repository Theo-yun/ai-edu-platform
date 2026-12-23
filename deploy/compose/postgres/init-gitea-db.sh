#!/bin/sh
# PostgreSQL 首次初始化数据卷时调用。
# 变量为空时跳过，兼容从旧版 .env 升级、仍让 Gitea 与 AI_EDU 共用原库的部署。
if [ -n "${GITEA_DB_NAME:-}" ] && [ -n "${GITEA_DB_USER:-}" ] && [ -n "${GITEA_DB_PASSWORD:-}" ]; then
  echo "[init] creating isolated Gitea database ${GITEA_DB_NAME} for role ${GITEA_DB_USER}"
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
    --set=gitea_db="$GITEA_DB_NAME" \
    --set=gitea_user="$GITEA_DB_USER" \
    --set=gitea_pass="$GITEA_DB_PASSWORD" <<'EOSQL'
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'gitea_user', :'gitea_pass')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'gitea_user') \gexec
SELECT format('CREATE DATABASE %I OWNER %I', :'gitea_db', :'gitea_user')
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'gitea_db') \gexec
SELECT format('GRANT ALL PRIVILEGES ON DATABASE %I TO %I', :'gitea_db', :'gitea_user') \gexec
EOSQL
else
  echo "[init] GITEA_DB_* is empty; keeping legacy shared database mode"
fi
