PYTHON ?= python
COMPOSE ?= docker compose

.PHONY: up down migrate lint test-unit test-integration frontend-check e2e e2e-stage-2 e2e-stage-3 e2e-stage-4 e2e-stage-5 e2e-stage-6 demo-check check-stage-1 check-stage-2 check-stage-3 check-stage-4 check-stage-5 check-stage-6 check-stage-7 e2e-stage-7 check-stage-8 e2e-stage-8 check-stage-9 e2e-stage-9 check-stage-10 e2e-stage-10 test-coverage benchmark security-check

NPM ?= npm
PIP_AUDIT ?= $(PYTHON) -m pip_audit

up:
	$(COMPOSE) up --build -d --wait

down:
	$(COMPOSE) down

migrate:
	$(COMPOSE) run --build --rm migrate

lint:
	cd backend && $(PYTHON) -m ruff format --check
	cd backend && $(PYTHON) -m ruff check
	cd backend && $(PYTHON) -m app.export_openapi --check
	$(PYTHON) -m ruff check --config backend/pyproject.toml scripts
	$(PYTHON) -m ruff format --check --config backend/pyproject.toml scripts
	$(NPM) --prefix frontend run lint

test-unit:
	cd backend && $(PYTHON) -m pytest -q tests/unit

test-integration:
	$(PYTHON) scripts/check_stage1.py integration

test-coverage:
	$(PYTHON) scripts/check_stage1.py coverage

benchmark:
	$(PYTHON) scripts/check_stage1.py benchmark

security-check:
	$(PYTHON) scripts/scan_secrets.py
	$(NPM) --prefix frontend audit --audit-level=high
	$(PIP_AUDIT) --disable-pip --no-deps -r backend/requirements.lock

frontend-check:
	$(NPM) --prefix frontend run api:check
	$(NPM) --prefix frontend run typecheck
	$(NPM) --prefix frontend run test
	$(NPM) --prefix frontend run build

e2e:
	$(PYTHON) scripts/check_stage1.py browser

e2e-stage-2:
	$(PYTHON) scripts/check_stage1.py browser-stage-2

e2e-stage-3:
	$(PYTHON) scripts/check_stage1.py browser-stage-3

e2e-stage-4:
	$(PYTHON) scripts/check_stage1.py browser-stage-4

e2e-stage-5:
	$(PYTHON) scripts/check_stage1.py browser-stage-5

e2e-stage-6:
	$(PYTHON) scripts/check_stage1.py browser-stage-6

e2e-stage-7:
	$(PYTHON) scripts/check_stage1.py browser-stage-7

e2e-stage-8:
	$(PYTHON) scripts/check_stage1.py browser-stage-8

e2e-stage-9:
	$(PYTHON) scripts/check_stage1.py browser-stage-9

e2e-stage-10:
	$(PYTHON) scripts/check_stage1.py browser-stage-10

demo-check:
	$(PYTHON) scripts/check_stage1.py demo-check

check-stage-1: lint test-unit frontend-check test-integration e2e

check-stage-2: lint test-unit frontend-check test-integration e2e-stage-2

check-stage-3: lint test-unit frontend-check test-integration e2e-stage-3

check-stage-4: lint test-unit frontend-check test-integration e2e-stage-4
	$(COMPOSE) config --quiet
	$(COMPOSE) -f compose.test.yaml config --quiet

check-stage-5: lint test-unit frontend-check test-integration e2e-stage-5
	$(COMPOSE) config --quiet
	$(COMPOSE) -f compose.test.yaml config --quiet

check-stage-6: lint test-unit frontend-check test-integration e2e-stage-6
	$(COMPOSE) config --quiet
	$(COMPOSE) -f compose.test.yaml config --quiet

check-stage-7: lint test-unit frontend-check test-integration e2e-stage-7
	$(COMPOSE) config --quiet
	$(COMPOSE) -f compose.test.yaml config --quiet

check-stage-8: lint test-unit frontend-check test-integration e2e-stage-8
	$(COMPOSE) config --quiet
	$(COMPOSE) -f compose.test.yaml config --quiet

check-stage-9: lint test-unit frontend-check test-integration e2e-stage-9
	$(COMPOSE) config --quiet
	$(COMPOSE) -f compose.test.yaml config --quiet

check-stage-10: lint frontend-check security-check test-coverage benchmark e2e-stage-10
	$(COMPOSE) config --quiet
	$(COMPOSE) -f compose.test.yaml config --quiet
