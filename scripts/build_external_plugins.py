"""Builds one zip per plugin folder in external-plugins/: python3 scripts/build_external_plugins.py [OUTDIR]

Each zip is named <id>-<version>.zip and holds one top folder <id>/ with the plugin's files (never __pycache__, .pyc or a data/ folder).
OUTDIR defaults to /mnt/project-files/cardforge/plugins/ and is created if needed. The zips are the ones to give to Settings -> Plugins -> Add plugin.
Every zip is then checked with plugininstall.check_zip (the very check Add plugin makes); the script exits 1 when any fails.
Nothing in external-plugins/ or the app is changed."""
import json
import os
import sys
import tempfile
import zipfile

here = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(here, ".."))
SRC = os.path.join(ROOT, "external-plugins")
DEFAULT_OUT = "/mnt/project-files/cardforge/plugins/"
SKIP_SUFFIX = (".pyc", ".pyo")
STAMP = (2026, 1, 1, 0, 0, 0)   # fixed, so the same files always make the same zip


def build_one(pid: str, out: str) -> str:
    folder = os.path.join(SRC, pid)
    with open(os.path.join(folder, "plugin.json"), encoding="utf-8") as f:
        m = json.load(f)
    if m.get("id") != pid:
        raise SystemExit(f"{pid}: plugin.json says id {m.get('id')!r}, not the folder name.")
    version = str(m.get("version", "")).strip()
    if not version or any(c in version for c in "/\\ "):
        raise SystemExit(f"{pid}: plugin.json has no usable version.")
    path = os.path.join(out, f"{pid}-{version}.zip")
    tmp = path + ".part"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, names in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__" and not (root == folder and d == "data"))
            for n in sorted(names):
                p = os.path.join(root, n)
                if n.endswith(SKIP_SUFFIX) or os.path.islink(p):
                    continue
                arc = pid + "/" + os.path.relpath(p, folder).replace(os.sep, "/")
                info = zipfile.ZipInfo(arc, STAMP)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                with open(p, "rb") as f:
                    zf.writestr(info, f.read())
    os.replace(tmp, path)
    return path


def main(argv) -> int:
    out = argv[1] if len(argv) > 1 else DEFAULT_OUT
    os.makedirs(out, exist_ok=True)
    ids = sorted(n for n in os.listdir(SRC) if os.path.isfile(os.path.join(SRC, n, "plugin.json")))
    if not ids:
        print("No plugin folders in", SRC)
        return 1
    os.environ.setdefault("SETUP_CODE", "build")
    scratch = tempfile.mkdtemp(prefix="cfbuildplug_")
    os.environ["DATA_DIR"] = scratch
    sys.path.insert(0, ROOT)
    from app import plugininstall
    bad = 0
    try:
        for pid in ids:
            path = build_one(pid, out)
            stage = plugininstall.new_stage()
            try:
                _folder, got, rec = plugininstall.check_zip(path, stage)
                ok = got == pid
                note = "ok" if ok else f"id {got!r} differs from the folder"
            except plugininstall.Refused as ex:
                ok, note = False, "REFUSED: " + str(ex)
            finally:
                plugininstall.drop(stage)
            bad += not ok
            print(f"{'ok  ' if ok else 'FAIL'}  {os.path.basename(path)}  ({os.path.getsize(path)} bytes)  {note}")
    finally:
        import shutil
        shutil.rmtree(scratch, ignore_errors=True)
    print(f"{len(ids) - bad} of {len(ids)} zips pass Add plugin's check; written to {out}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
