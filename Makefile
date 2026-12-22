.PHONY: install up down db lint format typecheck test migrate revision run seed frontend

install:  ## cria o ambiente virtual e instala as dependências
	python3 -m venv .venv && .venv/bin/pip install -e ".[dev]" && .venv/bin/pre-commit install

up:  ## sobe API + Postgres no Docker
	docker compose up --build -d

down:
	docker compose down

db:  ## sobe só o Postgres (para rodar a API/testes localmente)
	docker compose up -d db

lint:
	.venv/bin/ruff check . && .venv/bin/ruff format --check .

format:
	.venv/bin/ruff check --fix . && .venv/bin/ruff format .

typecheck:
	.venv/bin/mypy app

test:
	.venv/bin/pytest --cov

migrate:
	.venv/bin/alembic upgrade head

revision:  ## uso: make revision m="descrição"
	.venv/bin/alembic revision --autogenerate -m "$(m)"

run:
	.venv/bin/uvicorn app.main:app --reload

seed:  ## cria o usuário demo (demo@fintrack.dev / demo1234) com 6 meses de dados fictícios
	.venv/bin/python -m app.scripts.seed

frontend:  ## interface Streamlit apontando para a API local
	cd frontend && python3 -m venv .venv && .venv/bin/pip install -q -r requirements-dev.txt && FINTRACK_API_URL=http://localhost:8000 FINTRACK_APP_URL=http://localhost:8501 .venv/bin/streamlit run app.py
