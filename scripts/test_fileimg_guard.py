"""/api/file sends only pictures and never the data folder's private files; /api/img refuses private addresses, huge or non-picture answers.
Run: python3 scripts/test_fileimg_guard.py  (PYTHONPATH=. if needed)"""
import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
tmp = tempfile.mkdtemp()
os.environ["DATA_DIR"] = os.path.join(tmp, "data")
os.environ["TV_DIR"] = os.path.join(tmp, "tv")
os.environ["BACKUP_DIR"] = os.path.join(tmp, "covers")
for d in ("data/auth", "data/push", "data/stills", "tv", "covers"):
    os.makedirs(os.path.join(tmp, d), exist_ok=True)

import httpx  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from app import assetroutes, cacheroutes, settings  # noqa: E402

fails = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)


def mk(rel, data=b"x"):
    p = os.path.join(tmp, rel)
    with open(p, "wb") as f:
        f.write(data)
    return p


check("DATA is the temp folder", os.path.realpath(settings.DATA) == os.path.realpath(os.path.join(tmp, "data")))
check("a still in data is sent", assetroutes.file_allowed(mk("data/stills/a.jpg")) is not None)
check("a picture in TV Shows is sent", assetroutes.file_allowed(mk("tv/b.PNG")) is not None)
check("a picture in the backup folder is sent", assetroutes.file_allowed(mk("covers/c.webp")) is not None)
check("login secret refused", assetroutes.file_allowed(mk("data/auth/secret")) is None)
check("password file refused", assetroutes.file_allowed(mk("data/auth/password.json")) is None)
check("settings.json refused", assetroutes.file_allowed(mk("data/settings.json")) is None)
check("a picture under auth refused", assetroutes.file_allowed(mk("data/auth/x.png")) is None)
check("a picture under push refused", assetroutes.file_allowed(mk("data/push/x.png")) is None)
check("a text file in TV Shows refused", assetroutes.file_allowed(mk("tv/notes.txt")) is None)
check("outside the folders refused", assetroutes.file_allowed(mk("outside.jpg")) is None)
check("../ out of data refused", assetroutes.file_allowed(os.path.join(tmp, "data/stills/../../outside.jpg")) is None)
os.symlink(os.path.join(tmp, "data/auth/secret"), os.path.join(tmp, "data/stills/link.jpg"))
check("a link to the secret refused", assetroutes.file_allowed(os.path.join(tmp, "data/stills/link.jpg")) is None)

for u, want in (("http://127.0.0.1/a.jpg", False), ("http://10.0.0.5/a.jpg", False), ("http://192.168.1.2:8989/a", False),
                ("http://169.254.169.254/latest", False), ("http://[::1]/a", False), ("http://[::ffff:127.0.0.1]/a", False),
                ("http://localhost/a", False), ("ftp://93.184.216.34/a", False), ("file:///etc/passwd", False), ("http:///a", False),
                ("https://93.184.216.34/a.jpg", True)):
    check(f"public_address({u}) is {want}", cacheroutes.public_address(u) is want)


def run(handler, url):
    cacheroutes._IMG_CLIENT = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)
    try:
        return asyncio.run(cacheroutes._fetch_public(url))
    except HTTPException as e:
        return e.status_code
    finally:
        pass


ok = lambda req: httpx.Response(200, headers={"content-type": "image/jpeg"}, content=b"jpegdata")
check("a public picture is fetched", run(ok, "https://93.184.216.34/a.jpg") == b"jpegdata")
check("a private address is refused", run(ok, "http://10.0.0.5/a.jpg") == 400)
redir = lambda req: httpx.Response(302, headers={"location": "http://127.0.0.1:8989/secret"}) if req.url.host == "93.184.216.34" else ok(req)
check("a redirect to a private address is refused", run(redir, "https://93.184.216.34/a") == 400)
loop = lambda req: httpx.Response(302, headers={"location": "https://93.184.216.34/again"})
check("a redirect loop stops", run(loop, "https://93.184.216.34/a") == 400)
check("not a picture is refused", run(lambda r: httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html>"), "https://93.184.216.34/a") == 400)
big = lambda r: httpx.Response(200, headers={"content-type": "image/png"}, content=b"0" * (cacheroutes.IMG_MAX_BYTES + 1))
check("over the size cap is refused", run(big, "https://93.184.216.34/a") == 400)
check("an upstream error says unavailable", run(lambda r: httpx.Response(500), "https://93.184.216.34/a") == 424)

print("FAILED: " + ", ".join(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
