"""Check font: which characters in a show's episode titles a template's font can't draw (the ones render._fix can't swap
for a plain letter or a plainer punctuation mark either), and what could stand in for them. Nothing here talks to Sonarr or
the web: main.py gives it the titles. A replacement the user accepts is kept in the template as `char_map`
({"&": "and"}) and applied to the title text by render.render, before the font is asked for anything."""
import unicodedata

from . import render


def title_uses(recipe: dict) -> list[tuple[str, str]]:
    """(font name, letter case) for everything on the card that shows the episode title: the title, its stacked layers
    (they follow the title's case) and any other text whose words include {title}."""
    out = []
    t = recipe.get("title") or {}
    if t.get("font"):
        case = t.get("case") or ("upper" if t.get("caps") else "")
        out.append((t["font"], case))
        out += [(u.get("font") or t["font"], case) for u in t.get("under", []) if not u.get("hidden")]
    for x in recipe.get("texts", []):
        if not x.get("hidden") and x.get("font") and "{title}" in (x.get("text") or ""):
            out.append((x["font"], x.get("case") or ("upper" if x.get("caps") else "")))
    return list(dict.fromkeys(out))


def _font(name: str):
    path = render.resolve_font(name)
    return render._font(path, 100) if path else None


def _drawn(text: str, font, case: str) -> bool:
    """True when the font draws all of the text as it is (after the template's letter case, and render._fix's swaps that
    keep the letter; an accent it has to drop counts as not drawn)."""
    s = render.recase(text, {"case": case})
    return not render._fix(s, font)[2]


def apply_char_map(text: str, char_map) -> str:
    """The title with the template's accepted replacements made (one character each)."""
    if not text or not isinstance(char_map, dict) or not char_map:
        return text
    return "".join(str(char_map[c]) if c in char_map and isinstance(char_map[c], str) else c for c in text)


def candidates(ch: str) -> list[str]:
    """What could stand in for a character, best first: "and" for &, its other letter case, its base letter (then that
    letter's other case)."""
    out = []
    if ch == "&":
        out.append("and")
    out += [v for v in (ch.swapcase(), ch.upper(), ch.lower()) if v != ch]
    base = unicodedata.normalize("NFD", ch)[:1]
    if base and base != ch and unicodedata.category(base).startswith("L"):
        out += [base, base.swapcase()]  # the plain letter, then its other case (a font with capitals only)
    return list(dict.fromkeys(out))


def check(recipe: dict, titles: list[dict]) -> list[dict]:
    """titles: [{"show", "code", "title"}]. Answers, per font the title uses:
    {"font", "found", "chars": [{"ch", "code", "suggest", "mapped", "eps": [{"show", "code", "title"}]}]}.
    `suggest` is the first stand-in the font (every readable font the title uses) can draw, or None; `mapped` is what the
    template already replaces it with. A font that isn't installed (or can't be read) lists no characters."""
    uses = title_uses(recipe)
    cmap = recipe.get("char_map") if isinstance(recipe.get("char_map"), dict) else {}
    fonts: dict = {}  # name -> (font object or None, set of cases it's used in)
    for name, case in uses:
        fonts.setdefault(name, [_font(name), set()])[1].add(case)
    seen: dict = {}  # char -> [font names that lack it]
    per: dict = {n: {} for n in fonts}  # font -> char -> [episodes]
    for n, (f, cases) in fonts.items():
        if f is None or render._cmap(f) is None:
            continue
        ok: dict = {}
        for t in titles:
            for ch in dict.fromkeys(t["title"] or ""):
                if ch.isspace() or ch in "|\r\n" or ord(ch) < 32 or unicodedata.category(ch) == "Cf":  # Cf: soft hyphen, zero-width marks
                    continue
                if ch not in ok:
                    ok[ch] = all(_drawn(ch, f, c) for c in cases)
                if not ok[ch]:
                    per[n].setdefault(ch, []).append({"show": t["show"], "code": t["code"], "title": t["title"]})
                    seen.setdefault(ch, [])
                    if n not in seen[ch]:
                        seen[ch].append(n)

    def suggest(ch):
        for cand in candidates(ch):
            if all(_drawn(cand, fonts[n][0], c) for n in fonts if fonts[n][0] is not None and render._cmap(fonts[n][0]) is not None for c in fonts[n][1]):
                return cand
        return None
    sug = {ch: suggest(ch) for ch in seen}
    out = []
    for n, (f, cases) in fonts.items():
        found = f is not None and render._cmap(f) is not None
        out.append({"font": n, "found": found, "chars": [
            {"ch": ch, "code": "U+%04X" % ord(ch), "suggest": sug[ch], "mapped": cmap.get(ch), "eps": eps}
            for ch, eps in sorted(per[n].items(), key=lambda kv: -len(kv[1]))]})
    return out

