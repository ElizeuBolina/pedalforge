# PyInstaller recipe for the release .exe ("Build exe.bat" or the release workflow).
#
#   python -m PyInstaller --noconfirm --clean pedalforge.spec   ->   dist\Loader Zoom\PedalForge.exe
#
# The folder keeps the name "Loader Zoom" and also has a "Loader Zoom.exe" (the same launcher):
# loaders 1.x update themselves only from a .zip with "Loader Zoom\Loader Zoom.exe" in it.
#
# On macOS the same command makes dist/PedalForge.app instead (no "Loader Zoom" copy: only
# Windows loaders update themselves), for the machine's own architecture.
#
# What goes in (see pedalforge_exe.py for why):
#   - Python and the libraries the project imports (found by analysing the project's modules);
#   - the project's own files as plain files under app\: only what git tracks in app\ (the
#     PySide6 app), loader\, g3\, g5\ and editshare\, without docs (except the effects map
#     the editor reads). Nothing from Zoom (updaters, firmware, Edit&Share files) and no IRs:
#     those are not in git.
# The project's modules are taken out of the frozen archive, so they run from app\ with
# their normal paths.
import subprocess
import sys
from pathlib import Path

ROOT = Path(SPECPATH)
MACOS = sys.platform == "darwin"
APP_DIRS = ["app", "loader", "g3", "g5", "editshare"]
KEEP_DOCS = {"g3/docs/g3_effects_map_2.10.md", "g5/docs/g5_effects_map_1.20.md"}   # read by app/effects.py

tracked = subprocess.run(["git", "ls-files", "--", *APP_DIRS], cwd=ROOT, capture_output=True, text=True,
                         check=True).stdout.splitlines()
files = [f for f in tracked if f in KEEP_DOCS or (f and "/docs/" not in f and not f.endswith(".md"))]
if not any(f.endswith("loader/core.py") for f in files):
    raise SystemExit("git ls-files did not list the loader: run this from the git repository")

datas = [(str(ROOT / f), str(Path("app") / Path(f).parent)) for f in files]
def module(f):
    """app/editor.py -> app.editor (a package); loader/core.py -> core (run from its folder)."""
    f = Path(f)
    if f.parts[0] == "app":
        return "app" if f.stem == "__init__" else "app." + f.stem
    return f.stem


app_modules = sorted({module(f) for f in files if f.endswith(".py")})
pathex = [str(ROOT)] + sorted({str(ROOT / Path(f).parent) for f in files
                               if f.endswith(".py") and not f.startswith("app/")})

a = Analysis(
    ["pedalforge_exe.py"],
    pathex=pathex,
    hiddenimports=app_modules,          # analysed only to find the libraries they need
    datas=datas,
    excludes=["matplotlib", "IPython", "pytest"],   # matplotlib: only the analysis scripts plot
)
a.pure = [m for m in a.pure if m[0] not in app_modules]       # they run from app\ instead

# Qt parts the app does not use (it uses QtCore, QtGui and QtWidgets only): ~50 MB less
QT_UNUSED = ("opengl32sw.dll", "Qt6Quick", "Qt6Qml", "Qt6Pdf", "Qt6Network", "Qt6VirtualKeyboard",
             "PySide6/translations", "plugins/imageformats/qpdf", "plugins/platforminputcontexts",
             "plugins/networkinformation", "plugins/tls")
if MACOS:                                                   # the same modules as frameworks
    QT_UNUSED += ("QtQuick", "QtQml", "QtPdf", "QtNetwork", "QtVirtualKeyboard")
QT_KEEP = ("translations/qtbase_pt_BR.qm",)                 # Qt's buttons in Portuguese (app/i18n.py)


def used(entry):
    dest = entry[0].replace(chr(92), "/")
    return dest.endswith(QT_KEEP) or not any(x in dest for x in QT_UNUSED)


a.binaries = [b for b in a.binaries if used(b)]
a.datas = [d for d in a.datas if used(d)]

pyz = PYZ(a.pure)


def mac_icon():
    """loader/make_icon.py's drawing on Apple's icon grid (824 of 1024 px, transparent around), as .icns."""
    import make_icon                                        # loader/ is on sys.path (below)
    from PIL import Image
    art = make_icon.draw().resize((824, 824), Image.LANCZOS)
    im = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    im.paste(art, (100, 100), art)
    path = Path(workpath) / "PedalForge.icns"
    im.save(path)
    return str(path)


if MACOS:
    sys.path.insert(0, str(ROOT / "loader"))
    from version import VERSION
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="PedalForge", console=False)
    coll = COLLECT(exe, a.binaries, a.datas, name="PedalForge")
    app = BUNDLE(coll, name="PedalForge.app", icon=mac_icon(), bundle_identifier="io.github.pedalforge",
                 version=VERSION, info_plist={"CFBundleDisplayName": "PedalForge",
                                              "CFBundleVersion": VERSION,
                                              "NSHighResolutionCapable": True,
                                              # macOS's own menu items (Services, Hide Others...) in the
                                              # user's language, not only the bundle's English
                                              "CFBundleAllowMixedLocalizations": True})
else:
    icon = str(ROOT / "loader" / "icon.ico")                # made by loader/make_icon.py
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="PedalForge", console=False, icon=icon)
    old = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Loader Zoom", console=False, icon=icon)
    coll = COLLECT(exe, old, a.binaries, a.datas, name="Loader Zoom")
