"""Image validation and processing with Pillow.

The declared MIME type of an upload is never trusted: the real format is
detected from the decoded image itself, decompression bombs are blocked
before decoding, and images are re-encoded so only safe, normalized bytes
are kept in memory.
"""

import io

from PIL import Image, UnidentifiedImageError
from PIL.Image import DecompressionBombError

from .config import Settings

ALLOWED_FORMATS = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}


class ImageError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def process_image(raw: bytes, config: Settings) -> tuple[bytes, str, int, int]:
    Image.MAX_IMAGE_PIXELS = config.max_image_dimension**2
    try:
        probe = Image.open(io.BytesIO(raw))
        probe.verify()
    except DecompressionBombError:
        raise ImageError("Image pixel dimensions are too large", 413) from None
    except (UnidentifiedImageError, OSError, ValueError):
        raise ImageError("Corrupted or unsupported image data", 415) from None

    try:
        image = Image.open(io.BytesIO(raw))
        image.load()
    except DecompressionBombError:
        raise ImageError("Image pixel dimensions are too large", 413) from None
    except (OSError, ValueError):
        raise ImageError("Corrupted or unsupported image data", 415) from None

    fmt = (image.format or "").upper()
    if fmt not in ALLOWED_FORMATS:
        raise ImageError(
            f"Unsupported image format; allowed: {', '.join(sorted(ALLOWED_FORMATS))}", 415
        )

    if image.width > config.max_image_dimension or image.height > config.max_image_dimension:
        raise ImageError(
            f"Image resolution exceeds {config.max_image_dimension}x{config.max_image_dimension}",
            413,
        )

    if fmt == "JPEG":
        image = image.convert("RGB")

    buffer = io.BytesIO()
    save_kwargs = {"quality": 90, "optimize": True} if fmt in ("JPEG", "WEBP") else {}
    image.save(buffer, format=fmt, **save_kwargs)
    media_type = ALLOWED_FORMATS[fmt]
    width, height = image.width, image.height
    image.close()
    return buffer.getvalue(), media_type, width, height
