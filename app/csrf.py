"""Refuses a change that a web page on another site could have sent (plain code, no web framework needed).

A browser lets any page POST a simple form, a text/plain body or an upload to this address, with the visitor's own network
position, whether or not a password is set. What it cannot do is add a custom header such as X-CardForge without asking first
(a preflight, which CardForge never answers). So every non-GET request under /api must carry `X-CardForge: 1`; CardForge's own
page adds it in `api()` (app.js). A browser also says where a request comes from in `Sec-Fetch-Site`: when it is there it must be
`same-origin`. `none` (a request the visitor typed or bookmarked) is refused too: a page's own fetch is always `same-origin`, and
a plain address-bar visit is a GET, which this never looks at.

Not covered, on purpose: GET, HEAD and OPTIONS (they change nothing here), and `POST /api/hooks/sonarr` and `POST /api/hooks/radarr` (they cannot send the
header; they have their own ?key=). Log in and first-run setup are NOT exempt: the page's api() sends the header for them too.
"""
from __future__ import annotations

HEADER = "x-cardforge"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
EXEMPT = (("POST", "/api/hooks/sonarr"), ("POST", "/api/hooks/radarr"))
NOT_OWN_PAGE = "That request did not come from CardForge's own page, so it was refused."
OTHER_SITE = "That request came from another site, so it was refused."


def problem(headers) -> str | None:
    """Why this request (its headers) is not from CardForge's own page, or None when it is."""
    if headers.get(HEADER) != "1":
        return NOT_OWN_PAGE
    site = headers.get("sec-fetch-site")
    if site is not None and site != "same-origin":
        return OTHER_SITE
    return None


def needs_check(method: str, path: str) -> bool:
    """True for a change (not GET, HEAD or OPTIONS) to an /api address, except the exempt ones."""
    m = method.upper()
    return path.startswith("/api/") and m not in SAFE_METHODS and (m, path) not in EXEMPT
