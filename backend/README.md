# Backend

FastAPI + SQLite backend for the 长春润美居装饰 content workbench. It handles canonical brand context, material sync, Markdown search, AI generation, quality checks, and the finished-copy library.

## Setup

From the project root:

```powershell
python -m pip install -r backend/requirements.txt
copy .env.example .env
```

Fill `.env` with your OpenAI-compatible relay settings and local Obsidian vault path.

## Run

```powershell
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Health check:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
```

## Test

```powershell
cd backend
python -m pytest
```

## Notes

- Canonical public brand facts and writing boundaries live in `app/brand_profile.py`; all generation workflows should import from it instead of duplicating brand copy.
- Local SQLite files live under `LOCAL_DATA_DIR`, defaulting to `./data` from the project root.
- Real API keys must stay in `.env`; `.env.example` contains examples only.
- The backend sends only retrieved material snippets to the AI provider, not the full material library.
- Material sync uses source-specific paths from `.env`: raw originals, Obsidian sources, niche copy knowledge, cross-domain knowledge, and local copy frameworks.
- The local framework library defaults to `backend/local_materials/frameworks/`; this is local app data and is ignored by Git.
