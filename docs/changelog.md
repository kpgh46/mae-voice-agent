# Changelog

## 2026-05-11
- Project initialized with CLAUDE.md
- Created Python 3.11 venv, requirements.txt with pinned versions (fastapi, uvicorn, httpx, python-dotenv, websockets, pydantic-settings)
- Added .env.example, .gitignore, app/__init__.py
- Added app/config.py (Pydantic Settings reading from .env)
- Added app/main.py with GET /health → {"status": "ok"}
