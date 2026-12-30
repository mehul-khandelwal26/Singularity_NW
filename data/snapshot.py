"""Bind offline validation and parsing to one immutable image per input."""
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
from io import BytesIO, TextIOWrapper

_images = ContextVar("publication_images", default=None)


@contextmanager
def publication():
    """Share reads within one load only. Never reuse an earlier run's images."""
    if _images.get() is not None:
        yield
        return
    token = _images.set({})
    try:
        yield
    finally:
        _images.reset(token)


def content(path):
    images = _images.get()
    if images is None:
        return path.read_bytes()
    if path not in images:
        images[path] = path.read_bytes()
    return images[path]


def verified(path, size, digest):
    data = path.read_bytes()
    if len(data) != size or sha256(data).hexdigest() != digest:
        raise ValueError(f"Unverified input {path}")
    return data


def text(path):
    images = _images.get()
    if images is not None and path in images:
        return TextIOWrapper(BytesIO(images[path]), encoding="utf-8-sig", newline="")
    return path.open(encoding="utf-8-sig", newline="")
