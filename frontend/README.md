# Frontend

React + Vite + TypeScript frontend for the desktop-first 长春润美居装饰 content workbench.

## Setup

```powershell
cd frontend
npm install
```

## Run

```powershell
cd frontend
npm run dev
```

Open:

[http://127.0.0.1:5173/](http://127.0.0.1:5173/)

The Vite proxy forwards `/api` requests to the backend at `http://localhost:8000`.

## Build

```powershell
cd frontend
npm run build
```

## Notes

- Brand display names and default content settings live in `src/data/brandProfile.ts`.
- The main workbench is in `src/App.tsx`.
- API calls live in `src/api/client.ts`.
- Demo fallback data lives in `src/data/demo.ts` so the page still renders when the backend is offline.
- Keep the interface desktop-first, with basic mobile responsiveness and no horizontal overflow.
