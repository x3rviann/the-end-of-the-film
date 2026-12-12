import logging
import threading
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import services
from .config import STATIC_DIR, settings
from .db import Base, SessionLocal, engine
from .routers import admin, auth, catalog, endings
from .tmdb import tmdb

logging.basicConfig(level=logging.INFO)

CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; "
    "img-src 'self' data: https://image.tmdb.org; "
    "connect-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if settings.seed_demo:
            services.seed_demo(db)
        services.promote_admins(db)
    if tmdb.enabled:
        threading.Thread(target=services.background_sync, daemon=True).start()
    yield


app = FastAPI(
    title="the end of the film",
    lifespan=lifespan,
    docs_url=None if settings.production else "/docs",
    redoc_url=None,
    openapi_url=None if settings.production else "/openapi.json",
)


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, _exc: RequestValidationError):
    return JSONResponse({"detail": "Проверьте введённые данные"}, status_code=422)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    path = request.url.path
    # Доп. защита от CSRF поверх SameSite=Lax: запись только с того же origin
    if path.startswith("/api/") and request.method in ("POST", "PUT", "PATCH", "DELETE"):
        origin = request.headers.get("origin")
        if origin and urlparse(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "Запрос отклонён"}, status_code=403)
    response = await call_next(request)
    h = response.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("X-Frame-Options", "DENY")
    if not path.startswith(("/docs", "/openapi")):
        h.setdefault("Content-Security-Policy", CSP)
    if path.startswith("/api/"):
        h.setdefault("Cache-Control", "no-store")
    if settings.production:
        h.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


for r in (auth.router, catalog.router, endings.router, admin.router):
    app.include_router(r, prefix="/api")

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"ok": True}


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})
