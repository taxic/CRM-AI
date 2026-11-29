# Convenience targets. Everything here is plain docker compose underneath.
COMPOSE ?= docker compose

.PHONY: up up-ollama down logs ps test test-backend test-frontend pull-model models backup restore

up:            ## Start postgres, backend, frontend (uses an existing Ollama)
	$(COMPOSE) up -d --build

up-ollama:     ## Same, plus Ollama in a container
	$(COMPOSE) --profile ollama up -d --build

down:          ## Stop everything (data volumes are kept)
	$(COMPOSE) --profile ollama down

logs:
	$(COMPOSE) logs -f --tail=100

ps:
	$(COMPOSE) ps

test: test-backend test-frontend

test-backend:  ## Backend tests in the backend container, against a separate opsys_test database
	@$(COMPOSE) exec -T postgres sh -c 'createdb -U "$$POSTGRES_USER" opsys_test 2>/dev/null' || true
	$(COMPOSE) exec backend sh -c 'TEST_DATABASE_URL="$${DATABASE_URL%/*}/opsys_test" pytest -q'

test-frontend:
	cd frontend && npm ci && npm run typecheck && npm run lint && npm test

pull-model:    ## Explicitly install a model into the Ollama container: make pull-model MODEL=qwen3:8b
	@test -n "$(MODEL)" || (echo "Usage: make pull-model MODEL=<name>" && exit 1)
	$(COMPOSE) --profile ollama exec ollama ollama pull $(MODEL)

models:        ## Show Ollama status and configured models
	@curl -s http://127.0.0.1:$${BACKEND_PORT:-8000}/api/health/ollama | python3 -m json.tool

backup:        ## Dump the database to backups/opsys-<timestamp>.dump (pg_dump custom format)
	@mkdir -p backups
	$(COMPOSE) exec -T postgres sh -c 'pg_dump -U "$$POSTGRES_USER" -Fc "$$POSTGRES_DB"' > backups/opsys-$$(date +%Y%m%d-%H%M%S).dump
	@ls -lh backups | tail -n 1

restore:       ## Replace the database contents with a dump: make restore FILE=backups/<name>.dump
	@test -n "$(FILE)" || (echo "Usage: make restore FILE=backups/<name>.dump" && exit 1)
	@echo "This replaces all current data with $(FILE). Ctrl-C within 5s to abort." && sleep 5
	$(COMPOSE) exec -T postgres sh -c 'pg_restore -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" --clean --if-exists --no-owner' < $(FILE)
