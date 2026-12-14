import hashlib
import logging
import threading
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import services
from .config import STATIC_DIR, settings
from .db import Base, SessionLocal, engine, ensure_schema
from .routers import admin, ai, auth, catalog, endings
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
    ensure_schema()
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


app.add_middleware(GZipMiddleware, minimum_size=700)  # JS/CSS/JSON в несколько раз меньше по сети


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
    elif path.startswith("/static/"):
        # файлы подключены с ?v=<хэш>, поэтому их можно кэшировать «навсегда»
        h.setdefault("Cache-Control", "public, max-age=31536000, immutable" if "v" in request.query_params else "no-cache")
    if settings.production:
        h.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


for r in (auth.router, catalog.router, endings.router, ai.router, admin.router):
    app.include_router(r, prefix="/api")

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"ok": True}


def _asset_version() -> str:
    """Короткий хэш содержимого статики: меняется при любом обновлении файлов."""
    h = hashlib.sha1(usedforsecurity=False)
    for p in sorted(STATIC_DIR.rglob("*")):
        if p.is_file() and p.name != "index.html":
            h.update(p.name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:10]


_index_cache: dict = {}


def _index_html() -> str:
    if settings.production and "html" in _index_cache:
        return _index_cache["html"]
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8").replace("__V__", _asset_version())
    _index_cache["html"] = html
    return html


@app.get("/", include_in_schema=False)
def index():
    return HTMLResponse(_index_html(), headers={"Cache-Control": "no-cache"})


# Значки сайта: браузеры запрашивают их из корня (/favicon.ico и т. д.)
_ROOT_FILES = {
    "favicon.ico": "image/x-icon",
    "favicon.svg": "image/svg+xml",
    "apple-touch-icon.png": "image/png",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
    "manifest.webmanifest": "application/manifest+json",
}


def _root_file(name: str, mime: str):
    def handler():
        return FileResponse(STATIC_DIR / name, media_type=mime, headers={"Cache-Control": "public, max-age=86400"})
    return handler


for _name, _mime in _ROOT_FILES.items():
    app.add_api_route("/" + _name, _root_file(_name, _mime), include_in_schema=False)
