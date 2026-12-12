# argus-lightbox#71 before. bake/src/lightbox_bake/folder.py at 6febf8b58d391b6d08d14e758be990b5f11626df
# (wait_until_ready and caption_file). The URL is a concatenation; nothing checks the scheme.
import urllib.error
import urllib.request


def wait_until_ready(lens_url: str, *, timeout_s: float = 30) -> None:
    """Block until ``GET /health`` succeeds. The first caption is what loads the model."""
    health = lens_url.rstrip("/") + "/health"
    deadline = time.monotonic() + timeout_s
    last = "no response"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health, timeout=5) as response:
                if response.status == 200:
                    return
                last = f"HTTP {response.status}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = str(exc)
        time.sleep(2)
    raise SystemExit(f"lens at {lens_url} did not become ready ({last})")


def caption_file(lens_url: str, path, data: bytes):
    """Upload one image to ``POST /caption`` and return the index caption record."""
    body, content_type = b"", "application/octet-stream"
    request = urllib.request.Request(
        lens_url.rstrip("/") + "/caption",
        data=body,
        headers={"Content-Type": content_type},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        raise exc
