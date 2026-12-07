"""ينشئ ملفات الإصدار في مجلد release لرفعها على GitHub Releases."""
import os
import sys
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from turbodm import __version__  # noqa: E402

SRC_ITEMS = [".github", "main.py", "turbodm", "extension", "tools", "README.md", "requirements.txt",
             "run.bat", "build.bat", "make_release.bat", "app.ico"]


def add_tree(z, path, arc_root):
    if os.path.isfile(path):
        z.write(path, os.path.join(arc_root, os.path.relpath(path, ROOT)))
        return
    for dp, dns, fns in os.walk(path):
        dns[:] = [d for d in dns if d != "__pycache__"]
        for fn in fns:
            full = os.path.join(dp, fn)
            z.write(full, os.path.join(arc_root, os.path.relpath(full, ROOT)))


def main():
    out = os.path.join(ROOT, "release")
    os.makedirs(out, exist_ok=True)
    src_zip = os.path.join(out, f"TurboDM-{__version__}-src.zip")
    with zipfile.ZipFile(src_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for item in SRC_ITEMS:
            p = os.path.join(ROOT, item)
            if os.path.exists(p):
                add_tree(z, p, "TurboDM")
    print("OK:", src_zip)

    dist = os.path.join(ROOT, "dist", "TurboDM")
    if os.path.isdir(dist):
        win_zip = os.path.join(out, f"TurboDM-{__version__}-win.zip")
        with zipfile.ZipFile(win_zip, "w", zipfile.ZIP_DEFLATED) as z:
            for dp, _, fns in os.walk(dist):
                for fn in fns:
                    full = os.path.join(dp, fn)
                    z.write(full, os.path.join("TurboDM", os.path.relpath(full, dist)))
            add_tree(z, os.path.join(ROOT, "extension"), "TurboDM")
        print("OK:", win_zip)
    else:
        print("تنبيه: لا توجد نسخة exe (شغّل build.bat أولاً لإنتاج ملف -win.zip)")


if __name__ == "__main__":
    main()
