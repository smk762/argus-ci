# argus-lightbox#71 after. _lens_endpoint refuses anything but http(s); the callers use it.
# bake/src/lightbox_bake/folder.py at 18367152cc79248364683eb8b96a720239a75dc1.
import urllib.error
import urllib.request
from urllib.parse import urlparse


class LensError(Exception):
    pass


def _lens_endpoint(lens_url: str, path: str) -> str:
    """``lens_url`` + ``path``, refusing anything but http(s): urllib would otherwise open file:// and ftp:// too."""
    if urlparse(lens_url).scheme not in ("http", "https"):
        raise LensError(f"the lens URL must start with http:// or https://, not {lens_url!r}")
    return lens_url.rstrip("/") + path


def wait_until_ready(lens_url: str, *, timeout_s: float = 30) -> None:
    try:
        health = _lens_endpoint(lens_url, "/health")
    except LensError as exc:
        raise SystemExit(str(exc)) from exc
    try:
        with urllib.request.urlopen(health, timeout=5) as response:
            if response.status == 200:
                return
    except (urllib.error.URLError, TimeoutError, OSError):
        pass


def caption_file(lens_url: str, path, data: bytes):
    body, content_type = b"", "application/octet-stream"
    request = urllib.request.Request(
        _lens_endpoint(lens_url, "/caption"),
        data=body,
        headers={"Content-Type": content_type},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()
