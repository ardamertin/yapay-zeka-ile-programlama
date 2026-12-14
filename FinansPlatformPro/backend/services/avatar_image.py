"""Profil fotoğrafı doğrulama ve temizleme.

Yüklenen görsel hiçbir zaman olduğu gibi saklanmaz: yalnızca JPEG/PNG/WebP kabul edilir, gerçek içerik beyan edilen
türle eşleşmeli, boyut 512x512'yi aşmamalıdır. Kabul edilen görsel Pillow ile piksellerinden yeniden üretilir
(256x256, WebP), böylece EXIF/ICC gibi meta veriler ve olası gömülü içerik atılır. SVG ve diğer türler reddedilir.
"""
from __future__ import annotations

import base64
import binascii
import io
import re

MIME_FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
MAX_INPUT_SIDE = 512
OUTPUT_SIDE = 256
MAX_OUTPUT_BYTES = 40 * 1024
MAX_DATA_URI_CHARS = 64 * 1024
_QUALITIES = (85, 75, 65, 55, 45, 35)

_DATA_URI = re.compile(r"data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/]+={0,2})")

UNSUPPORTED = "Desteklenmeyen görsel. Yalnızca JPEG, PNG veya WebP biçiminde bir fotoğraf yükleyebilirsiniz."
UNREADABLE = "Görsel okunamadı. Lütfen geçerli bir JPEG, PNG veya WebP fotoğraf seçin."
TOO_LARGE = f"Görsel en fazla {MAX_INPUT_SIDE}x{MAX_INPUT_SIDE} piksel olabilir. Lütfen daha küçük bir fotoğraf seçin."
NOT_COMPRESSIBLE = "Görsel yeterince küçültülemedi. Lütfen daha sade bir fotoğraf deneyin."


class AvatarImageError(ValueError):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _decode(data_uri: object) -> tuple[str, bytes]:
    if not isinstance(data_uri, str) or len(data_uri) > MAX_DATA_URI_CHARS:
        raise AvatarImageError(UNSUPPORTED)
    match = _DATA_URI.fullmatch(data_uri.strip())
    if match is None:
        raise AvatarImageError(UNSUPPORTED)
    try:
        raw = base64.b64decode(match.group(2), validate=True)
    except (binascii.Error, ValueError):
        raise AvatarImageError(UNREADABLE) from None
    if not raw:
        raise AvatarImageError(UNREADABLE)
    return match.group(1), raw


def sanitize_avatar_image(data_uri: object) -> str:
    """Geçerli bir görseli 256x256 WebP data URI'sine dönüştürür; aksi halde AvatarImageError (Türkçe, genel ileti)."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    mime, raw = _decode(data_uri)
    expected = MIME_FORMATS[mime]
    errors = (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError, EOFError)

    try:
        with Image.open(io.BytesIO(raw), formats=[expected]) as probe:
            # Boyut başlıktan okunur; büyük görseller piksel çözülmeden reddedilir (sıkıştırma bombası önlemi).
            if max(probe.size) > MAX_INPUT_SIDE or min(probe.size) < 1:
                raise AvatarImageError(TOO_LARGE)
            probe.verify()
        with Image.open(io.BytesIO(raw), formats=[expected]) as img:
            img.seek(0)
            img.load()
            img = ImageOps.exif_transpose(img)
            img = img.convert("RGBA" if img.mode in ("RGBA", "LA", "P", "PA") else "RGB")
            fitted = ImageOps.fit(img, (OUTPUT_SIDE, OUTPUT_SIDE), Image.Resampling.LANCZOS)
    except AvatarImageError:
        raise
    except errors:
        raise AvatarImageError(UNREADABLE) from None

    # Yalnızca pikseller kopyalanır: EXIF, ICC profili, yorumlar vb. hiçbir meta veri yeni görsele geçmez.
    clean = Image.frombytes(fitted.mode, fitted.size, fitted.tobytes())
    for quality in _QUALITIES:
        buf = io.BytesIO()
        clean.save(buf, format="WEBP", quality=quality, method=4)
        data = buf.getvalue()
        if len(data) <= MAX_OUTPUT_BYTES:
            return "data:image/webp;base64," + base64.b64encode(data).decode("ascii")
    raise AvatarImageError(NOT_COMPRESSIBLE)
