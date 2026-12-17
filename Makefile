.PHONY: help up down migrate preflight preflight-strict fallback-rate check-docker-strict dev-host logs test test-docker lint fmt typecheck typecheck-docker check check-docker smoke trace clean cluster-up cluster-down shop-forward probe-route probe-check flags soak

# Every cluster target names its context explicitly. Starting Docker Desktop silently
# repoints kubectl's current context to docker-desktop, so a bare kubectl here would
# hit a different cluster -- which is how the demo once got installed onto
# docker-desktop (BUILD_LOG 2026-10-27).
KUBE_CONTEXT := k3d-sentinel

help:
	@echo "make up        start Postgres + Jaeger + API, then run migrations"
	@echo "make logs      follow the API logs"
	@echo "make smoke     POST one alert and print the response"
	@echo "make preflight verify the configured models actually exist"
	@echo "make preflight-strict   same, but a check that could not run FAILS (use in CI)"
	@echo "make fallback-rate     share of answers in the last 24h served by the fallback model"
	@echo "make trace     open the Jaeger UI"
	@echo "make test      run the test suite (starts its own Postgres container)"
	@echo "make check-docker  lint + typecheck + tests, all in the container"
	@echo "make check     same, host-native (needs a host that can load native DLLs)"
	@echo "make down           stop containers"
	@echo "make cluster-up     k3d + OpenTelemetry demo (M1)"
	@echo "make cluster-down   delete the k3d cluster"
	@echo "make shop-forward   port-forward the demo store to :8080"
	@echo "make probe-route    apply the oracle's ingress + self-check canary"
	@echo "make probe-check    verify the oracle's route without the API server"
	@echo "make flags          read flagd flag state (read-only; the fault ground truth)"
	@echo "make soak           quiet-baseline gate: 35 min, must be SUCCESSFUL every tick"

up:
	docker compose up -d --wait
	$(MAKE) migrate
	@echo ""
	@echo "ready. API on :8000. 'make smoke' to send an alert, 'make trace' for traces."

down:
	docker compose down

# Runs inside the container so it works regardless of what the host can load.
migrate:
	docker compose run --rm --no-deps app python -m sentinel.migrate

# Ask each provider whether the configured model actually exists. A dead primary is
# invisible at runtime -- the fallback answers and you still get 200 OK.
preflight:
	docker compose run --rm --no-deps app python -m sentinel.preflight

# Same check, but a model that could not be checked (no API key, Ollama down) is a failure.
# Plain `make preflight` exits 0 on SKIP, which is right for a developer without a key and
# wrong for CI: a clean checkout with no credentials would pass having verified nothing.
preflight-strict:
	docker compose run --rm --no-deps app python -m sentinel.preflight --strict

# A dead primary is invisible from outside -- the fallback answers and the request still
# returns 200. This is the number that makes it visible: if it is not near zero, the primary
# is down or flapping.
fallback-rate:
	@docker compose exec -T postgres psql -U sentinel -d sentinel -c "select count(*) filter (where outcome = 'ok') as answered, count(*) filter (where outcome = 'ok' and fallback_used) as via_fallback, round(100.0 * count(*) filter (where outcome = 'ok' and fallback_used) / nullif(count(*) filter (where outcome = 'ok'), 0), 1) as fallback_pct from investigations where created_at > now() - interval '24 hours'"

# The API already runs as a compose service with --reload and ./src mounted, so `make up`
# is normally all you need. This target is for running it directly on the host instead.
dev-host:
	uv run uvicorn sentinel.api:app --reload --port 8000

logs:
	docker compose logs -f app

# The M0 gate, in one command: send an alert, get a hypothesis and a cost back.
smoke:
	@curl -sS -X POST http://localhost:8000/alerts \
		-H 'content-type: application/json' \
		-d '{"source":"prometheus","service":"checkout","severity":"critical","summary":"p99 latency above 2s for 5 minutes"}' \
		| python -m json.tool

trace:
	@echo "http://localhost:16686  -> service 'sentinel' -> Find Traces"

# Runs on the host, starting its own throwaway Postgres via testcontainers.
test:
	uv run pytest -q

# Runs inside the app container against the compose Postgres -- but a separate database,
# sentinel_test, created on demand. The suite truncates tables, and it used to do that to the
# database the running app uses. Use this when the host
# cannot load native extension DLLs (Windows Application Control blocks tiktoken, which
# LiteLLM imports on load). Needs `make up` first.
#
# The first line starts Postgres: without it the --no-deps run below finds none and every
# test fails at fixture setup, which reads as six broken tests rather than "the stack is down".
# (These are Makefile comments, not recipe lines. A recipe line "@# ..." is run as a command,
# which fails outright where make has no shell -- Windows -- and "worked" only where it does.)
test-docker:
	docker compose up -d --wait postgres
	docker compose run --rm --no-deps \
		-e SENTINEL_TEST_DATABASE_URL=postgresql://sentinel:sentinel@postgres:5432/sentinel_test \
		-e SENTINEL_TRACES_ENABLED=false \
		app pytest -q

lint:
	uv run ruff check src tests chaos
	uv run ruff format --check src tests chaos

fmt:
	uv run ruff format src tests chaos
	uv run ruff check --fix src tests chaos

typecheck:
	uv run mypy --strict src chaos

typecheck-docker:
	docker compose run --rm --no-deps app mypy --strict src chaos

# Host-native. Works on Linux/CI and on Windows machines without Application Control.
check: lint typecheck test

# Everything that can run in the container runs there. Use this on Windows hosts where
# Application Control blocks unsigned native DLLs (it blocks both tiktoken, which LiteLLM
# imports, and the mypy binary itself). Same checks, same results.
check-docker: lint typecheck-docker preflight test-docker

# What CI runs: check-docker with the strict preflight, so a run that verified nothing is red.
check-docker-strict: lint typecheck-docker preflight-strict test-docker

clean:
	docker compose down -v
	rm -rf .pytest_cache .ruff_cache .mypy_cache

# M1: the shop Sentinel will operate. Pin and flags are in chaos/README.md.
cluster-up:
	powershell -NoProfile -File chaos/up.ps1

cluster-down:
	powershell -NoProfile -File chaos/down.ps1

shop-forward:
	kubectl --context $(KUBE_CONTEXT) --namespace otel-demo port-forward svc/frontend-proxy 8080:8080

# The recovery oracle's route. Separate from cluster-up because the host port lives in
# chaos/k3d.yaml (cluster create time) while the routes are ordinary objects.
probe-route:
	kubectl --context $(KUBE_CONTEXT) apply -f chaos/probe-ingress.yaml
	kubectl --context $(KUBE_CONTEXT) apply -f chaos/probe-canary.yaml
	kubectl --context $(KUBE_CONTEXT) -n sentinel-probe rollout status deploy/probe-canary --timeout=180s

# Proves the probe can reach BOTH targets without the API server. The canary must answer
# even when the demo does not -- that is what tells Failed from Inconclusive (D-026).
probe-check:
	python chaos/probe_check.py

# Read-only. flagd-ui is intentionally not installed (chaos/values-m1.yaml), so there is
# no web UI and no unauthenticated writer to the fault ground truth. This goes through
# the API server, which is fine for a human diagnostic and NOT fine for the oracle.
flags:
	python chaos/flags.py

# The quiet-baseline gate (docs/PLAN.md M1). Exit 0 only if all SEVEN watched
# signals are quiet -- not just the oracle verdict, which is all this comment used
# to claim (SEN-1 widened the gate, SEN-3 added flag state). Six are checked on
# every tick; flag state is read ONCE, at tick 0, so the seventh certifies
# "nothing was injected at the start".
#
# It does NOT abort when flag state is bad. It prints the warning at tick 0 and
# samples anyway, so the summary can report every failing signal instead of
# hiding a 503 behind a flag already known to be set. Ctrl-C is yours to press.
# (An earlier version of this comment claimed it "refuses to sample". It does
# not, and never did -- caught by SEN-3's explainer pass.)
# Do not set an SLO threshold or measure a recovery deadline until this passes:
# a single green probe-check shows one moment, not a quiet rig.
soak:
	python chaos/soak.py --out soak-rows.json

