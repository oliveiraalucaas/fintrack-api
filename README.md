# FinTrack API

API de finanças pessoais em **Python + FastAPI**: importe extratos bancários (CSV/OFX), categorize gastos automaticamente e acompanhe relatórios e metas de orçamento.

> 🚧 Em desenvolvimento, uma fase por vez. Veja o [roadmap](#roadmap).

## Stack

FastAPI · SQLAlchemy 2 · Alembic · PostgreSQL · Pydantic · Pandas · pytest · Docker · GitHub Actions

## Como rodar

### Com Docker (API + banco)

```bash
docker compose up --build
```

A API sobe em http://localhost:8000. A documentação interativa (Swagger) fica em http://localhost:8000/docs.

### Localmente (para desenvolver)

Requer Python 3.12+ e Docker (para o Postgres).

```bash
make install      # cria .venv e instala dependências + hooks do pre-commit
cp .env.example .env
make db           # sobe só o Postgres (porta 5434)
make migrate      # aplica as migrações
make run          # API com reload em http://localhost:8000
```

### Qualidade

```bash
make lint         # ruff
make typecheck    # mypy (modo strict)
make test         # pytest + cobertura
```

## Roadmap

- [x] **Fase 0:** fundação (estrutura, Docker, Alembic, CI)
- [x] **Fase 1:** autenticação com JWT
- [x] **Fase 2:** contas e transações (CRUD)
- [x] **Fase 3:** importação de extratos CSV/OFX
- [x] **Fase 4:** categorização automática
- [ ] **Fase 5:** relatórios e metas de orçamento
- [ ] **Fase 6:** deploy e documentação final

## Licença

[MIT](LICENSE)
