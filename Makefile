# Bookhound. Run `make` to see the commands.
# Works with the make and bash that come with macOS (3.81 and 3.2). The longer steps are in infra/dev.sh.
SHELL := /bin/bash
.DEFAULT_GOAL := help
DEV := bash infra/dev.sh
CLI := uv run --project ai bookhound

# The ports are 3000, 4000 and 8000. Change them in .env, or for one run: make start WEB_PORT=3100 API_PORT=4100 AI_PORT=8100

.PHONY: help tools doctor install start demo stop status db models add index test standards version check app pack dmg runtime server clean

help: ## Show this list
	@awk 'BEGIN {FS = ":.*## "} /^## / {printf "\n%s\n", substr($$0, 4)} /^[a-z-]+:.*## / {printf "  make %-9s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

## Run
start: doctor install .env ## Start everything and open it in the browser. Ctrl-C stops it
	@$(DEV) up

demo: doctor install .env ## The same with a sample library and no models. Separate database
	@$(DEV) demo

stop: ## Stop whatever start or demo left running. Postgres is left alone
	@$(DEV) stop

status: install .env ## What is running, and how far the library has got
	@$(DEV) status

## Set up
tools: ## Install missing tools with Homebrew. What is there already is kept
	@$(DEV) tools

doctor: ## Check that the tools are there
	@$(DEV) doctor

install: node_modules/.package-lock.json ai/.venv/.synced ## Install Node and Python packages

node_modules/.package-lock.json: package-lock.json package.json api/package.json web/package.json
	npm ci --no-audit --no-fund
	@touch $@

ai/.venv/.synced: ai/uv.lock ai/pyproject.toml
	cd ai && uv sync --frozen --extra dev
	@touch $@

.env: | .env.example
	@$(DEV) env

## Library
db: doctor .env ## Add the bookhound role and database to the Postgres already on this Mac
	@$(DEV) db

models: .env ## Download the models named in .env (several GB)
	@$(DEV) models

add: install .env ## Watch a folder: make add FOLDER="/path/to/books"
	@test -n "$$FOLDER" || { echo 'Say which folder: make add FOLDER="/path/to/books"'; exit 1; }
	@$(DEV) with-db $(CLI) add-folder "$$FOLDER"

index: install .env ## Build the vector index, once, after the first bulk load
	@$(DEV) with-db $(CLI) build-search-index

## Check
test: doctor install .env ## Python and api tests. Needs the database, no models
	@$(DEV) test

standards: ## Safety hook, one version everywhere, links and writing rules
	@python3 .claude/hooks/test_guard.py
	@node infra/release.mjs check

check: standards test ## Everything above, the production build and type checks, as in CI
	npm run build
	npm run typecheck

## Mac app
app: runtime ## Build what changed, then run the desktop app
	cd desktop && npm start

pack: runtime ## Make desktop/dist/mac-arm64/Bookhound.app for this computer
	cd desktop && npm run pack

dmg: runtime ## Make an installer. Signing needs an Apple Developer account
	cd desktop && npm run dist

desktop/node_modules/.package-lock.json: desktop/package-lock.json desktop/package.json
	cd desktop && npm ci --no-audit --no-fund
	@touch $@

runtime: desktop/node_modules/.package-lock.json
	@$(DEV) runtime

## Other
version: ## Raise the version everywhere: make version V=0.4.0
	@node infra/release.mjs "$(V)"

server: ## Install as background services on a Mac mini, published on your tailnet
	@$(DEV) server

clean: ## Remove build output and logs. Keeps packages, .env, the database and your library
	rm -rf web/.next web/public/pdfjs web/tsconfig.tsbuildinfo desktop/runtime desktop/dist .dev/logs ai/.pytest_cache
