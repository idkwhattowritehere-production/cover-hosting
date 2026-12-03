"""Thread-safe in-memory storage for sessions and covers.

Everything lives in RAM only: nothing is persisted to disk, and a process
restart wipes all state automatically. RAM is not shared between instances,
so each Render instance only knows about the covers uploaded to it.
"""

import hashlib
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from .config import Settings, settings


def _now() -> float:
    return time.time()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass
class Cover:
    cover_id: str
    session_id: str
    data: bytes
    media_type: str
    width: int
    height: int
    created_at: float
    expires_at: float

    @property
    def expired(self) -> bool:
        return _now() >= self.expires_at


@dataclass
class Session:
    session_id: str
    token_hash: str
    created_at: float = field(default_factory=_now)
    last_active_at: float = field(default_factory=_now)
    cover_ids: set[str] = field(default_factory=set)

    @property
    def inactive(self) -> bool:
        from .config import settings

        return _now() - self.last_active_at > settings.heartbeat_timeout_seconds


class CoverStore:
    def __init__(self, config: Settings | None = None) -> None:
        self.settings = config or settings
        self._lock = threading.Lock()
        self._sessions_by_id: dict[str, Session] = {}
        self._sessions_by_token: dict[str, Session] = {}
        self._covers: dict[str, Cover] = {}
        self._upload_times: dict[str, deque[float]] = {}

    def create_session(self) -> tuple[Session, str]:
        token = secrets.token_urlsafe(32)
        session = Session(
            session_id=secrets.token_urlsafe(16),
            token_hash=hash_token(token),
        )
        with self._lock:
            self._sessions_by_id[session.session_id] = session
            self._sessions_by_token[session.token_hash] = session
        return session, token

    def get_session_by_token(self, token: str) -> Session | None:
        with self._lock:
            session = self._sessions_by_token.get(hash_token(token))
            if session is None or session.inactive:
                return None
            session.last_active_at = _now()
            return session

    def touch_session(self, session: Session) -> None:
        with self._lock:
            stored = self._sessions_by_id.get(session.session_id)
            if stored is not None:
                stored.last_active_at = _now()

    def check_upload_rate(self, session: Session) -> bool:
        now = _now()
        window_start = now - 60.0
        with self._lock:
            times = self._upload_times.setdefault(session.session_id, deque())
            while times and times[0] < window_start:
                times.popleft()
            if len(times) >= self.settings.max_uploads_per_minute:
                return False
            times.append(now)
            return True

    def can_add_cover(self, session: Session) -> bool:
        with self._lock:
            count = sum(
                1
                for cover_id in session.cover_ids
                if cover_id in self._covers and not self._covers[cover_id].expired
            )
        return count < self.settings.max_covers_per_session

    def create_cover(
        self,
        session: Session,
        data: bytes,
        media_type: str,
        width: int,
        height: int,
        ttl: int,
    ) -> Cover:
        now = _now()
        cover = Cover(
            cover_id=secrets.token_urlsafe(16),
            session_id=session.session_id,
            data=data,
            media_type=media_type,
            width=width,
            height=height,
            created_at=now,
            expires_at=now + ttl,
        )
        with self._lock:
            self._covers[cover.cover_id] = cover
            stored = self._sessions_by_id.get(session.session_id)
            if stored is not None:
                stored.cover_ids.add(cover.cover_id)
        return cover

    def get_cover(self, cover_id: str) -> Cover | None:
        with self._lock:
            cover = self._covers.get(cover_id)
            if cover is None:
                return None
            if cover.expired:
                self._remove_cover_locked(cover)
                return None
            return cover

    def delete_cover(self, session: Session, cover_id: str) -> bool:
        with self._lock:
            cover = self._covers.get(cover_id)
            if cover is None or cover.session_id != session.session_id:
                return False
            self._remove_cover_locked(cover)
            return True

    def delete_session(self, session: Session) -> None:
        with self._lock:
            self._sessions_by_id.pop(session.session_id, None)
            self._sessions_by_token.pop(session.token_hash, None)
            for cover_id in list(session.cover_ids):
                cover = self._covers.pop(cover_id, None)
                if cover is not None:
                    cover.data = b""
            self._upload_times.pop(session.session_id, None)
            session.cover_ids.clear()

    def cleanup(self) -> None:
        with self._lock:
            for cover_id, cover in list(self._covers.items()):
                if cover.expired:
                    self._remove_cover_locked(cover)
            for session in list(self._sessions_by_id.values()):
                if session.inactive:
                    self._delete_session_locked(session)

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "sessions": len(self._sessions_by_id),
                "covers": len(self._covers),
            }

    def _remove_cover_locked(self, cover: Cover) -> None:
        self._covers.pop(cover.cover_id, None)
        session = self._sessions_by_id.get(cover.session_id)
        if session is not None:
            session.cover_ids.discard(cover.cover_id)
        cover.data = b""

    def _delete_session_locked(self, session: Session) -> None:
        self._sessions_by_id.pop(session.session_id, None)
        self._sessions_by_token.pop(session.token_hash, None)
        for cover_id in list(session.cover_ids):
            cover = self._covers.pop(cover_id, None)
            if cover is not None:
                cover.data = b""
        self._upload_times.pop(session.session_id, None)
        session.cover_ids.clear()


store = CoverStore()
