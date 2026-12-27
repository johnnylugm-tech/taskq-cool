# Project targets. verify-system is the NFR-12 end-to-end check (SAD section 1.1).
PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
SRC := 03-development/src

.PHONY: verify-system

# One shell with -e: any failing step fails the target. The database is a
# temporary SQLite file, so the round trip never touches real data.
verify-system:
	@set -e; \
	tmp=$$(mktemp -d); server=; \
	trap 'if [ -n "$$server" ]; then kill $$server; wait $$server; fi; rm -rf "$$tmp"' EXIT; \
	db="sqlite:///$$tmp/verify.db"; \
	TASKQ_DB_URL="$$db" $(PYTHON) -m alembic upgrade head; \
	$(PYTHON) -m pytest 03-development/tests -q -p no:cacheprovider; \
	port=$$($(PYTHON) -c "import socket; s = socket.socket(); s.bind(('127.0.0.1', 0)); print(s.getsockname()[1])"); \
	export TASKQ_DB_URL="$$db" PYTHONPATH="$(SRC)$${PYTHONPATH:+:$$PYTHONPATH}"; \
	$(PYTHON) -m uvicorn taskq_api.app:app --host 127.0.0.1 --port $$port & server=$$!; \
	$(PYTHON) 05-verification/smoke.py "http://127.0.0.1:$$port" /healthz /readyz; \
	kill $$server; wait $$server || test $$? -eq 143; server=; \
	$(PYTHON) -m alembic downgrade base; \
	$(PYTHON) -m alembic upgrade head; \
	echo "verify-system: PASS"
