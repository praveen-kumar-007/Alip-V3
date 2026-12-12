# ALIP v3. `make help` lists the targets. Docker targets need Docker; the dev-* targets do not.
COMPOSE = docker compose
PROD    = docker compose -f docker-compose.yml -f docker-compose.prod.yml
PY      = backend/.venv/Scripts/python.exe
ifeq ($(wildcard $(PY)),)
PY      = backend/.venv/bin/python
endif

.PHONY: help up down logs migrate admin test lint typecheck check frontend-check dev-setup dev-server backup restore-test verify prod-up openapi

help:
	@echo "up / down / logs      start, stop, follow the docker stack"
	@echo "migrate / admin       apply migrations / create the first administrator (reads .env)"
	@echo "test / lint / typecheck / check     backend tests (real PostgreSQL), ruff, mypy, all three"
	@echo "frontend-check        lint, typecheck, unit tests and build of the React app"
	@echo "dev-setup / dev-server   run WITHOUT Docker: venv + embedded PostgreSQL + synthetic demo case"
	@echo "backup / restore-test    encrypted backup; restore it into a scratch database and compare"
	@echo "verify                re-hash stored originals and recompute the audit chain"

up:
	$(COMPOSE) up -d --build
	$(COMPOSE) ps
down:
	$(COMPOSE) down
logs:
	$(COMPOSE) logs -f --tail=200
migrate:
	$(COMPOSE) run --rm migrate
admin:
	$(COMPOSE) run --rm api python -m app.cli create-admin
prod-up:
	$(PROD) up -d --build
verify:
	$(COMPOSE) exec api python -m app.cli verify-files
	$(COMPOSE) exec api python -m app.cli verify-audit
backup:
	sh deploy/backup.sh
restore-test:
	sh deploy/restore_test.sh

dev-setup:
	cd backend && python -m venv .venv && $(abspath $(PY)) -m pip install -e ".[dev]"
dev-server:
	cd backend && $(abspath $(PY)) scripts/devserver.py
test:
	cd backend && $(abspath $(PY)) -m pytest
lint:
	cd backend && $(abspath $(PY)) -m ruff check app tests scripts
typecheck:
	cd backend && $(abspath $(PY)) -m mypy app
check: lint typecheck test
openapi:
	cd backend && $(abspath $(PY)) -m app.cli openapi ../docs/api/openapi.json
frontend-check:
	cd frontend && npm ci && npm run lint && npm run typecheck && npm test && npm run build
