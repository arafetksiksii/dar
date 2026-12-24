"""Standard sizes for every photo, made once at upload so no destination resizes on the fly."""

import io
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
# Phones shoot up to about 50 megapixels; anything far bigger is a decompression bomb.
Image.MAX_IMAGE_PIXELS = 80_000_000
FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "MPO": "jpg"}

# Longest edge in pixels. "large" goes to portals, "medium" to the website, "thumb" to lists.
LONGEST_EDGE = {"large": 1920, "medium": 1080, "thumb": 320}
# Instagram refuses images outside 4:5 to 1.91:1; a 4:5 crop always fits a carousel.
SOCIAL = ("social", (1080, 1350))
SIZES = (*LONGEST_EDGE, SOCIAL[0])


class NotAnImage(ValueError):
    pass


@dataclass(frozen=True)
class Prepared:
    width: int
    height: int
    original_ext: str
    original_type: str
    sizes: dict[str, bytes]  # size name -> JPEG bytes


def _jpeg(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=85, optimize=True, progressive=True)
    return out.getvalue()


def prepare(data: bytes) -> Prepared:
    """Pure: the photo's upright size and its standard JPEG sizes, or NotAnImage."""
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise NotAnImage("This file is not a photo we can read.") from error
    ext = FORMATS.get(image.format or "")
    if ext is None:
        raise NotAnImage("Send a JPEG, PNG or WebP photo.")
    original_type = Image.MIME.get(image.format or "", "application/octet-stream")
    # Phones store rotation in EXIF; portals ignore it, so the pixels are turned instead.
    upright = ImageOps.exif_transpose(image)
    sizes = {}
    for name, edge in LONGEST_EDGE.items():
        copy = upright.copy()
        copy.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        sizes[name] = _jpeg(copy)
    sizes[SOCIAL[0]] = _jpeg(ImageOps.fit(upright, SOCIAL[1], Image.Resampling.LANCZOS))
    return Prepared(upright.width, upright.height, ext, original_type, sizes)
