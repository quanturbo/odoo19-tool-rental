COMPOSE ?= docker compose

.PHONY: up down logs test

.env:
	cp .env.example .env

up: .env
	$(COMPOSE) up -d --wait

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f --tail=200

test: .env
	$(COMPOSE) up -d --wait db
	$(COMPOSE) run --rm -T odoo bash /opt/tool_rental/run_tests.sh
