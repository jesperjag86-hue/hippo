# Policy pipeline (HIPPO). `make` (or `make help`) lists the commands.

# Docker: the web page on your machine
PORT ?= 8081
# Local dev API (8010 is HIRO's); must match frontend/vite.config.ts
API_DEV_PORT := 8020
# Local dev web page (5180 is HIRO's)
WEB_DEV_PORT := 5181
COMPOSE := docker compose -f deploy/docker/compose.yaml
# Python runs in backend/, with the project root (hyperparams.py) on its path
PY := cd backend && PYTHONPATH=$(CURDIR) uv run
# Horizon's mail handler project, for `make demo-mails`
MAILHANDLER_DIR ?= ../mailhandler

.DEFAULT_GOAL := help
.PHONY: help install up down restart build logs logs-api logs-web logs-runs ps open dev-runs \
        test test-py test-web dev-api dev-web run samples demo-mails clean clean-cache clean-runs

help: ## Show this list
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

# --- Docker (web page + API) ---------------------------------------------------

up: ## Build and start web + API + run service in the background -> http://localhost:8081 (PORT=... to change)
	PORT=$(PORT) $(COMPOSE) up --build -d --remove-orphans
	@echo "Open http://localhost:$(PORT)"

down: ## Stop and remove the containers
	$(COMPOSE) down

restart: down up ## Restart (rebuilds the images)

build: ## Build the images without starting them
	$(COMPOSE) build

logs: ## Follow the logs of all containers
	$(COMPOSE) logs -f

logs-api: ## Follow the pipeline API logs
	$(COMPOSE) logs -f hippo-pipeline

logs-web: ## Follow the web (nginx) logs
	$(COMPOSE) logs -f hippo-web

logs-runs: ## Follow the run service logs
	$(COMPOSE) logs -f hippo-runs

ps: ## Show the containers and their health
	$(COMPOSE) ps

open: ## Open the web page in the browser
	open http://localhost:$(PORT)

# --- Local development -----------------------------------------------------------

install: ## Install Python and front-end dependencies
	cd backend && uv sync
	cd frontend && npm ci

dev-api: ## Run the API locally on :8020 (keys from deploy/docker/.env)
	@echo ""
	@echo "  API:        http://localhost:$(API_DEV_PORT)"
	@echo "  Health:     http://localhost:$(API_DEV_PORT)/health"
	@echo "  API docs:   http://localhost:$(API_DEV_PORT)/docs"
	@echo "  Web page:   run 'make dev-web' in another terminal, then open http://localhost:$(WEB_DEV_PORT)"
	@echo ""
	cd backend && PYTHONPATH=$(CURDIR) uv run --env-file ../deploy/docker/.env python main.py --serve --port $(API_DEV_PORT)

dev-web: ## Run the web page with hot reload on :5181 (needs `make dev-api`)
	@echo ""
	@echo "  Web page:   http://localhost:$(WEB_DEV_PORT)   <- open this"
	@echo "  API calls:  /api/* -> http://localhost:$(API_DEV_PORT) (start it with 'make dev-api')"
	@echo ""
	cd frontend && npm run dev -- --port $(WEB_DEV_PORT) --strictPort

dev-runs: ## Run the run service locally on :8021 (reads with `make dev-api`; data in .runs-data/)
	$(PY) python -m runs

run: ## Run the pipeline on .data/ (CLI, writes .run/, uses .cache/)
	$(PY) python main.py $(ARGS)

samples: ## Create the sample policies + answer files in .data/
	$(PY) python -m dummy_data $(ARGS)

demo-mails: ## Write the demo mails (the policies behind HIRO's invoices) into the mail handler's data/demo_mails
	$(PY) python -m dummy_data --mails $(abspath $(MAILHANDLER_DIR))/data/demo_mails

# --- Tests --------------------------------------------------------------------------

test: test-py test-web ## Run all tests (no API calls, no credits)

test-py: ## Python tests
	$(PY) pytest -q

test-web: ## Front-end tests (Vitest)
	cd frontend && npm run test

# --- Cleaning -----------------------------------------------------------------------

clean: ## Stop containers, remove the built images and frontend/dist (keeps .cache/ and .run/)
	$(COMPOSE) down --rmi local
	rm -rf frontend/dist

clean-cache: ## Delete .cache/ (next run re-parses: LlamaParse credits + LLM calls)
	rm -rf backend/.cache

clean-runs: ## Delete all run folders in .run/
	rm -rf backend/.run
