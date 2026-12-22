"""One shared httpx client per web service (TMDB, Sonarr, Radarr), made the first time it is needed.

`httpx.get(...)` builds a new client (TLS set-up and a new connection) for every call; a shared client keeps its connection
open for the next one. Each service has its own client so nothing is shared between hosts. Callers still pass the full address,
headers, params and timeout on every request, so what is sent is the same as before. A client never keeps cookies (httpx.get
didn't either). Plain code, not endpoints; tests replace `make` or look at `_CLIENTS`."""
from __future__ import annotations

import threading
from http.cookiejar import DefaultCookiePolicy

import httpx

_CLIENTS: dict = {}
_LOCK = threading.Lock()


def make() -> httpx.Client:
    c = httpx.Client()
    c.cookies.jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))  # keeps no cookies, as a one-off httpx.get kept none
    return c


def client(service: str) -> httpx.Client:
    """The shared client of a service ("tmdb", "sonarr", "radarr"), created under a lock the first time."""
    c = _CLIENTS.get(service)
    if c is None:
        with _LOCK:
            c = _CLIENTS.get(service)
            if c is None:
                c = _CLIENTS[service] = make()
    return c
