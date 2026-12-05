"""일정 저장이 확정된 공지의 첫 이미지에만 접근한다."""
import base64
import binascii
from pathlib import Path
from uuid import uuid4


class ImageError(ValueError):
    pass


# 브라우저 표시용 로컬 저장 구현. 큐의 이미지 전달 계약과 별도로 관리한다.
_TYPES = {
    "image/png": (".png", lambda b: b.startswith(b"\x89PNG\r\n\x1a\n")),
    "image/jpeg": (".jpg", lambda b: b.startswith(b"\xff\xd8\xff")),
    "image/gif": (".gif", lambda b: b.startswith((b"GIF87a", b"GIF89a"))),
    "image/webp": (".webp", lambda b: b.startswith(b"RIFF") and b[8:12] == b"WEBP"),
}


class ImageStore:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    def save_first(self, images: object) -> str | None:
        if not isinstance(images, list):
            raise ImageError("INVALID_IMAGE_ARRAY")
        if not images:
            return None
        image = images[0]
        if not isinstance(image, dict):
            raise ImageError("INVALID_IMAGE")
        mime, encoded = image.get("contentType"), image.get("dataBase64")
        if not isinstance(mime, str) or mime not in _TYPES or not isinstance(encoded, str):
            raise ImageError("UNSUPPORTED_IMAGE_FORMAT")
        extension, matches = _TYPES[mime]
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            raise ImageError("INVALID_IMAGE_BASE64") from None
        if not matches(data):
            raise ImageError("INVALID_IMAGE_CONTENT")
        relative = f"events/{uuid4().hex}{extension}"
        target = self.root / relative
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(data)
        except OSError:
            target.unlink(missing_ok=True)
            raise
        return relative

    def discard(self, relative: str) -> None:
        target = (self.root / relative).resolve()
        if not target.is_relative_to(self.root):
            raise ImageError("INVALID_IMAGE_PATH")
        target.unlink(missing_ok=True)
