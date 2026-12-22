"""Test helper (not a test): the ten site and video-frame plugins are no longer in the image; they live in external-plugins/.
Tests that need them call load(app) after importing app.main: the folder is loaded as if built in (on unless switched off), so the
recorded baselines still compare equal. In CI the folder is copied to /tmp/external-plugins next to the test files."""
import os

IDS = ("appletv", "bbc", "cbs", "channel4", "disney", "hbomax", "paramount", "stan", "titlecards", "wikisimpsons")
# Plugins added after the baselines in test_imagesources.py were recorded: kept in external-plugins/ and tested by their own script, but left out of
# baseline() so those recorded values stay comparable.
NEW = ("pleximages",)
ALL = IDS + NEW


def folder() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(here, "..", "external-plugins"), os.path.join(here, "external-plugins")):
        if os.path.isdir(p):
            return os.path.abspath(p)
    raise SystemExit("external-plugins/ was not found next to the scripts")


_BASE = None


def baseline():
    """A temporary folder holding a copy of only the ten plugins in IDS (what the recorded baselines were made with)."""
    import shutil
    import tempfile
    global _BASE
    if _BASE and os.path.isdir(_BASE):
        return _BASE   # one copy per run
    d = _BASE = tempfile.mkdtemp(prefix="cfextbase_")
    for i in IDS:
        shutil.copytree(os.path.join(folder(), i), os.path.join(d, i), ignore=shutil.ignore_patterns("__pycache__", "data"))
    return d


def load(app, extra=()):
    """load_all with external-plugins/ (as built in), then DATA_DIR/plugins (added), then any extra (folder, where) pairs."""
    from app import plugins
    return plugins.load_all(app, [(baseline(), "built in"), (plugins.user_dir(), "added"), *extra])
