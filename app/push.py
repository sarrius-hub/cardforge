"""Push notifications to the CardForge Home Screen app (Web Push, which iPhones support from iOS 16.4).

Each phone that turns notifications on gives CardForge a "subscription": an address at Apple's (or another
browser's) push service plus two keys. A message is encrypted for that phone (RFC 8291, aes128gcm) and posted
to the address with a signed token that proves it comes from this CardForge (VAPID, RFC 8292).
Everything is kept in DATA/push: the signing key (never in the repo), the subscriptions, and the Sonarr
webhook secret.
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import struct
import threading
import time
from urllib.parse import urlparse

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import settings

_LOCK = threading.Lock()


def _dir() -> str:
    d = os.path.join(settings.DATA, "push")
    os.makedirs(d, exist_ok=True)
    return d


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _read(name: str, default):
    try:
        with open(os.path.join(_dir(), name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(name: str, data):
    p = os.path.join(_dir(), name)
    with open(p + ".part", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(p + ".part", p)


# ---------------------------------------------------------------- keys
def _private_key() -> ec.EllipticCurvePrivateKey:
    """CardForge's own signing key, made on first use and kept in DATA/push/vapid.pem."""
    p = os.path.join(_dir(), "vapid.pem")
    with _LOCK:
        if not os.path.exists(p):
            key = ec.generate_private_key(ec.SECP256R1())
            with open(p, "wb") as f:
                f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
            os.chmod(p, 0o600)
        with open(p, "rb") as f:
            return serialization.load_pem_private_key(f.read(), None)


def _point(pub: ec.EllipticCurvePublicKey) -> bytes:
    return pub.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def public_key() -> str:
    """The key the page hands the browser when it subscribes (applicationServerKey)."""
    return b64u(_point(_private_key().public_key()))


def hook_secret() -> str:
    """The secret in the Sonarr webhook address, so only Sonarr (or whoever has the address) can call it."""
    s = _read("hook.json", {})
    if not s.get("key"):
        s = {"key": secrets.token_urlsafe(24)}
        _write("hook.json", s)
    return s["key"]


# ---------------------------------------------------------------- the two RFCs
def vapid_header(endpoint: str, subject: str, now: float | None = None) -> str:
    """Authorization header: a short-lived token signed with CardForge's key (RFC 8292)."""
    u = urlparse(endpoint)
    claims = {"aud": f"{u.scheme}://{u.netloc}", "exp": int((now or time.time()) + 12 * 3600), "sub": subject}
    head = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    body = b64u(json.dumps(claims, separators=(",", ":")).encode())
    key = _private_key()
    r, s = decode_dss_signature(key.sign(f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256())))
    sig = b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={head}.{body}.{sig}, k={b64u(_point(key.public_key()))}"


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(data: bytes, p256dh: str, auth: str, *, sender_key: ec.EllipticCurvePrivateKey | None = None,
            salt: bytes | None = None) -> bytes:
    """The message encrypted for one phone (RFC 8291, a single aes128gcm record). sender_key and salt are
    only passed in by tests; normally both are new for every message."""
    ua_public = unb64u(p256dh)
    auth_secret = unb64u(auth)
    as_key = sender_key or ec.generate_private_key(ec.SECP256R1())
    as_public = _point(as_key.public_key())
    salt = salt or os.urandom(16)
    shared = as_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public))
    ikm = _hkdf(auth_secret, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    record = AESGCM(cek).encrypt(nonce, data + b"\x02", None)  # \x02: the last (and only) record
    return salt + struct.pack("!IB", 4096, len(as_public)) + as_public + record


# ---------------------------------------------------------------- phones
def devices() -> list[dict]:
    return _read("subscriptions.json", [])


def subscribe(sub: dict, name: str, origin: str) -> dict:
    """Remember a phone (or browser). The same push address replaces its old entry."""
    ep, keys = sub.get("endpoint", ""), sub.get("keys") or {}
    if not ep.startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
        raise ValueError("Not a push subscription")
    with _LOCK:
        subs = [d for d in devices() if d["endpoint"] != ep]
        entry = {"id": secrets.token_hex(6), "endpoint": ep, "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]},
                 "name": (name or "Device")[:60], "origin": origin, "added": time.strftime("%Y-%m-%d %H:%M")}
        subs.append(entry)
        _write("subscriptions.json", subs)
    return entry


def remove(device_id: str = "", endpoint: str = "") -> bool:
    with _LOCK:
        subs = devices()
        keep = [d for d in subs if d["id"] != device_id and d["endpoint"] != endpoint]
        _write("subscriptions.json", keep)
    return len(keep) != len(subs)


def send(title: str, body: str, url: str = "/", tag: str = "", only: str = "") -> dict:
    """Send a notification to every phone (or just one, by id). Phones whose subscription has expired
    (the push service answers 404 or 410) are forgotten. Returns how many were sent and any errors."""
    payload = json.dumps({"title": title, "body": body, "url": url, "tag": tag}).encode()
    sent, errors = 0, []
    for d in devices():
        if only and d["id"] != only:
            continue
        origin = d.get("origin") or ""
        # the VAPID contact: the page the phone subscribed from (always https for push), else VAPID_SUBJECT, else a placeholder
        subject = origin if origin.startswith("https://") else (os.environ.get("VAPID_SUBJECT") or "mailto:admin@localhost")
        try:
            r = httpx.post(d["endpoint"], content=encrypt(payload, d["keys"]["p256dh"], d["keys"]["auth"]), timeout=20,
                           headers={"Authorization": vapid_header(d["endpoint"], subject), "TTL": "86400",
                                    "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
                                    "Urgency": "normal"})
        except httpx.HTTPError as ex:
            errors.append(f"{d['name']}: {type(ex).__name__}")
            continue
        if r.status_code in (404, 410):  # the phone turned notifications off, or the app was removed
            remove(device_id=d["id"])
            errors.append(f"{d['name']}: no longer subscribed (removed)")
        elif r.status_code >= 300:
            errors.append(f"{d['name']}: push service answered {r.status_code} {r.text[:120]}")
        else:
            sent += 1
    return {"sent": sent, "errors": errors}
