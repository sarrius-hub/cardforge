"""Optional password for CardForge (Settings → Access, or the Access step of setup).

With no password the app is open to anyone who can reach it (as it always was). With one, every /api call needs a session:
log in with the password and CardForge sets a signed, HTTP-only cookie. Nothing here needs more than the standard library.

- The password is stored as a salted scrypt hash in DATA_DIR/auth/password.json; the cookie-signing secret is random, in
  DATA_DIR/auth/secret. Neither is ever returned, logged or committed.
- A session cookie is `expiry.nonce.signature`, and the signature also covers a short fingerprint of the stored hash, so
  changing or removing the password logs every device out.
- Wrong passwords are slowed down and limited (10 a minute per address).
- Forgot it? Start the container once with RESET_PASSWORD=1: the password is removed (the app is open again), then set a new one.
- Optional "No password on my home network" (Settings → Access, off by default, only with a password set): a request counts as
  home only if it comes from a private or loopback address AND carries none of the headers a proxy or tunnel adds
  (CF-Connecting-IP, X-Forwarded-For, Forwarded, and a few like them). Anything else, or anything odd, asks for the password.
- The Sonarr and Radarr webhooks (/api/hooks/sonarr and /api/hooks/radarr, each protected by its own key) and /api/health stay reachable, so imports still arrive.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import threading
import time

from fastapi import APIRouter, Body, HTTPException, Request, Response

from . import settings

router = APIRouter()

COOKIE = "cf_session"
LIFETIME = 30 * 86400
# reachable without a session (the page and its files, which hold no data, are never behind it)
PUBLIC = ("/api/health", "/api/auth/status", "/api/auth/login", "/api/hooks/sonarr", "/api/hooks/radarr", "/api/setup/status", "/api/setup/verify")
_fails: dict = {}
_LOCK = threading.Lock()


def _dir() -> str:
    d = os.path.join(settings.DATA, "auth")
    os.makedirs(d, exist_ok=True)
    return d


def _pw_file() -> str:
    return os.path.join(settings.DATA, "auth", "password.json")


def enabled() -> bool:
    return os.path.isfile(_pw_file())


def _read() -> dict | None:
    try:
        with open(_pw_file(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)


def _secret() -> bytes:
    p = os.path.join(_dir(), "secret")
    try:
        with open(p, "rb") as f:
            s = f.read()
        if len(s) >= 32:
            return s
    except OSError:
        pass
    s = secrets.token_bytes(32)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(s)
    return s


def set_password(password: str) -> None:
    salt = secrets.token_bytes(16)
    data = {"salt": base64.b64encode(salt).decode(), "hash": base64.b64encode(_hash(password, salt)).decode(), "n": 16384, "r": 8, "p": 1}
    tmp = _pw_file() + ".part"
    _dir()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, _pw_file())


def remove_password() -> None:
    try:
        os.remove(_pw_file())
    except OSError:
        pass


def check(password: str) -> bool:
    d = _read()
    if not d:
        return False
    try:
        want = base64.b64decode(d["hash"])
        return hmac.compare_digest(_hash(password or "", base64.b64decode(d["salt"])), want)
    except (KeyError, ValueError):
        return False


def _fingerprint() -> str:
    d = _read() or {}
    return hashlib.sha256((d.get("hash") or "").encode()).hexdigest()[:12]


def make_session() -> str:
    body = f"{int(time.time()) + LIFETIME}.{secrets.token_hex(8)}"
    sig = hmac.new(_secret(), f"{body}.{_fingerprint()}".encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def session_ok(token: str | None) -> bool:
    try:
        exp, nonce, sig = (token or "").split(".")
        want = hmac.new(_secret(), f"{exp}.{nonce}.{_fingerprint()}".encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, want) and int(exp) > time.time()
    except ValueError:
        return False


# Headers that only a proxy or tunnel (Cloudflare, a reverse proxy) adds. Any of them means the request did not come straight
# from a device on the home network, even though the connection itself arrives from a private address (the tunnel reaches the
# container from the Docker bridge).
PROXY_HEADERS = ("cf-connecting-ip", "cf-connecting-ipv6", "cf-ray", "cf-visitor", "x-forwarded-for", "forwarded", "x-real-ip", "true-client-ip")


def _home_file() -> str:
    return os.path.join(settings.DATA, "auth", "home.json")


def home_on() -> bool:
    """The Settings → Access switch (off unless turned on)."""
    try:
        with open(_home_file(), encoding="utf-8") as f:
            return json.load(f).get("on") is True
    except (OSError, ValueError, AttributeError):
        return False


def set_home(on: bool) -> None:
    _dir()
    tmp = _home_file() + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"on": bool(on)}, f)
    os.replace(tmp, _home_file())


def is_home(request) -> bool:
    """True only for a direct request from a private or loopback address with no proxy headers. Missing or odd data = False."""
    try:
        if any(h in request.headers for h in PROXY_HEADERS):
            return False
        host = request.client.host if request.client else ""
        ip = ipaddress.ip_address(host)
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return ip.is_private or ip.is_loopback
    except (ValueError, AttributeError):
        return False


def open_here(request) -> bool:
    """A password is set, but this request needs none: the home-network switch is on and the request is from home."""
    return enabled() and home_on() and is_home(request)


def blocked(path: str, cookies, request=None) -> bool:
    """True when this /api call needs a login it doesn't have."""
    if not (enabled() and path.startswith("/api/") and path not in PUBLIC) or session_ok(cookies.get(COOKIE)):
        return False
    return not (request is not None and open_here(request))


def has_session(request) -> bool:
    """A password is set AND this request carries a valid login cookie. Unlike blocked(), neither "no password" nor the
    home-network switch counts: used for the few actions that can bring code to life (see pluginroutes.py)."""
    return enabled() and session_ok(request.cookies.get(COOKIE))


def attach(response: Response, request: Request) -> None:
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "") == "https"
    response.set_cookie(COOKIE, make_session(), max_age=LIFETIME, httponly=True, samesite="lax", secure=secure, path="/")


def reset_if_asked() -> None:
    """RESET_PASSWORD=1 at start removes the password (for someone who has forgotten it)."""
    if os.environ.get("RESET_PASSWORD", "").strip() in ("1", "true", "yes") and enabled():
        remove_password()
        print("CardForge: RESET_PASSWORD was set, so the password has been removed. Set a new one in Settings → Access, and remove RESET_PASSWORD.", flush=True)


def _limited(client: str) -> bool:
    now = time.time()
    with _LOCK:
        recent = [t for t in _fails.get(client, []) if now - t < 60]
        _fails[client] = recent
        return len(recent) >= 10


def _client(request: Request) -> str:
    return request.client.host if request.client else "?"


@router.get("/api/auth/status")
def api_auth_status(request: Request):
    return {"enabled": enabled(), "logged_in": (not enabled()) or session_ok(request.cookies.get(COOKIE)) or open_here(request),
            "home_network": home_on(), "at_home": is_home(request), "session": enabled() and session_ok(request.cookies.get(COOKIE))}


@router.put("/api/auth/home")
def api_auth_home(body: dict = Body(...)):
    """body: {on}. The "No password on my home network" switch; only means anything while a password is set."""
    if not enabled():
        raise HTTPException(400, "Set a password first.")
    set_home(body.get("on") is True)
    return {"ok": True, "home_network": home_on()}


@router.post("/api/auth/login")
def api_auth_login(request: Request, response: Response, body: dict = Body(...)):
    if not enabled():
        return {"ok": True}
    c = _client(request)
    if _limited(c):
        raise HTTPException(429, "Too many wrong passwords. Wait a minute and try again.")
    if not check(str(body.get("password") or "")):
        with _LOCK:
            _fails.setdefault(c, []).append(time.time())
        time.sleep(0.5)
        raise HTTPException(401, "That isn't the right password.")
    attach(response, request)
    return {"ok": True}


@router.post("/api/auth/logout")
def api_auth_logout(response: Response):
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.put("/api/auth/password")
def api_auth_password(request: Request, response: Response, body: dict = Body(...)):
    """body: {password, current?}. Sets or changes the password (changing it needs the current one). Logs this browser in."""
    new = str(body.get("password") or "")
    if len(new) < 8:
        raise HTTPException(400, "Use at least 8 characters.")
    if len(new) > 200:
        raise HTTPException(400, "That password is too long.")
    if enabled() and not check(str(body.get("current") or "")):
        raise HTTPException(403, "The current password isn't right.")
    set_password(new)
    attach(response, request)
    return {"ok": True}


@router.delete("/api/auth/password")
def api_auth_password_remove(response: Response, body: dict = Body(default={})):
    """Removes the password (the app is open again); needs the current one."""
    if enabled() and not check(str(body.get("current") or "")):
        raise HTTPException(403, "The current password isn't right.")
    remove_password()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}
