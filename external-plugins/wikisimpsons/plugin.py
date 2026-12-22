"""Wikisimpsons (simpsonswiki.com) episode pictures, for any show whose title contains "simpsons". Its pictures report their real
sizes, so the core does not measure them again, and Download images never adds it by itself."""
import httpx

WIKI_API = "https://simpsonswiki.com/w/api.php"


def register(api):
    def stills(ctx, season, episode, title):
        out = []
        for page in (title, f"{title} (episode)"):
            r = httpx.get(WIKI_API, params={"action": "parse", "page": page, "prop": "images", "format": "json",
                                            "redirects": 1}, headers=api.UA, timeout=30)
            j = r.json()
            imgs = (j.get("parse") or {}).get("images") or []
            if not imgs:
                continue
            files = [i for i in imgs if i.lower().endswith((".png", ".jpg", ".jpeg"))][:8]
            if not files:
                continue
            r2 = httpx.get(WIKI_API, params={"action": "query", "titles": "|".join("File:" + f for f in files),
                                             "prop": "imageinfo", "iiprop": "url|size", "format": "json"},
                           headers=api.UA, timeout=30)
            for p in (r2.json().get("query") or {}).get("pages", {}).values():
                ii = (p.get("imageinfo") or [{}])[0]
                if ii.get("url") and (ii.get("width") or 0) >= 1280:
                    out.append(api.cand("wikisimpsons", ii["url"], f"Wikisimpsons {ii.get('width')}x{ii.get('height')}",
                                        ii.get("width", 0), ii.get("height", 0)))
            if out:
                break
        return out

    api.image_source(
        "wikisimpsons", "Wikisimpsons", stills, order=110,
        titles=("simpsons",), fields={"wikisimpsons": False},
        uses=lambda ctx: "simpsons" in ctx.title.lower(),  # the title alone decides; the saved setting never makes another show ask the wiki
        note_fields=False, auto_add=False, probe=False)
