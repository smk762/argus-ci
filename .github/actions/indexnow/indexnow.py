#!/usr/bin/env python3
"""IndexNow for a static site built into a directory (Cloudflare Pages pretty URLs).

  indexnow.py key    DIR KEY             write DIR/KEY.txt, which proves to IndexNow that we control the host
  indexnow.py urls   DIR SITE            print the indexable page URLs in DIR, one per line
  indexnow.py submit SITE KEY URLFILE    wait for SITE/KEY.txt to be live, then send the URLs in URLFILE

A page is indexable unless it is a 404 page, lives under a `_` or `.` directory (`_next/`), is a fragment with no
`<html>`, or has a `noindex` for all robots or for one search engine's crawler (`googlebot`, `bingbot`: ROBOTS). Its
URL is its canonical, resolved against the page, when that is on the same host; a canonical on another host drops the
page. `x/index.html` is `/x/` and `x/y.html` is `/x/y`, as Pages serves them.

submit exits 3 when nothing was accepted, after printing a warning; the action turns that into a retry on the
next deploy, never a failed job.
"""
from __future__ import annotations

import html as htmllib
import http.client
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlsplit

ENDPOINT = "https://api.indexnow.org/indexnow"
MAX_URLS = 10_000  # IndexNow's per-request limit: submit sends batches of this size
MAX_KEY_BYTES = 4096  # IndexNow keys are 8-128 ASCII chars; caps oversized responses or SPA fallbacks
# urlopen does not wrap every failure: a dropped connection while reading the status line is an http.client error or
# an OSError (ConnectionResetError, RemoteDisconnected). Any of them is "not sent", never a crashed step.
NET_ERRORS = (OSError, http.client.HTTPException)
# A `>` inside a quoted value (`data-x="a>b"`) doesn't end the tag; an apostrophe in an unquoted one (`don't`) opens
# nothing. Possessive, so a page with no closing `>` fails in one pass.
META = re.compile(r"""<meta\b(?:=\s*"[^"]*"|=\s*'[^']*'|[^>])*+>""", re.I)
ATTR = re.compile(r"""([^\s"'<>/=]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""")
CANONICAL = re.compile(r"<link[^>]+rel=[\"']canonical[\"'][^>]*>", re.I)
HREF = re.compile(r"href=[\"']([^\"']+)[\"']", re.I)


# The meta names whose `noindex` counts: every robot, the crawlers of engines IndexNow feeds (one request reaches them
# all, so a page hidden from any is sent to none), and Google's. IndexNow doesn't feed Google, but a page its author
# hides there is not one to announce elsewhere.
ROBOTS = frozenset({"robots", "googlebot", "bingbot", "msnbot", "yandex", "yandexbot", "seznambot", "naverbot", "yeti"})


HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)


def noindex(html: str) -> bool:
    """A robots meta tag (ROBOTS) says noindex (or `none`), whatever order its attributes come in."""
    cleaned = HTML_COMMENT.sub("", html)
    for tag in META.finditer(cleaned):
        attrs = {m.group(1).lower(): htmllib.unescape(next(v for v in m.group(2, 3, 4) if v is not None))
                 for m in ATTR.finditer(tag.group(0))}
        if attrs.get("name", "").strip().lower() not in ROBOTS:
            continue
        if set(re.split(r"[\s,]+", attrs.get("content", "").lower())) & {"noindex", "none"}:
            return True
    return False


def page_url(rel: Path, site: str) -> str:
    parts = rel.as_posix()
    if parts == "index.html":
        return f"{site}/"
    if parts.endswith("/index.html"):
        return f"{site}/{parts[: -len('index.html')]}"
    return f"{site}/{parts[: -len('.html')]}"


def urls(root: Path, site: str) -> list[str]:
    site = site.rstrip("/")
    site_parts = urlsplit(site)
    site_scheme = site_parts.scheme.lower()
    host = site_parts.netloc.lower()
    found: set[str] = set()
    for path in sorted(root.rglob("*.html")):
        rel = path.relative_to(root)
        if any(p.startswith(("_", ".")) for p in rel.parts[:-1]):
            continue
        if rel.as_posix() in ("404.html", "404/index.html"):
            continue
        html = path.read_text("utf-8", "replace")
        if not re.search(r"<html[\s>]", html, re.I) or noindex(html):
            continue
        url = page_url(rel, site)
        tag = CANONICAL.search(html)
        href = HREF.search(tag.group(0)) if tag else None
        if href:
            # A relative (`/x/`) or scheme-relative (`//host/x`) canonical is resolved against the page, so it is
            # submitted as the absolute URL IndexNow needs; scheme and host must match the site, fragments dropped.
            parts = urlsplit(urljoin(url, htmllib.unescape(href.group(1))))
            if parts.scheme.lower() != site_scheme or parts.netloc.lower() != host:
                continue
            url = parts._replace(scheme=site_scheme, netloc=parts.netloc.lower(), fragment="").geturl()
        found.add(url)
    return sorted(found)


class _HttpOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme.lower() not in ("http", "https"):
            raise urllib.error.URLError(f"refusing redirect to non-http(s) scheme: {newurl!r}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _build_http_opener() -> urllib.request.OpenerDirector:
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.ProxyHandler(),
        urllib.request.HTTPHandler(),
        urllib.request.HTTPSHandler(),
        _HttpOnlyRedirectHandler(),
        urllib.request.HTTPErrorProcessor(),
        urllib.request.HTTPDefaultErrorHandler(),
    ):
        opener.add_handler(handler)
    return opener


_OPENER = _build_http_opener()


def _get(url: str) -> str | None:
    # urlopen also opens file: and ftp:. IndexNow only ever fetches http(s).
    if urlsplit(url).scheme not in ("http", "https"):
        return None
    try:
        with _OPENER.open(urllib.request.Request(url, headers={"User-Agent": "argus-ci-indexnow"}), timeout=15) as r:
            data = r.read(MAX_KEY_BYTES + 1)
            if len(data) > MAX_KEY_BYTES:
                return None
            return data.decode("utf-8", "replace")
    except NET_ERRORS:  # URLError and TimeoutError are OSErrors
        return None


def submit(site: str, key: str, url_file: Path) -> bool:
    """True once IndexNow has accepted the URLs, or when there are none to send."""
    site = site.rstrip("/")
    url_list = [u for u in url_file.read_text().splitlines() if u]
    if not url_list:
        print("indexnow: no indexable pages")
        return True
    key_url = f"{site}/{key}.txt"
    # Deploys go live within seconds to a minute; a SPA fallback answers 200 with HTML, so compare the body.
    for _ in range(24):
        if (_get(key_url) or "").strip() == key:
            break
        time.sleep(5)
    else:
        print(f"::warning::indexnow: {key_url} isn't serving the key; nothing sent")
        return False
    sent = 0
    for start in range(0, len(url_list), MAX_URLS):
        batch = url_list[start:start + MAX_URLS]
        if not _post(site, key, key_url, batch):
            # The next deploy resends everything; IndexNow takes a URL sent twice.
            print(f"::warning::indexnow: {sent} of {len(url_list)} URL(s) accepted before a batch failed")
            return False
        sent += len(batch)
    return True


def _post(site: str, key: str, key_url: str, batch: list[str]) -> bool:
    """POST one batch of at most MAX_URLS. True when IndexNow accepted it."""
    # Checked here, where the URL is opened, so no caller can skip it: urlopen also opens file: and ftp:.
    if urlsplit(ENDPOINT).scheme not in ("http", "https"):
        print(f"::warning::indexnow: refusing a non-http(s) endpoint {ENDPOINT!r}")
        return False
    body = json.dumps({"host": urlsplit(site).netloc, "key": key, "keyLocation": key_url, "urlList": batch}).encode()
    req = urllib.request.Request(ENDPOINT, data=body, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with _OPENER.open(req, timeout=30) as r:
            status = r.status
    except urllib.error.HTTPError as e:
        status = e.code
    except NET_ERRORS as e:
        print(f"::warning::indexnow: request failed: {e!r}")
        return False
    # 200 accepted; 202 accepted while IndexNow still checks the key.
    if status in (200, 202):
        print(f"indexnow: {len(batch)} URL(s) accepted ({status})")
        return True
    print(f"::warning::indexnow: {status} for {len(batch)} URL(s)")
    return False


def main(argv: list[str]) -> int:
    match argv:
        case ["key", root, key]:
            if not re.fullmatch(r"[A-Za-z0-9-]{8,128}", key):
                print("::error::indexnow: a key is 8-128 letters, digits or dashes")
                return 1
            (Path(root) / f"{key}.txt").write_text(key)
        case ["urls", root, site]:
            print("\n".join(urls(Path(root), site)))
        case ["submit", site, key, url_file]:
            # 3: not sent. The action reads it to retry on the next deploy; it never fails the job.
            return 0 if submit(site, key, Path(url_file)) else 3
        case _:
            print(__doc__)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
