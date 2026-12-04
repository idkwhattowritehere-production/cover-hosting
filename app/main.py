"""Cover Relay API — temporary in-memory hosting for Discord RPC cover art."""

import asyncio
import contextlib
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.status import (
    HTTP_201_CREATED,
    HTTP_401_UNAUTHORIZED,
    HTTP_404_NOT_FOUND,
    HTTP_409_CONFLICT,
    HTTP_413_CONTENT_TOO_LARGE,
    HTTP_429_TOO_MANY_REQUESTS,
)

from .config import settings
from .images import ImageError, process_image
from .storage import Session, store


async def _cleanup_loop() -> None:
    while True:
        await asyncio.sleep(settings.cleanup_interval_seconds)
        store.cleanup()


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    task = asyncio.create_task(_cleanup_loop())
    yield
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


TAGS_METADATA = [
    {
        "name": "covers",
        "description": "Upload, fetch and delete temporary cover images.",
    },
    {
        "name": "sessions",
        "description": "Session lifecycle: create, heartbeat, terminate.",
    },
]

app = FastAPI(
    title="Cover Relay",
    version="1.0.0",
    description=(
        "Small REST API for short-lived storage of music track cover art. "
        "Discord RPC clients upload a cover, get back a public HTTPS URL, "
        "and the image disappears automatically once its TTL expires. "
        "All data is kept in memory only and is wiped on every restart."
    ),
    openapi_tags=TAGS_METADATA,
    lifespan=lifespan,
    openapi_url="/api/openapi.json",
    docs_url="/api/docs",
    redoc_url="/redoc",
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
async def landing_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/docs", include_in_schema=False)
async def docs_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "docs.html")


class SessionResponse(BaseModel):
    session_id: str
    token: str
    created_at: datetime
    heartbeat_timeout_seconds: int


class HeartbeatResponse(BaseModel):
    status: str
    last_active_at: datetime
    heartbeat_timeout_seconds: int


class CoverResponse(BaseModel):
    cover_id: str
    url: str
    ttl_seconds: int
    expires_at: datetime
    media_type: str
    width: int
    height: int
    size_bytes: int


class HealthResponse(BaseModel):
    status: str
    sessions: int
    covers: int


def _utc(epoch: float) -> datetime:
    return datetime.fromtimestamp(epoch, tz=timezone.utc)


async def require_session(
    authorization: str = Header(default=""),
) -> Session:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            HTTP_401_UNAUTHORIZED,
            "Missing or malformed Authorization header; expected 'Bearer <token>'",
        )
    session = store.get_session_by_token(token.strip())
    if session is None:
        raise HTTPException(HTTP_401_UNAUTHORIZED, "Invalid, expired or terminated session token")
    return session


def _cover_url(request: Request, cover_id: str) -> str:
    base = settings.public_base_url or str(request.base_url).rstrip("/")
    return f"{base}/api/covers/{cover_id}"


@app.post(
    "/api/sessions",
    response_model=SessionResponse,
    status_code=HTTP_201_CREATED,
    tags=["sessions"],
    summary="Create a session",
    description=(
        "Creates a new user session and returns a cryptographically random API token. "
        "The token must be sent as `Authorization: Bearer <token>` on every "
        "authenticated request. It is shown only once — store it client-side."
    ),
)
async def create_session() -> SessionResponse:
    session, token = store.create_session()
    return SessionResponse(
        session_id=session.session_id,
        token=token,
        created_at=_utc(session.created_at),
        heartbeat_timeout_seconds=settings.heartbeat_timeout_seconds,
    )


@app.post(
    "/api/sessions/heartbeat",
    response_model=HeartbeatResponse,
    tags=["sessions"],
    summary="Refresh session activity",
    description=(
        "Updates the last-activity timestamp of the session. Sessions that do not "
        "heartbeat within the timeout are considered inactive: their covers and "
        "session data are removed by the background cleanup task."
    ),
)
async def heartbeat(session: Session = Depends(require_session)) -> HeartbeatResponse:
    store.touch_session(session)
    return HeartbeatResponse(
        status="ok",
        last_active_at=_utc(session.last_active_at),
        heartbeat_timeout_seconds=settings.heartbeat_timeout_seconds,
    )


@app.delete(
    "/api/sessions",
    status_code=204,
    tags=["sessions"],
    summary="Terminate the session",
    description="Terminates the session and immediately deletes all covers it owns.",
)
async def delete_session(session: Session = Depends(require_session)) -> Response:
    store.delete_session(session)
    return Response(status_code=204)


@app.post(
    "/api/covers",
    response_model=CoverResponse,
    status_code=HTTP_201_CREATED,
    tags=["covers"],
    summary="Upload a cover",
    description=(
        "Uploads a JPEG, PNG or WebP image as multipart/form-data and stores it in "
        "memory for `ttl` seconds. TTL is clamped server-side to [1, 3600] seconds. "
        "The response contains the public HTTPS URL for Discord RPC. Uploads are "
        "rate limited to 10 per minute per session, and a session can hold at most "
        "2 live covers. Cover lifetime cannot be extended after upload."
    ),
)
async def upload_cover(
    request: Request,
    file: UploadFile = File(description="Cover image (JPEG, PNG or WebP), max 5 MB, max 2048x2048."),
    ttl: int | None = Form(
        default=None,
        ge=0,
        description="Desired time-to-live in seconds. Clamped to [1, 3600]; defaults to 300.",
    ),
    session: Session = Depends(require_session),
) -> CoverResponse:
    if not store.check_upload_rate(session):
        raise HTTPException(HTTP_429_TOO_MANY_REQUESTS, "Upload rate limit exceeded (10 per minute)")
    if not store.can_add_cover(session):
        raise HTTPException(
            HTTP_409_CONFLICT,
            f"Session already holds {settings.max_covers_per_session} live covers; delete one first",
        )

    effective_ttl = settings.clamp_ttl(ttl)

    raw = await file.read(settings.max_image_bytes + 1)
    if len(raw) > settings.max_image_bytes:
        raise HTTPException(
            HTTP_413_CONTENT_TOO_LARGE,
            f"Image exceeds the {settings.max_image_bytes // (1024 * 1024)} MB size limit",
        )
    if not raw:
        raise HTTPException(422, "Empty file")

    try:
        data, media_type, width, height = await run_in_threadpool(
            process_image, raw, settings
        )
    except ImageError as exc:
        raise HTTPException(exc.status_code, exc.message) from None

    cover = store.create_cover(session, data, media_type, width, height, effective_ttl)
    return CoverResponse(
        cover_id=cover.cover_id,
        url=_cover_url(request, cover.cover_id),
        ttl_seconds=effective_ttl,
        expires_at=_utc(cover.expires_at),
        media_type=cover.media_type,
        width=cover.width,
        height=cover.height,
        size_bytes=len(cover.data),
    )


@app.get(
    "/api/covers/{cover_id}",
    tags=["covers"],
    summary="Fetch a cover",
    description=(
        "Returns the cover image bytes. Public, no authentication required — the "
        "URL can be used directly by Discord. Returns 404 if the cover does not "
        "exist or its TTL has expired."
    ),
    responses={404: {"description": "Cover not found or expired"}},
)
async def get_cover(cover_id: str) -> Response:
    cover = store.get_cover(cover_id)
    if cover is None:
        raise HTTPException(HTTP_404_NOT_FOUND, "Cover not found or expired")
    remaining = max(0, int(cover.expires_at - datetime.now(tz=timezone.utc).timestamp()))
    return Response(
        content=cover.data,
        media_type=cover.media_type,
        headers={"Cache-Control": f"public, max-age={remaining}"},
    )


@app.delete(
    "/api/covers/{cover_id}",
    status_code=204,
    tags=["covers"],
    summary="Delete a cover",
    description=(
        "Deletes a cover before its TTL expires. Only the session that uploaded "
        "the cover may delete it; other sessions receive 404."
    ),
    responses={404: {"description": "Cover not found, expired, or owned by another session"}},
)
async def delete_cover(
    cover_id: str, session: Session = Depends(require_session)
) -> Response:
    if not store.delete_cover(session, cover_id):
        raise HTTPException(HTTP_404_NOT_FOUND, "Cover not found or expired")
    return Response(status_code=204)


@app.get(
    "/health",
    response_model=HealthResponse,
    tags=["health"],
    summary="Health check",
    description="Liveness probe for Render and external monitoring.",
)
async def health() -> HealthResponse:
    stats = store.stats()
    return HealthResponse(status="ok", **stats)