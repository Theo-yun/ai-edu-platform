# 优先 python；部分 WSL / Ubuntu 只提供 python3，自动回退
PYTHON ?= $(shell command -v python 2>/dev/null || command -v python3 2>/dev/null || echo python)
export PYTHONPATH := .
export PYTHONUTF8 := 1

.PHONY: help install check test backup-scripts-test replay seed seed-users docker-seed-users run grader-selftest blog-lint

help:
	@echo "make check           编译检查 + 代码规范检查"
	@echo "make test            运行全部单元测试"
	@echo "make backup-scripts-test 备份加密/恢复/演练脚本回归（需 bash）"
	@echo "make replay          重放派生信号并校验一致性"
	@echo "make seed            写入演示数据（身份、事件、考试题）"
	@echo "make seed-users      初始化门户用户与角色（本机 SQLite；可用 AI_EDU_*_PASSWORD 环境变量或 SEED_USERS_ARGS 传口令）"
	@echo "make docker-seed-users 在运行中的 Compose 栈内初始化用户（写入 PostgreSQL，读取 deploy/compose/.env）"
	@echo "make run             启动 AI_EDU HTTP 服务（SQLite）"
	@echo "make grader-selftest 自动测评判定一致性自测（PASS/FAIL/UNDETERMINED）"

install:
	$(PYTHON) -m pip install -q -r requirements-dev.txt

check:
	$(PYTHON) -m compileall -q packages tests scripts services
	$(PYTHON) -m ruff check packages tests scripts services
	@if command -v node >/dev/null 2>&1; then node tests/frontend_core_test.js; else echo "node not found; skipped frontend core test"; fi

test:
	$(PYTHON) -m pytest

backup-scripts-test:
	bash tests/backup_crypto_test.sh

replay:
	$(PYTHON) -m packages.ai_edu.replay

seed:
	$(PYTHON) scripts/seed_demo.py

seed-users:
	$(PYTHON) scripts/seed_users.py \
		$(if $(AI_EDU_ADMIN_USERNAME),--admin-username "$(AI_EDU_ADMIN_USERNAME)",) \
		$(if $(AI_EDU_ADMIN_PASSWORD),--admin-password "$(AI_EDU_ADMIN_PASSWORD)",) \
		$(if $(AI_EDU_TEACHER_USERNAME),--teacher-username "$(AI_EDU_TEACHER_USERNAME)",) \
		$(if $(AI_EDU_TEACHER_PASSWORD),--teacher-password "$(AI_EDU_TEACHER_PASSWORD)",) \
		$(if $(AI_EDU_STUDENT_PASSWORD),--student-password "$(AI_EDU_STUDENT_PASSWORD)",) \
		$(SEED_USERS_ARGS)

docker-seed-users:
	@cd deploy/compose && if [ -f .env ]; then set -a; . ./.env; set +a; fi; \
	docker compose exec -T ai-edu python scripts/seed_users.py \
		--admin-password "$${AI_EDU_ADMIN_PASSWORD:-}" \
		--teacher-password "$${AI_EDU_TEACHER_PASSWORD:-}" \
		--student-password "$${AI_EDU_STUDENT_PASSWORD:-}"

run:
	$(PYTHON) -m packages.ai_edu

grader-selftest:
	$(PYTHON) scripts/grader_selftest.py
