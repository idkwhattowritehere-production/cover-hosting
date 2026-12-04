"""Optional front-end: landing page, documentation page and static assets.

Everything visual lives in the `static/` directory next to the app package.
Delete that directory (or just its HTML pages) and the API keeps working:
`/` returns a short service description and `/docs` returns the API reference
as plain JSON instead of the pages.
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import settings

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

SERVICE_INFO = {
    "service": "Cover Relay",
    "version": "1.0.0",
    "description": (
        "Small REST API for short-lived storage of music track cover art for "
        "Discord RPC clients. All data is kept in memory and wiped on restart."
    ),
    "swagger_ui": "/api/docs",
    "openapi": "/api/openapi.json",
    "health": "/health",
    "endpoints": [
        {
            "method": "POST",
            "path": "/api/sessions",
            "auth": False,
            "description": "Create a session and receive a random API token.",
        },
        {
            "method": "POST",
            "path": "/api/covers",
            "auth": True,
            "description": (
                "Upload a JPEG/PNG/WebP cover as multipart/form-data with an "
                "optional ttl; returns a public HTTPS URL. Max 2 live covers "
                "per session, 10 uploads per minute."
            ),
        },
        {
            "method": "GET",
            "path": "/api/covers/{cover_id}",
            "auth": False,
            "description": "Fetch the cover image. 404 when missing or expired.",
        },
        {
            "method": "DELETE",
            "path": "/api/covers/{cover_id}",
            "auth": True,
            "description": "Delete a cover early. Owner session only.",
        },
        {
            "method": "POST",
            "path": "/api/sessions/heartbeat",
            "auth": True,
            "description": "Refresh session activity; idle sessions expire.",
        },
        {
            "method": "DELETE",
            "path": "/api/sessions",
            "auth": True,
            "description": "Terminate the session and delete all its covers.",
        },
        {
            "method": "GET",
            "path": "/health",
            "auth": False,
            "description": "Liveness probe.",
        },
    ],
    "limits": {
        "max_ttl_seconds": settings.max_ttl_seconds,
        "default_ttl_seconds": settings.default_ttl_seconds,
        "min_ttl_seconds": settings.min_ttl_seconds,
        "max_image_bytes": settings.max_image_bytes,
        "max_image_dimension": settings.max_image_dimension,
        "max_covers_per_session": settings.max_covers_per_session,
        "max_uploads_per_minute": settings.max_uploads_per_minute,
        "heartbeat_timeout_seconds": settings.heartbeat_timeout_seconds,
    },
}


def register(app: FastAPI, static_dir: Path | None = None) -> None:
    static_dir = static_dir or STATIC_DIR
    if (static_dir / "index.html").is_file():
        _register_pages(app, static_dir)
    else:
        _register_json_docs(app)


def _register_pages(app: FastAPI, static_dir: Path) -> None:
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.get("/", include_in_schema=False)
    async def landing_page() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.get("/docs", include_in_schema=False)
    async def docs_page() -> FileResponse:
        return FileResponse(static_dir / "docs.html")


def _register_json_docs(app: FastAPI) -> None:
    @app.get("/", include_in_schema=False)
    async def service_root() -> JSONResponse:
        return JSONResponse(SERVICE_INFO)

    @app.get("/docs", include_in_schema=False)
    async def json_docs() -> JSONResponse:
        return JSONResponse(SERVICE_INFO)
