from __future__ import annotations

import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import router
from app.db import init_db


def create_app() -> FastAPI:
    app = FastAPI(title="爆款文案工作台 API", version="0.1.0")
    frontend_port = os.getenv("FRONTEND_PORT", "3101")
    frontend_origins = [
        f"http://localhost:{frontend_port}",
        f"http://127.0.0.1:{frontend_port}",
    ]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=frontend_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(router, prefix="/api")

    @app.on_event("startup")
    def _startup() -> None:
        init_db()

    @app.exception_handler(Exception)
    async def _exception_handler(request: Request, exc: Exception) -> JSONResponse:
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                status_code=500,
                content={
                    "code": "internal_error",
                    "message": "服务处理失败，请查看后端日志。",
                    "details": {"error": str(exc)},
                },
            )
        raise exc

    return app


app = create_app()
