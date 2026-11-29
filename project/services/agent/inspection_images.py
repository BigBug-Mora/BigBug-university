"""Decode and normalize photos before a provider can receive them."""

from dataclasses import dataclass, field
from io import BytesIO
from struct import error as StructError
from uuid import UUID

from PIL import Image, ImageOps

from .inspection_evidence import PhotoEvidence


MAX_PIXELS = 24_000_000
MAX_SOURCE_EDGE = 8192
MAX_IMAGE_BYTES = 256 * 1024
FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}


@dataclass(frozen=True)
class ReviewImage:
    photo_id: UUID
    jpeg: bytes = field(repr=False)


def prepare_image(photo: PhotoEvidence) -> ReviewImage | None:
    if photo.content is None:
        return None
    try:
        with Image.open(BytesIO(photo.content), formats=[FORMATS[photo.content_type]]) as original:
            if (max(original.size) > MAX_SOURCE_EDGE or original.width * original.height > MAX_PIXELS
                    or getattr(original, "is_animated", False)):
                return None
            image = ImageOps.exif_transpose(original).convert("RGB")
        # The normalized JPEG carries pixels only. Orientation is already applied.
        image.info.clear()
        for edge, quality in ((1280, 80), (960, 70), (640, 65), (480, 60)):
            image.thumbnail((edge, edge))
            with BytesIO() as output:
                image.save(output, format="JPEG", quality=quality)
                if output.tell() <= MAX_IMAGE_BYTES:
                    return ReviewImage(photo.photo_id, output.getvalue())
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError, StructError):
        return None
    return None
