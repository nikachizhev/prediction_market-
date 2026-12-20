"""Serve evidence after the caller has checked access to its market or challenge."""
from pathlib import Path

from django.http import FileResponse, Http404


IMAGE_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".avif": "image/avif",
}


def evidence_response(field):
    if not field:
        raise Http404
    filename = Path(field.name).name
    content_type = IMAGE_TYPES.get(Path(filename).suffix.lower())
    try:
        stream = field.storage.open(field.name, "rb")
    except FileNotFoundError as exc:
        raise Http404 from exc
    response = FileResponse(stream, filename=filename, as_attachment=not content_type,
                            content_type=content_type or "application/octet-stream")
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
