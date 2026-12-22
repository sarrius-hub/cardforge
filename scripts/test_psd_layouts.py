"""PSDs with alternative title layouts (Left / Center / Right Titles groups, all switched on): python3 scripts/test_psd_layouts.py
Uses stand-in layer objects; no PSD file."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import psdimport  # noqa: E402

fails = []


def check(label, got, want=True):
    if got != want:
        fails.append(label)
        print("FAIL", label, "\n   got ", got, "\n   want", want)


class L:
    def __init__(self, name, kind="type", visible=True, kids=None):
        self.name, self.kind, self.visible, self.kids = name, kind, visible, kids or []

    def is_group(self): return self.kind == "group"
    def is_visible(self): return self.visible
    def __iter__(self): return iter(self.kids)
    def descendants(self):
        for k in self.kids:
            yield k
            if k.is_group():
                yield from k.descendants()


def texts(*names, **kw): return [L(n) for n in names]


def group(name, *names, **kw): return L(name, "group", kw.get("visible", True), texts(*names))


T = ("Title", "season", "episode")
psd = L("root", "group", True, [L("Gradients", "group", True, [L("Left Gradient", "smartobject")]),
                                 group("Right Titles", *T), group("Center Titles", *T), group("Left Titles", *T)])
alts = psdimport.alternative_groups(psd)
check("three layouts, bottom to top", [psdimport._layout_label(g) for g in alts], ["Left", "Center", "Right"])
psd.kids[1].visible = False  # a layout that is switched off in the PSD (Fallout's saved state) is still a layout
check("a switched-off group is still a layout", len(psdimport.alternative_groups(psd)), 3)
psd.kids = psd.kids[:2]
check("one group is not an alternative", psdimport.alternative_groups(psd), [])
psd2 = L("root", "group", True, [group("A", "Title", "season"), group("B", "Title", "episode")])
check("different text sets are not alternatives", psdimport.alternative_groups(psd2), [])


# switched-off layers: what the import asks about (psdimport.switched_off)
class P(L):
    def __init__(self, name, kind="pixel", visible=True, kids=None, size=(100, 100)):
        super().__init__(name, kind, visible, kids)
        self.width, self.height = size
        self.parent = None


def adopt(parent):
    for k in parent.kids:
        k.parent = parent
        adopt(k)
    return parent


class Root(P):
    size = (1280, 720)

    def __init__(self, kids):
        super().__init__("root", "group", True, kids)
        self.root = True

    def descendants(self):
        for k in self.kids:
            yield k
            if k.is_group():
                yield from k.descendants()


grp = P("Old stuff", "group", False, [P("a"), P("b")])
root = adopt(Root([P("Sparks"), P("Hidden text", "type", False), P("Sparks 2", visible=False), grp,
                   P("Left Titles", "group", True, [P("Title", "type"), P("season", "type")]),
                   P("Right Titles", "group", False, [P("Title", "type"), P("season", "type")]),
                   P("Right Gradient", "pixel", False)]))
from psd_tools import PSDImage  # noqa: E402
orig = PSDImage.open
PSDImage.open = staticmethod(lambda path: root)
try:
    items = psdimport.switched_off("x")
    labels = sorted(i["label"] for i in items)
    check("the other title layout and its gradient are not asked about", labels, ["Hidden text", "Old stuff", "Sparks 2"])
    check("a group says how many layers it holds", next(i for i in items if i["label"] == "Old stuff")["hint"].startswith("A group of 2 layers"))
finally:
    PSDImage.open = orig

print("FAILED" if fails else "OK: psd layouts")
sys.exit(1 if fails else 0)
