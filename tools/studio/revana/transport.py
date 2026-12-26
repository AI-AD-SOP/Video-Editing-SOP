"""THE ONLY module in tools/ that opens network connections (reviewed allow-list: tests/test_persistence_and_cli.py).

Rules enforced here, not just documented:
  * HTTPS only.
  * Authorization headers are sent ONLY to the configured auth hosts (each provider's registry) and never
    follow a redirect (a redirect on an authenticated JSON call is refused).
  * Media downloads go only to allow-listed result hosts, WITHOUT Authorization (Revana's own content address needs
    the key: it is sent to that auth host only and dropped on the redirect to the file), with redirects followed only to
    allow-listed hosts, a size cap and an atomic temp-file write.
  * Transport errors say whether the request may have been SENT (ambiguous for billable submissions) or certainly
    was not (connection could not be opened).
  * Nothing here logs headers, bodies or URLs with query strings.
"""

import json
import os
import socket
import ssl
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from ..errors import StudioError


class TransportError(StudioError):
    """sent: False = certainly not sent; None = unknown (may have reached the server)."""

    def __init__(self, code, message, sent=None):
        super().__init__(code, message)
        self.sent = sent


def host_allowed(url, hosts):
    h = (urlparse(url).hostname or "").lower()
    return any(h == x or h.endswith("." + x) for x in hosts)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise TransportError("REDIRECT_REFUSED", f"authenticated request was redirected (HTTP {code}); refused",
                             sent=True)


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, hosts):
        super().__init__()
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://") or not host_allowed(newurl, self.hosts):
            raise TransportError("REDIRECT_TO_UNTRUSTED_HOST", "download redirected to a host that is not allow-listed",
                                 sent=True)
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            new.headers.pop("Authorization", None)
            new.unredirected_hdrs.pop("Authorization", None)
        return new


class HttpTransport:
    """Real HTTPS transport. Tests use a fake with the same two methods."""

    def __init__(self, auth_hosts, result_hosts, timeout=60):
        self.auth_hosts, self.result_hosts, self.timeout = tuple(auth_hosts), tuple(result_hosts), timeout
        self.ctx = ssl.create_default_context()

    def request_json(self, method, url, *, key=None, body=None, multipart=None, timeout=None):
        """Returns (http_status, parsed_json_or_None, raw_text_prefix). Raises TransportError."""
        if not url.startswith("https://"):
            raise TransportError("NOT_HTTPS", "only https URLs are allowed", sent=False)
        if key is not None and not host_allowed(url, self.auth_hosts):
            raise TransportError("UNTRUSTED_AUTH_HOST", "refusing to send credentials to a non-provider host", sent=False)
        headers = {"Accept": "application/json", "User-Agent": "ai-ad-studio/1.0"}
        data = None
        if multipart is not None:
            data, ctype = _multipart(multipart)
            headers["Content-Type"] = ctype
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if key is not None:
            headers["Authorization"] = f"Bearer {key}"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=self.ctx), _NoRedirect())
        try:
            with opener.open(req, timeout=timeout or self.timeout) as r:
                raw = r.read(5_000_000)
                status = r.status
        except urllib.error.HTTPError as e:
            raw, status = e.read(200_000), e.code
        except TransportError:
            raise
        except urllib.error.URLError as e:
            reason = getattr(e, "reason", e)
            sent = False if isinstance(reason, (ConnectionRefusedError, socket.gaierror)) else None
            raise TransportError("NETWORK", f"network error ({type(reason).__name__})", sent=sent)
        except (socket.timeout, TimeoutError):
            raise TransportError("TIMEOUT", "no response before the timeout", sent=None)
        try:
            return status, json.loads(raw.decode("utf-8")), raw[:300].decode("utf-8", "replace")
        except (ValueError, UnicodeDecodeError):
            return status, None, raw[:300].decode("utf-8", "replace")

    # ------------------------------------------------ Phase 10 (OpenAI API + official Sign in with ChatGPT plan usage)
    def request_form(self, url, fields, *, timeout=None):
        """Form-encoded POST to an allow-listed auth host (OAuth token / revocation endpoints). No Authorization
        header, no redirects. Returns (status, json_or_None, text_prefix)."""
        from urllib.parse import urlencode
        if not url.startswith("https://") or not host_allowed(url, self.auth_hosts):
            raise TransportError("UNTRUSTED_AUTH_HOST", "token endpoint host is not allow-listed", sent=False)
        req = urllib.request.Request(url, data=urlencode(fields).encode(), method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded",
                                              "Accept": "application/json", "User-Agent": "ai-ad-studio/1.0"})
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=self.ctx), _NoRedirect())
        try:
            with opener.open(req, timeout=timeout or self.timeout) as r:
                raw, status = r.read(1_000_000), r.status
        except urllib.error.HTTPError as e:
            raw, status = e.read(200_000), e.code
        except TransportError:
            raise
        except urllib.error.URLError as e:
            reason = getattr(e, "reason", e)
            sent = False if isinstance(reason, (ConnectionRefusedError, socket.gaierror)) else None
            raise TransportError("NETWORK", f"network error ({type(reason).__name__})", sent=sent)
        except (socket.timeout, TimeoutError):
            raise TransportError("TIMEOUT", "no response before the timeout", sent=None)
        try:
            return status, json.loads(raw.decode("utf-8")) if raw.strip() else {}, raw[:300].decode("utf-8", "replace")
        except (ValueError, UnicodeDecodeError):
            return status, None, raw[:300].decode("utf-8", "replace")

    def request_stream(self, url, *, key, body, timeout=None, max_bytes=20_000_000):
        """Authenticated JSON POST answered by a server-sent event stream (stream:true). Returns
        (http_status, events, text_prefix). An interrupted stream raises TransportError("STREAM_INTERRUPTED",
        sent=True). An HTTP error returns its JSON body as the only event."""
        if not url.startswith("https://") or not host_allowed(url, self.auth_hosts):
            raise TransportError("UNTRUSTED_AUTH_HOST", "refusing to send credentials to a non-provider host", sent=False)
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Accept": "text/event-stream",
                                              "User-Agent": "ai-ad-studio/1.0", "Authorization": f"Bearer {key}"})
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=self.ctx), _NoRedirect())
        try:
            r = opener.open(req, timeout=timeout or self.timeout)
        except urllib.error.HTTPError as e:
            raw = e.read(200_000)
            try:
                return e.code, [json.loads(raw.decode("utf-8"))], raw[:300].decode("utf-8", "replace")
            except (ValueError, UnicodeDecodeError):
                return e.code, [], raw[:300].decode("utf-8", "replace")
        except TransportError:
            raise
        except urllib.error.URLError as e:
            reason = getattr(e, "reason", e)
            sent = False if isinstance(reason, (ConnectionRefusedError, socket.gaierror)) else None
            raise TransportError("NETWORK", f"network error ({type(reason).__name__})", sent=sent)
        except (socket.timeout, TimeoutError):
            raise TransportError("TIMEOUT", "no response before the timeout", sent=None)
        events, size, data = [], 0, []
        try:
            with r:
                for line in r:
                    size += len(line)
                    if size > max_bytes:
                        raise TransportError("TOO_LARGE", "stream exceeds the size cap", sent=True)
                    s = line.decode("utf-8", "replace").rstrip("\r\n")
                    if s.startswith("data:"):
                        data.append(s[5:].strip())
                    elif s == "" and data:
                        events.append(_sse_event("\n".join(data)))
                        data = []
                if data:
                    events.append(_sse_event("\n".join(data)))
                status = r.status
        except TransportError:
            raise
        except (socket.timeout, TimeoutError, OSError) as e:
            raise TransportError("STREAM_INTERRUPTED", f"stream interrupted ({type(e).__name__})", sent=True)
        return status, [e for e in events if e is not None], ""

    def put_file(self, url, content, headers, *, timeout=300):
        """Send one file to a presigned upload link on an allow-listed host. No Authorization, no redirects."""
        if not url.startswith("https://") or not host_allowed(url, self.result_hosts):
            raise TransportError("UNTRUSTED_UPLOAD_HOST", "upload host is not allow-listed", sent=False)
        req = urllib.request.Request(url, data=content, method="PUT", headers=headers)
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=self.ctx), _NoRedirect())
        try:
            with opener.open(req, timeout=timeout) as r:
                return r.status
        except urllib.error.HTTPError as e:
            raise TransportError("UPLOAD_FAILED", f"upload refused (HTTP {e.code})", sent=True)
        except (urllib.error.URLError, OSError) as e:
            raise TransportError("UPLOAD_FAILED", f"upload failed ({type(e).__name__})", sent=None)

    def download(self, url, dest: Path, *, max_bytes, timeout=None, key=None):
        """Stream a result file to dest (atomic). Returns bytes written. `key` only for an auth host; it is never
        forwarded to the host a redirect points to."""
        if not url.startswith("https://") or not host_allowed(url, self.result_hosts):
            raise TransportError("UNTRUSTED_RESULT_HOST", "result URL host is not allow-listed", sent=False)
        if key is not None and not host_allowed(url, self.auth_hosts):
            raise TransportError("UNTRUSTED_AUTH_HOST", "refusing to send credentials to a non-provider host", sent=False)
        req = urllib.request.Request(url, method="GET", headers={"User-Agent": "ai-ad-studio/1.0"})
        if key is not None:
            req.add_unredirected_header("Authorization", f"Bearer {key}")
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=self.ctx),
                                             _SafeRedirect(self.result_hosts))
        tmp = dest.with_name(dest.name + ".part")
        n = 0
        try:
            with opener.open(req, timeout=timeout or self.timeout) as r, open(tmp, "wb") as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    n += len(chunk)
                    if n > max_bytes:
                        raise TransportError("TOO_LARGE", f"download exceeds {max_bytes} bytes", sent=True)
                    f.write(chunk)
                f.flush()
                os.fsync(f.fileno())
        except (urllib.error.URLError, socket.timeout, TimeoutError, TransportError) as e:
            tmp.unlink(missing_ok=True)
            if isinstance(e, TransportError):
                raise
            raise TransportError("DOWNLOAD_FAILED", f"download failed ({type(e).__name__})", sent=True)
        os.replace(tmp, dest)
        return n


def _sse_event(payload):
    if payload == "[DONE]":
        return None
    try:
        return json.loads(payload)
    except ValueError:
        return {"type": "_unparseable"}


def _multipart(fields):
    import uuid
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        if isinstance(value, tuple):  # (filename, bytes, content_type)
            fn, content, ctype = value
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{fn}"\r\n'
                         f"Content-Type: {ctype}\r\n\r\n".encode() + content + b"\r\n")
        else:
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    return b"".join(parts) + f"--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def loopback_callback(port, path, *, timeout=300):
    """Phase 10 (Sign in with ChatGPT): wait for ONE OAuth redirect on http://127.0.0.1:<port><path> (the documented
    loopback redirect; never 'localhost'). Listens on 127.0.0.1 only, stops after one matching request, never logs
    the callback URL (it carries the authorization code). Returns the query parameters."""
    import http.server
    import time
    from urllib.parse import parse_qs, urlparse
    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            u = urlparse(self.path)
            if u.path != path:
                self.send_response(404)
                self.end_headers()
                return
            result.update({k: v[0] for k, v in parse_qs(u.query).items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<html><body><h3>Sign-in received. You can close this tab and return to the studio."
                             b"</h3></body></html>")

        def log_message(self, *args):
            return

    srv = http.server.HTTPServer(("127.0.0.1", int(port)), Handler)
    srv.timeout = 1
    end = time.monotonic() + timeout
    try:
        while not result and time.monotonic() < end:
            srv.handle_request()
    finally:
        srv.server_close()
    if not result:
        raise TransportError("LOGIN_TIMEOUT", "no sign-in callback was received", sent=False)
    return result


__all__ = ["HttpTransport", "TransportError", "host_allowed", "loopback_callback"]
