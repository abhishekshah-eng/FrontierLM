# FrontierLM developer commands. Run `make help`.
SHELL := /bin/bash
VENV  := .venv
PY    := $(VENV)/bin/python
BIN   := $(VENV)/bin

.PHONY: help
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

# ---- Docker (whole stack) ----------------------------------------------------------------
.PHONY: up down logs ps
up: ## Build and start the full stack (web on :3000, API on :8000)
	docker compose up -d --build
down: ## Stop the stack (data volumes are kept)
	docker compose down
logs: ## Tail API and worker logs
	docker compose logs -f api worker-control worker-inference
ps: ## Show service status
	docker compose ps

# ---- Local development --------------------------------------------------------------------
.PHONY: infra setup migrate seed import-mmlu api worker web
infra: ## Start only Postgres, Redis and object storage
	docker compose up -d postgres redis objectstore
setup: ## Create the virtualenv and install backend + frontend dependencies
	python3 -m venv $(VENV) && $(BIN)/pip install -U pip && $(BIN)/pip install -e "backend[dev]"
	cd frontend && npm install
	@test -f .env || cp .env.example .env
migrate: ## Apply database migrations
	cd backend && ../$(BIN)/alembic upgrade head
seed: ## Seed prompts, Gemini models and inference configs
	cd backend && ../$(BIN)/frontierlm seed
import-mmlu: ## Import MMLU from Hugging Face
	cd backend && ../$(BIN)/frontierlm dataset import mmlu
api: ## Run the API with auto-reload
	cd backend && ../$(BIN)/frontierlm api --reload
worker: ## Run a worker consuming all queues
	cd backend && ../$(BIN)/frontierlm worker
web: ## Run the Vite dev server (http://localhost:5173)
	cd frontend && npm run dev

# ---- Quality --------------------------------------------------------------------------------
.PHONY: lint format test typecheck check
lint: ## Lint backend
	$(BIN)/ruff check backend
format: ## Format backend
	$(BIN)/ruff format backend
test: ## Run backend unit tests
	$(BIN)/pytest backend/tests
typecheck: ## Typecheck frontend
	cd frontend && npm run typecheck
check: lint test typecheck ## Everything CI runs
