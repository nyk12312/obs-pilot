"""Shared plumbing for streaming-platform APIs: app credentials, OAuth login
on a local redirect, token storage and refresh, HTTP.

Credentials and tokens live in ~/.obs-pilot (override: OBS_PILOT_HOME),
outside the repo, readable only by the current Windows user. Nothing here
ever returns or logs a secret.
"""
import base64
import hashlib
import json
import os
import secrets
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HOME = Path(os.environ.get("OBS_PILOT_HOME", Path.home() / ".obs-pilot"))
APPS = HOME / "apps.json"
TOKENS = HOME / "tokens.json"
REDIRECT = os.environ.get("OBS_PILOT_REDIRECT", "http://localhost:3000/callback")
SECRET_KEYS = {"access_token", "refresh_token", "client_secret", "page_token", "id_token",
               "stream_key", "key", "api_url"}

_lock = threading.RLock()
_pending: dict[str, dict] = {}


class ApiError(Exception):
    pass


class NotSupported(ApiError):
    pass


# ---------- files ----------

def _restrict(p: Path):
    """Only the current user may read the file (removes inherited ACLs)."""
    if os.name == "nt":
        user = os.environ.get("USERNAME", "")
        subprocess.run(["icacls", str(p), "/inheritance:r", "/grant:r", f"{user}:F"],
                       capture_output=True)


def _load(p: Path) -> dict:
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8") or "{}")


def _save(p: Path, data: dict):
    HOME.mkdir(parents=True, exist_ok=True)
    new = not p.exists()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, p)
    if new:
        _restrict(p)


def apps_template(platforms) -> Path:
    """Create or extend apps.json with empty entries for every platform."""
    with _lock:
        data = _load(APPS)
        for p in platforms:
            entry = data.setdefault(p.name, {})
            for f in p.app_fields:
                entry.setdefault(f, "")
        data["_help"] = ("Fill the empty values per platform (see stream_platforms for where to get "
                         f"them). OAuth redirect URL to register in every developer console: {REDIRECT}")
        _save(APPS, data)
    return APPS


def app(name: str, fields=("client_id",)) -> dict:
    a = _load(APPS).get(name) or {}
    missing = [f for f in fields if not a.get(f)]
    if missing:
        raise ApiError(f"{name}: {', '.join(missing)} missing in {APPS}. Run stream_setup first.")
    return a


def token(name: str) -> dict | None:
    return _load(TOKENS).get(name)


def save_token(name: str, tok: dict):
    with _lock:
        data = _load(TOKENS)
        if tok is None:
            data.pop(name, None)
        else:
            data[name] = tok
        _save(TOKENS, data)


def mask(v):
    if isinstance(v, dict):
        return {k: ("***" if k in SECRET_KEYS and v[k] else mask(x)) for k, x in v.items()}
    if isinstance(v, list):
        return [mask(x) for x in v]
    return v


# ---------- http ----------

def http(method: str, url: str, *, params: dict | None = None, headers: dict | None = None,
         json_body=None, form: dict | None = None, data: bytes | None = None,
         want_headers: bool = False, timeout: int = 60):
    if params:
        q = {k: (json.dumps(v) if isinstance(v, (list, dict)) else v)
             for k, v in params.items() if v is not None}
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(q, doseq=False)
    h = dict(headers or {})
    body = data
    if json_body is not None:
        body = json.dumps(json_body).encode()
        h.setdefault("Content-Type", "application/json; charset=UTF-8")
    elif form is not None:
        body = urllib.parse.urlencode(form).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    req = urllib.request.Request(url, data=body, method=method.upper(), headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            hdrs = dict(r.headers)
            status = r.status
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", "replace")[:800]
        raise ApiError(f"HTTP {e.code} {method} {url.split('?')[0]}: {txt}") from None
    except urllib.error.URLError as e:
        raise ApiError(f"{method} {url.split('?')[0]}: {e.reason}") from None
    out = json.loads(raw) if raw[:1] in (b"{", b"[") else (raw.decode("utf-8", "replace") or None)
    if want_headers:
        return out, hdrs, status
    return out


# ---------- oauth ----------

def pkce(hex_challenge: bool = False) -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode()).digest()
    if hex_challenge:
        return verifier, digest.hex()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _redirect_parts():
    u = urllib.parse.urlparse(REDIRECT)
    return u.hostname, u.port or 80, u.path or "/"


def start_login(platform, wait: float = 120) -> str:
    """Open the consent page in the default browser and catch the redirect on
    localhost. Returns once the login finished or after `wait` seconds (the
    listener keeps running up to 10 minutes; check stream_platforms)."""
    name = platform.name
    a = app(name, platform.app_fields)
    if platform.key_auth:
        tok = platform.connect(a)
        tok["obtained_at"] = int(time.time())
        save_token(name, tok)
        return f"{platform.label}: connected"
    state = secrets.token_urlsafe(24)
    verifier, challenge = pkce(platform.hex_pkce) if platform.uses_pkce else (None, None)
    url = platform.authorize_url(a, REDIRECT, state, challenge)
    result: dict = {}
    done = threading.Event()
    host, port, path = _redirect_parts()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a_):
            pass

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            q = dict(urllib.parse.parse_qsl(u.query))
            if u.path != path or ("code" not in q and "error" not in q):
                self.send_response(404)
                self.end_headers()
                return
            if q.get("state") != state:
                msg, result["error"] = "State mismatch, login rejected.", "state mismatch"
            elif "error" in q:
                result["error"] = q.get("error_description") or q["error"]
                msg = f"Login failed: {result['error']}"
            else:
                try:
                    tok = platform.exchange(a, q["code"], REDIRECT, verifier)
                    tok["obtained_at"] = int(time.time())
                    tok.update(platform.after_login(tok) or {})
                    save_token(name, tok)
                    result["ok"] = True
                    msg = f"obs-pilot: {platform.label} connected. You can close this tab."
                except Exception as e:  # report, never leak the code
                    result["error"] = str(e)[:300]
                    msg = f"Login failed: {result['error']}"
            body = f"<html><body style='font-family:sans-serif'><h3>{msg}</h3></body></html>".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
            done.set()

    try:
        srv = HTTPServer((host if host != "localhost" else "127.0.0.1", port), H)
    except OSError as e:
        raise ApiError(f"port {port} busy ({e}); set OBS_PILOT_REDIRECT to another port "
                       "and register that URL in the developer console") from None
    srv.timeout = 1

    def serve():
        end = time.time() + 600
        while not done.is_set() and time.time() < end:
            srv.handle_request()
        srv.server_close()
        _pending.pop(name, None)

    _pending[name] = result
    threading.Thread(target=serve, daemon=True).start()
    webbrowser.open(url)
    done.wait(wait)
    if result.get("ok"):
        return f"{platform.label}: connected"
    if "error" in result:
        return f"{platform.label}: login failed: {result['error']}"
    return (f"{platform.label}: consent page opened, waiting for the user (up to 10 min). "
            "Check later with stream_platforms.")


def access(platform) -> dict:
    """Valid token for the platform, refreshed if it expires within 2 minutes."""
    with _lock:
        tok = token(platform.name)
        if not tok:
            raise ApiError(f"{platform.label}: not connected. Run stream_login('{platform.name}').")
        exp = tok.get("expires_at")
        if exp and exp - time.time() < 120:
            if not tok.get("refresh_token"):
                raise ApiError(f"{platform.label}: token expired. Run stream_login('{platform.name}').")
            new = platform.refresh(app(platform.name, platform.app_fields), tok)
            keep = {k: v for k, v in tok.items() if k not in new}
            tok = {**keep, **new, "obtained_at": int(time.time())}
            save_token(platform.name, tok)
        return tok


def expires(resp: dict) -> dict:
    """Normalise a token response."""
    out = {k: resp[k] for k in ("access_token", "refresh_token", "scope", "open_id") if k in resp}
    if resp.get("expires_in"):
        out["expires_at"] = int(time.time()) + int(resp["expires_in"])
    if isinstance(out.get("scope"), str):
        out["scope"] = [s for s in out["scope"].replace(",", " ").split() if s]
    return out
