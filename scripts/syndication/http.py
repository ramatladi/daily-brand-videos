"""Bounded HTTPS requests. Neither credentials nor signed URLs belong in logs."""
import http.client
import json
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit, urlencode


class Failure(Exception):
    """A fixed error code safe for the public job log."""


def require(condition, code):
    if not condition:
        raise Failure(code)


def allow(url, *domains):
    parsed = urlsplit(url)
    require(parsed.scheme == "https" and parsed.hostname and parsed.port in (None, 443)
            and not parsed.username and not parsed.password and not parsed.fragment
            and any(parsed.hostname == domain or (domain.startswith(".") and parsed.hostname.endswith(domain))
                    for domain in domains), "unexpected-upload-host")
    return url


def multipart(fields, files):
    boundary = secrets.token_hex(24)
    parts = []
    for name, value in fields.items():
        require(re.fullmatch(r"[a-zA-Z0-9_.-]+", name), "invalid-field-name")
        part_type = "Content-Type: application/json\r\n" if name == "json" else ""
        parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n{part_type}\r\n'
                      f'{value}\r\n').encode())
    for name, path in files.items():
        mime = "image/jpeg" if path.suffix == ".jpg" else "video/mp4"
        parts.extend([(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
                       f'filename="{path.name}"\r\nContent-Type: {mime}\r\n\r\n').encode(), path, b"\r\n"])
    parts.append(f"--{boundary}--\r\n".encode())
    length = sum(p.stat().st_size if isinstance(p, Path) else len(p) for p in parts)

    def chunks():
        for part in parts:
            if isinstance(part, Path):
                with part.open("rb") as fp:
                    while data := fp.read(1024 * 1024):
                        yield data
            else:
                yield part
    return chunks(), {"Content-Length": str(length), "Content-Type": f"multipart/form-data; boundary={boundary}"}


def request(method, url, *, token=None, headers=None, data=None, form=None, files=None, raw=None,
            as_bytes=False, ok=None, with_headers=False):
    """Retry transient reads only. Never replay an uncertain write or follow a redirect."""
    parsed = urlsplit(url)
    allow(url, parsed.hostname)
    headers = {"User-Agent": "DailyBrandVideos/1.0", **(headers or {})}
    if token:
        headers["Authorization"] = "Bearer " + token
    if files is not None:
        raw, mime_headers = multipart(form or {}, files)
        headers.update(mime_headers)
    elif form is not None:
        raw = urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif data is not None:
        raw = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    elif isinstance(raw, Path):
        headers["Content-Length"] = str(raw.stat().st_size)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    tries = 3 if method in ("GET", "HEAD") else 1
    for attempt in range(tries):
        stream = None
        conn = http.client.HTTPSConnection(parsed.hostname, timeout=120 if method != "GET" else 20,
                                           blocksize=1024 * 1024)
        try:
            if isinstance(raw, Path):
                stream = raw.open("rb")
            conn.request(method, path, body=stream or raw, headers=headers)
            resp = conn.getresponse()
            if resp.status in (408, 429, 500, 502, 503, 504) and attempt + 1 < tries:
                delay = resp.getheader("Retry-After", "")
                time.sleep(min(int(delay), 15) if delay.isdigit() else 2 ** attempt)
                continue
            require(resp.status in (ok or range(200, 300)), f"http-{resp.status}")
            buf = resp.read(4_194_305)
            require(len(buf) <= 4_194_304, "response-too-large")
            try:
                value = buf if as_bytes else json.loads(buf) if buf.strip() else {}
            except (ValueError, UnicodeError):
                raise Failure("invalid-response") from None
            return (value, resp.headers) if with_headers else value
        except (OSError, http.client.HTTPException):
            if attempt + 1 >= tries:
                raise Failure("connection-error") from None
            time.sleep(2 ** attempt)
        finally:
            if stream:
                stream.close()
            conn.close()
