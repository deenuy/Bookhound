# Bookhound. Run `make` to see the commands.
# Works with the make and bash that come with macOS (3.81 and 3.2). The longer steps are in infra/dev.sh.
SHELL := /bin/bash
.DEFAULT_GOAL := help
DEV := bash infra/dev.sh
CLI := uv run --project ai bookhound
export PATH := $(PATH):$(HOME)/.local/bin

# The ports are 3000, 4000 and 8000. Change them in .env, or for one run: make start WEB_PORT=3100 API_PORT=4100 AI_PORT=8100

.PHONY: help setup tools doctor install start clean-start audit audit-fix demo stop status db models verify components add index test eval-visual-ab standards version check app pack dmg mac-app mac-app-deploy mac-app-status mac-app-rollback mac-app-on-push runtime server server-start server-stop server-restart server-status server-test logs progress clean

# The Mac mini services are launchd agents, and the server-* commands control them with infra/ctl.sh.
# From another computer, REMOTE=user@host runs the same command over ssh, in REMOTE_DIR on that computer.
# Set BOOKHOUND_REMOTE in your shell to keep the host out of the command line. The repository never names a host.
REMOTE ?= $(BOOKHOUND_REMOTE)
REMOTE_DIR ?= bookhound
JSON_FLAG = $(if $(JSON),--json)
ifneq ($(REMOTE),)
SRV = ssh -o BatchMode=yes $(REMOTE) 'cd $(REMOTE_DIR) && bash infra/ctl.sh'
else
SRV = bash infra/ctl.sh
endif

help: ## Show this list
	@awk 'BEGIN {FS = ":.*## "} /^## / {printf "\n%s\n", substr($$0, 4)} /^[a-z-]+:.*## / {printf "  make %-19s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

## Run
start: doctor install .env ## Start everything and open it in the browser. Ctrl-C stops it
	@$(DEV) up

demo: doctor install .env ## The same with a sample library and no models. Separate database
	@$(DEV) demo

clean-start: ## Start from nothing: removes the build output and every package, installs them again and starts. Keeps .env, the database and your library
	@$(DEV) fresh
	@$(MAKE) clean start

stop: ## Stop what make start or demo left running in this terminal. Not the Mac mini services: see make server-stop
	@$(DEV) stop

status: install .env ## What is running here, and how far the library has got. Mac mini: make server-status
	@$(DEV) status

## Set up
setup: ## First time on this computer: tools, .env, database and packages. Safe to repeat
	@$(DEV) tools
	@$(MAKE) db install
	@printf '\nReady. Try the sample library with make demo.\nFor your own library: make models once, then make start.\n'

tools: ## Install missing tools with Homebrew, or apt on Ubuntu. What is there already is kept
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

verify: install .env ## Does it work? Reads sample documents into the demo database, searches them and asks a question. MODELS=1 also tries your models
	@$(DEV) verify

components: ## What setup installs, what you have, and the known CVEs of each part. Changes nothing
	@python3 infra/components.py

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

ifndef AB_RUN
AB_RUN := evals/visual_ab/runs/$(shell date +%Y-%m-%d-%H%M)
endif
AB_STEP = $(DEV) with-db uv run --project ai python evals/visual_ab
eval-visual-ab: install .env ## Compare typed answers with running text on the screen. Takes hours and needs the models. See evals/visual_ab/README.md
	@test -f evals/visual_ab/cases.yaml || { echo 'First copy evals/visual_ab/cases.example.yaml to cases.yaml and write your questions.'; exit 1; }
	cd evals/visual_ab && npm ci --no-audit --no-fund
	@$(AB_STEP)/run.py $(AB_RUN)
	node evals/visual_ab/shots.mjs $(AB_RUN)
	@$(AB_STEP)/judge.py $(AB_RUN)
	@$(AB_STEP)/report.py $(AB_RUN) evals/visual_ab/report
	@echo 'Now rate twelve pairs yourself: uv run --project ai python evals/visual_ab/review.py evals/visual_ab/report'

standards: ## Safety hook, one version everywhere, links and writing rules
	@python3 .claude/hooks/test_guard.py
	@node infra/release.mjs check

check: standards test ## Everything above, the production build and type checks, as in CI
	bash infra/test_ctl.sh quick
	npm run build
	npm run typecheck

## Security
audit: ## Known vulnerabilities in the Node and Python packages. Changes nothing
	@python3 infra/audit.py

audit-fix: ## Update the packages that have one. FORCE=1 updates every package to the newest version that package.json and pyproject.toml allow
	@$(DEV) audit_fix $(FORCE)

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

mac-app: desktop/node_modules/.package-lock.json ## Build and test the light app, which shows a library kept on another computer
	cd desktop && npm run light && npm test

mac-app-deploy: mac-app ## Rebuild that app and put it over the one in Applications. The first time, add SERVER=https://address-of-the-library
	@bash desktop/scripts/install.sh $(SERVER)

mac-app-on-push: ## Do that by itself before each push that changes the app. OFF=1 turns it off
	@$(if $(OFF),git config --unset core.hooksPath && echo "Off.",git config core.hooksPath .githooks && echo "On. A push that changes desktop/ now rebuilds and installs the app first.")

mac-app-status: ## Which build is installed
	@bash desktop/scripts/install.sh status

mac-app-rollback: ## Go back to the build before this one
	@bash desktop/scripts/install.sh rollback

runtime: desktop/node_modules/.package-lock.json
	@$(DEV) runtime

## Other
version: ## Raise the version everywhere: make version V=0.4.0
	@node infra/release.mjs "$(V)"

server: ## Install as background services on a Mac mini, published on your tailnet. Run once, in a terminal on the Mac
	@$(DEV) server

## Mac mini services (launchd). make server installs them. These start, stop and check them
server-start: ## Start them in order, each checked before the next. SERVICE=api for one. Safe to repeat
	@$(SRV) start $(SERVICE)

server-stop: ## Stop them, and keep them stopped after a restart of the Mac. Postgres is left running
	@$(SRV) stop $(SERVICE)

server-restart: ## Restart them one at a time. SERVICE=ai for one
	@$(SRV) restart $(SERVICE)

server-status: ## Health of each part, with exit codes 0 fine, 1 degraded, 2 down, 3 stopped. JSON=1 for machines
	@$(SRV) status $(SERVICE) $(JSON_FLAG)

progress: ## How far the library has got, what failed and how long the rest takes. ASK="when will it finish?" asks your local model
	@$(CLI) progress $(if $(ASK),--ask "$$ASK",)

logs: ## Follow one request, document or question through the logs: make logs ARGS="--request abc123"
	@$(CLI) logs $(ARGS)

server-test: ## Test the start, stop and restart cycle with throwaway launch agents. Mac only, touches no service
	@bash infra/test_ctl.sh full

clean: ## Remove build output and logs. Keeps packages, .env, the database and your library
	rm -rf web/.next web/public/pdfjs web/tsconfig.tsbuildinfo desktop/runtime desktop/dist .dev/logs ai/.pytest_cache
