"""Cover Relay configuration, loaded from environment variables."""

import os
from dataclasses import dataclass


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    max_ttl_seconds: int = 3600
    default_ttl_seconds: int = 300
    min_ttl_seconds: int = 1
    max_image_bytes: int = 5 * 1024 * 1024
    max_image_dimension: int = 2048
    max_covers_per_session: int = 2
    max_uploads_per_minute: int = 10
    heartbeat_timeout_seconds: int = 120
    cleanup_interval_seconds: int = 30
    public_base_url: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            max_ttl_seconds=_int_env("MAX_TTL_SECONDS", 3600),
            default_ttl_seconds=_int_env("DEFAULT_TTL_SECONDS", 300),
            min_ttl_seconds=_int_env("MIN_TTL_SECONDS", 1),
            max_image_bytes=_int_env("MAX_IMAGE_BYTES", 5 * 1024 * 1024),
            max_image_dimension=_int_env("MAX_IMAGE_DIMENSION", 2048),
            max_covers_per_session=_int_env("MAX_COVERS_PER_SESSION", 2),
            max_uploads_per_minute=_int_env("MAX_UPLOADS_PER_MINUTE", 10),
            heartbeat_timeout_seconds=_int_env("HEARTBEAT_TIMEOUT_SECONDS", 120),
            cleanup_interval_seconds=_int_env("CLEANUP_INTERVAL_SECONDS", 30),
            public_base_url=os.environ.get("PUBLIC_BASE_URL", "").rstrip("/"),
        )

    def clamp_ttl(self, ttl: int | None) -> int:
        if ttl is None:
            return self.default_ttl_seconds
        return max(self.min_ttl_seconds, min(ttl, self.max_ttl_seconds))


settings = Settings.from_env()
