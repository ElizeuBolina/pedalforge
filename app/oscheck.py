"""Stops the app with a clear message on Windows older than 10.

PySide6 (Qt 6) needs Windows 10 or 11: on Windows 7, 8 or 8.1 its DLLs fail to load and
the app would just not open. This runs before PySide6 is imported, so it uses only the
standard library (ctypes MessageBoxW) and its own t(), not app.i18n (which needs Qt). The
installer refuses those systems too (MinVersion in release/installer.iss); this covers the
portable .zip and the source code.
"""
import sys

NAMES = {(6, 0): "Vista", (6, 1): "7", (6, 2): "8", (6, 3): "8.1"}


def _lang():
    """The app's language setting ("pt", "en", or "" for Windows'), as app.i18n would choose it."""
    try:
        from . import settings
        code = settings.load()["language"]
    except Exception:
        code = ""
    if code in ("pt", "en"):
        return code
    try:
        import ctypes
        primary = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
        return "pt" if primary == 0x16 else "en"        # LANG_PORTUGUESE
    except Exception:
        return "en"


def t(pt, en):
    return pt if _lang() == "pt" else en


def require_windows10():
    """Shows a message box and exits on Windows < 10; does nothing elsewhere."""
    if sys.platform != "win32":
        return
    ver = sys.getwindowsversion()
    if ver.major >= 10:
        return
    name = NAMES.get((ver.major, ver.minor), f"{ver.major}.{ver.minor}")
    text = t(f"O PedalForge precisa do Windows 10 ou 11.\n\n"
             f"Este computador está com o Windows {name}, onde a biblioteca de interface que o "
             f"PedalForge usa (Qt 6) não funciona. Atualize o Windows para usar o PedalForge.",
             f"PedalForge needs Windows 10 or 11.\n\n"
             f"This computer runs Windows {name}, where the interface library PedalForge uses "
             f"(Qt 6) does not work. Update Windows to use PedalForge.")
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "PedalForge", 0x10)   # MB_ICONERROR
    except Exception:
        print(text, file=sys.stderr)
    sys.exit(1)
