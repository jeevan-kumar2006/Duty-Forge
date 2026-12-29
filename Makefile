SHELL := /bin/bash
.PHONY: up down logs migrate seed demo-reset test test-engine test-backend lint build clean

up:
	docker compose -f infra/docker-compose.yml up -d --build

down:
	docker compose -f infra/docker-compose.yml down

logs:
	docker compose -f infra/docker-compose.yml logs -f

migrate:
	cd backend && alembic upgrade head

seed:
	python -m seed.generator --apply

demo-reset:
	python -m seed.generator --reset --apply

test-engine:
	pytest engine/tests -q

test-backend:
	pytest backend/tests -q

test: test-engine test-backend

lint:
	lint-imports --config .importlinter
	cd frontend && npx tsc --noEmit

build:
	cd frontend && npm run build

clean:
	find . -type d -name __pycache__ -exec rm -rf {} +
