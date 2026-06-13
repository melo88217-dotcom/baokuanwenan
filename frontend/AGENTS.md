# Frontend Agent Notes

Scope: everything under `frontend/`.

## Product Direction

- Build the actual working tool as the first screen, not a landing page.
- Preserve the younger, high-contrast operations-tool direction: material radar, generation task, result and quality panel, plus finished-copy rail.
- Keep desktop three-panel scanning strong. Mobile only needs basic responsiveness for the first version.

## UI Conventions

- Use existing React + Vite + TypeScript patterns.
- Use `lucide-react` icons for tool buttons when suitable.
- Keep text inside controls readable at desktop and mobile widths.
- Avoid horizontal overflow, nested cards, and oversized marketing-style hero layouts.
- Keep API wiring in `src/api/client.ts`; components should stay focused on state and presentation.

## Verification

Run a production build before handing off frontend changes:

```powershell
cd frontend
npm run build
```

When visual layout changes are significant, verify the app in a browser at both desktop and mobile viewport sizes.

Before any GitHub push, follow the root `AGENTS.md` privacy-check rule.
