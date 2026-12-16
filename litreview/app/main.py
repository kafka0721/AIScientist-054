"""054 科技文献检索与综述线索生成系统 — FastAPI 应用主入口。"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import jwt
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload

from . import database
from .config import settings
from .models import AuditLog, Literature
from .routers import (
    analytics_router,
    auth_router,
    citation_router,
    literature_router,
    master_router,
    note_router,
)
from .seed import seed_initial_data
from .services.whoosh_service import (
    index_documents_batch,
    serialize_literature_for_index,
    whoosh_schema_needs_rebuild,
)
from .tasks.scheduler import start_scheduler, stop_scheduler


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.ensure_dirs()
    database.init_db()
    db = database.SessionLocal()
    try:
        seed_initial_data(db)
        active_count = (
            db.query(Literature.id)
            .filter(Literature.status == "active", Literature.workflow_status != "withdrawn")
            .count()
        )
        if whoosh_schema_needs_rebuild(expected_min_docs=active_count):
            active_lits = (
                db.query(Literature)
                .options(joinedload(Literature.authors), joinedload(Literature.topics))
                .filter(Literature.status == "active", Literature.workflow_status != "withdrawn")
                .all()
            )
            index_documents_batch([serialize_literature_for_index(lit) for lit in active_lits], reset=True)
    finally:
        db.close()
    start_scheduler()
    try:
        yield
    finally:
        stop_scheduler()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:4716",
        "http://localhost:4716",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_audit_middleware(request: Request, call_next):
    """拦截并持久化记录越权(403)、冲突(409)与超时(408/504)关键安全事件审计日志。"""
    response = await call_next(request)
    if request.url.path.startswith(settings.api_prefix) and response.status_code in {403, 408, 409, 504}:
        user_id = None
        username = "anonymous"
        user_role = ""
        auth_header = request.headers.get("authorization") or ""
        if auth_header.lower().startswith("bearer "):
            token = auth_header.split(" ", 1)[1].strip()
            try:
                payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
                user_id = int(payload.get("sub")) if payload.get("sub") else None
                username = str(payload.get("username") or "unknown")
                user_role = str(payload.get("role") or "")
            except Exception:
                pass
        action_map = {403: "access_denied", 408: "request_timeout", 409: "conflict_blocked", 504: "gateway_timeout"}
        db = database.SessionLocal()
        try:
            db.add(
                AuditLog(
                    user_id=user_id,
                    username=username,
                    user_role=user_role,
                    action=action_map[response.status_code],
                    resource_type="security_guard",
                    resource_id=request.url.path[:64],
                    status_code=response.status_code,
                    detail=f"{request.method} {request.url.path} 被系统安全策略拦截（HTTP {response.status_code}）",
                    ip_address=request.client.host if request.client else "127.0.0.1",
                )
            )
            db.commit()
        except Exception:
            db.rollback()
        finally:
            db.close()
    return response


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request: Request, exc: RequestValidationError):
    messages = [f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in exc.errors()]
    return JSONResponse(
        status_code=422,
        content={"detail": "参数校验失败：" + "；".join(messages[:4])},
    )


@app.exception_handler(IntegrityError)
async def integrity_exception_handler(_request: Request, _exc: IntegrityError):
    return JSONResponse(
        status_code=409,
        content={"detail": "数据冲突拦截：检测到重复记录、幂等键已处理或关联目标不存在，请核对后重试"},
    )


@app.exception_handler(TimeoutError)
@app.exception_handler(asyncio.TimeoutError)
async def timeout_exception_handler(_request: Request, exc: Exception):
    return JSONResponse(
        status_code=504,
        content={"detail": f"处理超时拦截：{exc or '系统处理超时，请稍后重试'}"},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"detail": f"系统内部异常：{exc}"},
    )


for router in (
    auth_router.router,
    master_router.router,
    literature_router.router,
    citation_router.router,
    note_router.router,
    analytics_router.router,
):
    app.include_router(router, prefix=settings.api_prefix)


# 生产单端口托管 Vue 3 构建产物（若 webui/dist 已编译）
_VUE_DIST = settings.aiscientist_repo_root / "webui" / "dist"
if _VUE_DIST.is_dir() and (_VUE_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(_VUE_DIST / "assets")), name="vue-assets")

    @app.get("/{full_path:path}")
    def serve_vue_spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "接口路径不存在"})
        candidate = (_VUE_DIST / full_path).resolve()
        if full_path and candidate.is_relative_to(_VUE_DIST.resolve()) and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(_VUE_DIST / "index.html"))
