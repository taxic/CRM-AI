# Convenience targets. Everything here is plain docker compose underneath.
COMPOSE ?= docker compose

.PHONY: up up-ollama down logs ps test test-backend test-frontend pull-model models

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

test-backend:  ## Backend tests inside the backend container, against the running Postgres
	$(COMPOSE) exec backend sh -c 'TEST_DATABASE_URL="$$DATABASE_URL" pytest -q'

test-frontend:
	cd frontend && npm ci && npm run typecheck && npm run lint && npm test

pull-model:    ## Explicitly install a model into the Ollama container: make pull-model MODEL=qwen3:8b
	@test -n "$(MODEL)" || (echo "Usage: make pull-model MODEL=<name>" && exit 1)
	$(COMPOSE) --profile ollama exec ollama ollama pull $(MODEL)

models:        ## Show Ollama status and configured models
	@curl -s http://127.0.0.1:$${BACKEND_PORT:-8000}/api/health/ollama | python3 -m json.tool
