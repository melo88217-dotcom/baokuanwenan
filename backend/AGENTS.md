# Backend Agent Notes

Scope: everything under `backend/`.

## Responsibilities

- Keep backend behavior local-first: FastAPI APIs, SQLite storage, Markdown/Obsidian material sync, search, AI generation, quality checks, and finished-copy persistence.
- Keep secrets out of code. Read API keys, base URLs, model names, vault paths, and runtime limits from the root `.env` through `app.core.config`.
- Do not upload or send the full material library to any AI service. Use retrieved snippets and respect `MAX_CONTEXT_CHARS`.

## Conventions

- Put route definitions in `app/api/routes.py`.
- Put database models in `app/models.py` and request/response models in `app/schemas.py`.
- Put business logic in `app/services/`.
- Prefer small service functions with tests for parsing, search, prompt building, AI fallback behavior, and safety checks.

## Verification

Run backend tests before handing off backend changes:

```powershell
cd backend
python -m pytest
```

Before any GitHub push, follow the root `AGENTS.md` privacy-check rule.
