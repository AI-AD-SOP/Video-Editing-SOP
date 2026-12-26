"""The local dashboard web server (Phase 11). Reviewed network module: listens on 127.0.0.1 ONLY.

Security (docs/production/DASHBOARD_SECURITY.md):
  * binds 127.0.0.1 (never 0.0.0.0); Host must be 127.0.0.1:<port> or localhost:<port> (DNS-rebinding defence);
  * owner session from a ONE-TIME launch link (consumed on first use, expires after 2 minutes) -> HttpOnly,
    SameSite=Strict cookie; nothing secret is kept in the URL afterwards or in browser storage;
  * every state-changing request: POST + matching Origin + per-session CSRF header + an idempotency key;
  * unauthenticated API/media requests are refused; sessions expire (8 h) and can be revoked;
  * media: only files registered in the database / manifests / inspection records, resolved inside the studio
    (symlinks and path escapes refused), with HTTP Range support for seeking; no directory listing;
  * static UI files from a fixed list; JSON responses only; the UI renders all text as text.
An OWNER session exists only when the owner started the dashboard in their own interactive terminal (or, in an
isolated synthetic studio, with --synthetic-owner). Otherwise the dashboard is view-only.
"""

import http.server
import json
import mimetypes
import os
import re
import secrets
import socketserver
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import human
from ..errors import StudioError
from . import api, tasks

STATIC = Path(__file__).parent / "static"
STATIC_FILES = {"/": "index.html", "/app.js": "app.js", "/style.css": "style.css"}
SESSION_SECONDS = 8 * 3600
MAX_UPLOAD = 1024 * 1024 * 1024
MAX_JSON = 2 * 1024 * 1024


class DashboardState:
    def __init__(self, studio_factory, *, port, owner, synthetic, root):
        self.studio_factory, self.port, self.owner, self.synthetic, self.root = studio_factory, port, owner, synthetic, root
        self.sessions = {}
        self.launch_tokens = {}
        self.stop = threading.Event()
        self.lock = threading.Lock()

    def new_launch_token(self):
        tok = secrets.token_urlsafe(32)
        self.launch_tokens[tok] = time.time() + 120
        return tok

    def consume_launch(self, tok):
        with self.lock:
            exp = self.launch_tokens.pop(tok, None)
        if not exp or exp < time.time():
            return None
        sid = secrets.token_urlsafe(32)
        s = {"id": sid, "csrf": secrets.token_urlsafe(32), "expires": time.time() + SESSION_SECONDS,
             "owner": self.owner, "synthetic": self.synthetic}
        self.sessions[sid] = s
        if self.owner:
            human.register_browser_session(sid, operator=os.environ.get("USERNAME", "owner"), expires_at=s["expires"],
                                           synthetic=self.synthetic)
        return s

    def session(self, sid):
        s = self.sessions.get(sid or "")
        if not s or s["expires"] < time.time():
            self.sessions.pop(sid or "", None)
            return None
        s["expires_in_minutes"] = int((s["expires"] - time.time()) / 60)
        return s

    def revoke(self, sid):
        self.sessions.pop(sid, None)
        human.revoke_browser_session(sid)


def make_handler(state):
    class H(http.server.BaseHTTPRequestHandler):
        server_version = "AIAdStudioDashboard/1.0"
        sys_version = ""

        def log_message(self, fmt, *args):       # never log URLs (launch tokens) or bodies
            return

        # ------------------------------------------------------------- plumbing
        def _host_ok(self):
            return self.headers.get("Host") in (f"127.0.0.1:{state.port}", f"localhost:{state.port}")

        def _origin_ok(self):
            return self.headers.get("Origin") in (f"http://127.0.0.1:{state.port}", f"http://localhost:{state.port}")

        def _cookie_sid(self):
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == "studio_session":
                    return v
            return None

        def _send(self, code, body=b"", ctype="application/json; charset=utf-8", headers=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; media-src 'self'; "
                                                        "style-src 'self'; script-src 'self'; connect-src 'self'; "
                                                        "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, code, obj):
            self._send(code, json.dumps(obj, default=str, ensure_ascii=False).encode("utf-8"))

        def _err(self, code, error, message):
            self._json(code, {"error": error, "message": message})

        def _auth(self):
            s = state.session(self._cookie_sid())
            if s is None:
                self._err(401, "NOT_SIGNED_IN", "open the dashboard from the link printed by `studio dashboard`")
            return s

        def _studio(self):
            return state.studio_factory()

        # ------------------------------------------------------------- GET
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):  # noqa: C901 - flat routing table
            if not self._host_ok():
                return self._err(400, "BAD_HOST", "unexpected Host header")
            u = urlparse(self.path)
            path = u.path
            if path == "/launch":
                tok = (parse_qs(u.query).get("t") or [""])[0]
                s = state.consume_launch(tok)
                if s is None:
                    return self._send(403, b"This launch link was already used or has expired. Run `studio dashboard` "
                                      b"again.", "text/plain; charset=utf-8")
                return self._send(303, b"", headers={"Location": "/", "Set-Cookie":
                                                    f"studio_session={s['id']}; HttpOnly; SameSite=Strict; Path=/"})
            if path in STATIC_FILES:
                f = STATIC / STATIC_FILES[path]
                ctype = {"html": "text/html", "js": "text/javascript", "css": "text/css"}[f.suffix[1:]]
                return self._send(200, f.read_bytes(), ctype + "; charset=utf-8")
            s = self._auth()
            if s is None:
                return
            studio = self._studio()
            try:
                if path.startswith("/media/"):
                    return self._media(studio, path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                return self._json(200, self._get_api(studio, s, path, q))
            except StudioError as e:
                return self._err(400, e.code, str(e))
            except KeyError as e:
                return self._err(404, "NOT_FOUND", f"not found: {e}")
            finally:
                studio.close()

        def _get_api(self, studio, s, path, q):
            parts = [p for p in path.split("/") if p]
            if parts[:1] != ["api"]:
                raise KeyError(path)
            p = parts[1:]
            if p == ["session"]:
                return {"owner_actions": s["owner"], "synthetic": s["synthetic"], "csrf": s["csrf"],
                        "studio": "isolated synthetic studio" if s["synthetic"] else "studio",
                        "expires_in_minutes": s.get("expires_in_minutes")}
            if p == ["home"]:
                return api.home(studio)
            if p == ["tasks"]:
                return {"tasks": tasks.list_tasks(studio, q.get("project"), limit=100)}
            if p == ["spending"]:
                return api.spending(studio)
            if p == ["models"]:
                return api.models(studio)
            if len(p) == 3 and p[:2] == ["models", "conversation"]:
                return api.conversation(studio, p[2])
            if p == ["knowledge"]:
                return api.knowledge(studio)
            if p == ["settings"]:
                return api.settings(studio, s)
            if len(p) == 2 and p[0] == "projects":
                return api.project(studio, p[1])
            if len(p) == 3 and p[0] == "projects" and p[2] == "plan":
                return api.plan_view(studio, p[1])
            if len(p) == 3 and p[0] == "projects" and p[2] == "final":
                return api.final_view(studio, p[1])
            if len(p) == 4 and p[0] == "projects" and p[2] == "segments":
                return api.segment_view(studio, p[1], int(p[3]))
            raise KeyError(path)

        # ------------------------------------------------------------- media (registered files only, Range)
        def _media(self, studio, path):
            parts = [p for p in path.split("/") if p][1:]
            f = resolve_media(studio, parts)
            if f is None:
                return self._err(404, "NOT_FOUND", "not a registered media file")
            size = f.stat().st_size
            ctype = api.MEDIA_EXT.get(f.suffix.lower()) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            rng = self.headers.get("Range")
            start, end = 0, size - 1
            code = 200
            if rng:
                m = re.match(r"bytes=(\d*)-(\d*)$", rng.strip())
                if not m or (not m.group(1) and not m.group(2)):
                    return self._send(416, b"", headers={"Content-Range": f"bytes */{size}"})
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                if start >= size or end < start:
                    return self._send(416, b"", headers={"Content-Range": f"bytes */{size}"})
                end = min(end, size - 1)
                code = 206
            length = end - start + 1
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if code == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            if parts and parts[0] in ("export", "export-report"):
                self.send_header("Content-Disposition", f'attachment; filename="{f.name}"')
            self.end_headers()
            if self.command == "HEAD":
                return
            with open(f, "rb") as fh:
                fh.seek(start)
                left = length
                while left > 0:
                    chunk = fh.read(min(1 << 20, left))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                        return
                    left -= len(chunk)

        # ------------------------------------------------------------- POST (mutations)
        def do_POST(self):  # noqa: C901
            if not self._host_ok():
                return self._err(400, "BAD_HOST", "unexpected Host header")
            if not self._origin_ok():
                return self._err(403, "BAD_ORIGIN", "cross-site request refused")
            s = self._auth()
            if s is None:
                return
            if not secrets.compare_digest(self.headers.get("X-CSRF-Token") or "", s["csrf"]):
                return self._err(403, "CSRF", "missing or wrong CSRF token; reload the page")
            u = urlparse(self.path)
            parts = [p for p in u.path.split("/") if p]
            studio = self._studio()
            try:
                if parts[:1] == ["api"] and len(parts) == 5 and parts[1] == "projects" and parts[3] == "upload":
                    return self._upload(studio, s, parts[2], parts[4])
                n = int(self.headers.get("Content-Length") or 0)
                if n > MAX_JSON:
                    return self._err(413, "TOO_LARGE", "request too large")
                try:
                    req = json.loads(self.rfile.read(n) or b"{}")
                    if not isinstance(req, dict):
                        raise ValueError
                except ValueError:
                    return self._err(400, "BAD_JSON", "invalid JSON")
                return self._json(200, self._post_api(studio, s, parts, req))
            except StudioError as e:
                return self._err(400, e.code, str(e))
            except (KeyError, ValueError) as e:
                return self._err(404, "NOT_FOUND", f"not found: {e}")
            finally:
                studio.close()

        def _post_api(self, studio, s, parts, req):
            p = parts[1:] if parts[:1] == ["api"] else None
            if p is None:
                raise KeyError("/".join(parts))
            if p == ["session", "revoke"]:
                state.revoke(s["id"])
                return {"revoked": True}
            if p == ["projects"]:
                return api.create_project(studio, s, req)
            if len(p) == 3 and p[0] == "tasks" and p[2] == "cancel":
                return api.cancel_task(studio, s, p[1], req)
            if len(p) >= 3 and p[0] == "projects":
                pid = p[1]
                if p[2:] == ["feedback"]:
                    return api.save_feedback(studio, s, pid, req)
                if p[2:] == ["plan", "decision"]:
                    return api.decide_plan(studio, s, pid, req)
                if p[2:] == ["tasks"]:
                    return api.enqueue_project_task(studio, s, pid, req)
                if p[2:] == ["assemble"]:
                    return api.request_assembly(studio, s, pid, req)
                if p[2:] == ["production"]:
                    return api.set_production(studio, s, pid, req)
                if len(p) == 5 and p[2] == "final":
                    fn = {"approve": api.approve_final, "request-changes": api.request_final_changes,
                          "export": api.export_final}.get(p[4])
                    if fn and re.match(r"^ASM-\d{6}$", p[3]):
                        return fn(studio, s, pid, p[3], req)
                if len(p) == 5 and p[2] == "assets" and p[4] == "decision":
                    return api.decide_asset(studio, s, pid, p[3], req)
                if len(p) == 5 and p[2] == "segments":
                    idx = int(p[3])
                    action = {"approve": api.approve_segment, "request-changes": api.request_segment_changes,
                              "tasks": api.enqueue_segment_task, "accept-observation": api.accept_observation}.get(p[4])
                    if action:
                        return action(studio, s, pid, idx, req)
            raise KeyError("/".join(parts))

        def _upload(self, studio, s, project_id, role):
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_UPLOAD:
                return self._err(413, "TOO_LARGE", "file missing or larger than 1 GB")
            name = api.safe_filename(self.headers.get("X-Filename"))
            pdir = api._pdir(studio, project_id)
            inbox = pdir / "inputs" / ".incoming"
            inbox.mkdir(parents=True, exist_ok=True)
            tmp = inbox / f"{secrets.token_hex(8)}.part"
            left = n
            with open(tmp, "wb") as fh:
                while left > 0:
                    chunk = self.rfile.read(min(1 << 20, left))
                    if not chunk:
                        break
                    fh.write(chunk)
                    left -= len(chunk)
            if left:
                tmp.unlink(missing_ok=True)
                return self._err(400, "INCOMPLETE", "upload interrupted")
            req = {"action_key": self.headers.get("X-Action-Key"), "purpose": self.headers.get("X-Purpose") or ""}
            return self._json(200, api.upload_asset(studio, s, project_id, role, name, tmp, req))
    return H


def _inside(path, base):
    try:
        rp, rb = Path(os.path.realpath(path)), Path(os.path.realpath(base))
    except OSError:
        return False
    return (rp == rb or rb in rp.parents) and rp.is_file() and not Path(path).is_symlink()


def resolve_media(studio, parts):
    """Map /media/... to a REGISTERED file inside the studio, or None."""
    root = Path(studio.root)
    try:
        kind = parts[0]
        if kind == "version" and len(parts) == 4:
            project, idx, v = parts[1], int(parts[2]), int(parts[3])
            seg = studio.segments.get(project, idx)
            ver = studio.segments.version(seg, v)
            if ver is None:
                return None
            f = studio.segments.abs_path(ver["file_path"])
            return f if _inside(f, root / "projects" / project) else None
        if kind == "asset" and len(parts) == 3:
            pdir = api._pdir(studio, parts[1])
            man = json.loads((pdir / "assets" / "manifest.json").read_text(encoding="utf-8"))
            a = next((x for x in man["assets"] if x["asset_id"] == parts[2]), None)
            if a is None:
                return None
            f = pdir / a["path"]
            return f if f.suffix.lower() in api.MEDIA_EXT and _inside(f, pdir) else None
        if kind == "frame" and len(parts) == 5:
            from ..inspection.engine import latest_summary
            project, idx, v, fid = parts[1], int(parts[2]), int(parts[3]), parts[4]
            s = latest_summary(studio, project, idx, v)
            mdir = root / s["frames"]["manifest"] / "frames"
            man = json.loads((mdir / "manifest.json").read_text(encoding="utf-8"))
            fr = next((x for x in man["frames"] if x["id"] == fid), None)
            if fr is None:
                return None
            f = mdir / fr["file"]
            return f if _inside(f, root / "projects" / project) else None
        if kind in ("assembly", "join", "export", "export-report") and len(parts) >= 3:
            project = parts[1]
            api._pdir(studio, project)
            if kind == "assembly" and len(parts) == 3 and re.match(r"^ASM-\d{6}$", parts[2]):
                row = studio.conn.execute("SELECT output_ref FROM assemblies WHERE uid=? AND project=?",
                                          (parts[2], project)).fetchone()
                f = root / row["output_ref"] if row and row["output_ref"] else None
                return f if f and _inside(f, root / "projects" / project / "delivery") else None
            if kind == "join" and len(parts) == 4 and re.match(r"^ASM-\d{6}$", parts[2]):
                row = studio.conn.execute("SELECT qc_json FROM assemblies WHERE uid=? AND project=?",
                                          (parts[2], project)).fetchone()
                pv = [x for x in json.loads((row or {"qc_json": None})["qc_json"] or "{}").get("previews", [])
                      if x.get("file") and Path(x["file"]).name == parts[3]]
                f = root / pv[0]["file"] if pv else None
                return f if f and _inside(f, root / "projects" / project / "delivery") else None
            if kind in ("export", "export-report") and len(parts) == 3 and re.match(r"^EXP-\d{6}$", parts[2]):
                row = studio.conn.execute("SELECT file_ref, report_ref FROM delivery_exports WHERE uid=? AND project=?",
                                          (parts[2], project)).fetchone()
                if not row:
                    return None
                f = root / (row["file_ref"] if kind == "export" else row["report_ref"])
                return f if _inside(f, root / "outputs" / project) else None
            return None
        if kind == "preview" and len(parts) == 4:
            project, idx, v = parts[1], int(parts[2]), int(parts[3])
            row = studio.conn.execute("SELECT result_json FROM inspection_runs WHERE project=? AND segment_index=? AND "
                                      "version_no=? AND analyzer='transition' ORDER BY id DESC LIMIT 1",
                                      (project, idx, v)).fetchone()
            if not row:
                return None
            f = root / json.loads(row["result_json"])["preview"]
            return f if _inside(f, root / "projects" / project) else None
    except (StudioError, ValueError, KeyError, TypeError, OSError, json.JSONDecodeError):
        return None
    return None


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def worker_loop(state):
    """Local worker: leased claims with heartbeats, production advance for running projects, and the configured
    controller adapter (the manual queue unless live Claude Code use is separately authorized)."""
    import os
    import socket
    from ..controller import adapter as C
    from ..controller import production as P
    wid = f"dashboard:{socket.gethostname()}:{os.getpid()}:{secrets.token_hex(3)}"
    st = state.studio_factory()
    try:
        tasks.recover(st)
        while not state.stop.is_set():
            try:
                P.advance_all(st, actor=wid)
            except StudioError:
                pass
            t = tasks.claim_next(st, worker_id=wid)
            if t is not None:
                beat = threading.Event()

                def _hb(uid=t["uid"]):
                    hs = state.studio_factory()
                    try:
                        while not beat.wait(60):
                            if not tasks.heartbeat(hs, uid, wid):
                                break
                    finally:
                        hs.close()
                threading.Thread(target=_hb, daemon=True).start()
                try:
                    tasks.run_one(st, t)
                finally:
                    beat.set()
                continue
            try:
                ad = C.get_adapter(st)
                if ad.mode != "manual" and ad.process_next(st, worker_id=wid) is not None:
                    continue
            except StudioError:
                pass
            state.stop.wait(1.0)
    finally:
        st.close()


def start(studio_factory, *, port=8765, owner=False, synthetic=False, root=None, open_browser=True, output=print,
          run_worker=True):
    """Start the dashboard on 127.0.0.1. Returns (server, state, launch_url). Port conflicts try the next 10 ports."""
    last = None
    for p in range(port, port + 10):
        try:
            state = DashboardState(studio_factory, port=p, owner=owner, synthetic=synthetic, root=root)
            srv = _Server(("127.0.0.1", p), make_handler(state))
            break
        except OSError as e:
            last = e
    else:
        raise StudioError("PORT_IN_USE", f"no free local port near {port} ({last})")
    url = f"http://127.0.0.1:{state.port}/launch?t={state.new_launch_token()}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if run_worker:
        threading.Thread(target=worker_loop, args=(state,), daemon=True).start()
    if open_browser:
        webbrowser.open(url)
    output(f"Dashboard running at http://127.0.0.1:{state.port}/ ({'OWNER' if owner else 'view-only'} session"
           f"{', SYNTHETIC studio' if synthetic else ''}). "
           + ("Your browser was opened with a one-time sign-in link" if open_browser else
              f"Open this one-time sign-in link (valid 2 minutes, works once): {url}")
           + ". Press Ctrl+C here to stop.")
    return srv, state, url


__all__ = ["start", "resolve_media", "make_handler", "DashboardState"]
