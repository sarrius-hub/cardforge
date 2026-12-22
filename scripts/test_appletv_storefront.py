"""Apple TV plugin: the storefronts are tried in order, and the next one is used when one finds nothing. No network: httpx.get is replaced."""
import sys, types
sys.path.insert(0, "external-plugins/appletv")
import httpx
import plugin as P

P._api = types.SimpleNamespace(UA={}, norm=lambda s: s)
PAGE = '"utscf":"u","caller":"web","sf":"1","v":"1","pfm":"web","locale":"en" "utsk":"k"'
HAVE = {"au"}
calls = []


class Resp:
    def __init__(self, url, code=200):
        self.url, self.status_code, self.text = url, code, PAGE

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("x", request=httpx.Request("GET", self.url), response=httpx.Response(self.status_code))

    def json(self):
        return {"data": {"episodes": [{"id": "e1", "title": "A", "seasonNumber": 1, "episodeNumber": 1}], "totalEpisodeCount": 1}}


def fake_get(url, **kw):
    calls.append(url)
    sf = url.split("tv.apple.com/")[1].split("/")[0]
    return Resp(url, 200 if sf in HAVE or sf == "api" else 404)


P.httpx.get = fake_get
fails = 0


def check(name, ok):
    global fails
    print(("ok    " if ok else "FAIL  ") + name)
    fails += not ok


P.APPLE_SFS = ("us", "au")
eps = P.apple_episodes("umc.cmc.x1")
check("US finds nothing (404): the Australian storefront is used", len(eps) == 1 and any("/au/show/" in c for c in calls))
HAVE.add("us"); calls.clear(); P._apple_eps.clear(); P._apple_params.clear()
P.apple_episodes("umc.cmc.x2")
check("US has the show: Australia is not asked", not any("/au/" in c for c in calls))
HAVE.clear(); P._apple_eps.clear(); P._apple_params.clear()
try:
    P.apple_episodes("umc.cmc.x3"); check("neither has it: an error is raised", False)
except httpx.HTTPError:
    check("neither has it: an error is raised", True)
print("apple storefront:", "all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
