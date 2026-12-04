# Contributing to Nipuna AI Backend

## Repository Structure
- `nipuna-backend/` — Primary FastAPI + LangGraph multi-tenant backend API & Celery workers
- `nipuna-desktop/` — Electron desktop bridge for local Tally Prime MCP integration
- `infrastructure/` — AWS CDK infrastructure stacks (VPC, ECS, RDS, ElastiCache, OpenSearch)
- `templates/clerk/` — Transactional Clerk email templates
- `graph.py`, `main.py`, `nodes/`, `tools/`, `evals/` — Standalone LangGraph evaluation harness

## Development Workflow
1. Create a feature branch from `main` (e.g. `feat/short-description` or `fix/short-description`).
2. Run the backend test suite before opening a PR:
   ```bash
   cd nipuna-backend
   .venv/bin/pytest -q
   ```
3. Keep database migrations in `nipuna-backend/alembic/versions/` and never modify applied migrations.
4. Do not commit `.env`, `.db`, `dist/`, or OS files (`.DS_Store`).
5. Desktop installers (`nipuna-desktop/dist/`) are published via **GitHub Releases**, not committed to git.
