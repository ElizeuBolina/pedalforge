"""The app's language (pt or en): every text goes through t(pt, en). Setting "language": "" follows
Windows, "pt" or "en" forces it. It is set once at startup, before the screens are built (texts in
module-level tables are read on import), so changing it takes effect when the app opens again.
The loader's messages (loader/i18n.py: image building, flashing) follow the same language."""
import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator

LANGS = ("pt", "en")
_lang = None


def _loader_i18n():
    loader = str(Path(__file__).resolve().parent.parent / "loader")
    if loader not in sys.path:
        sys.path.insert(0, loader)
    import i18n as loader_i18n                   # loader/i18n.py (this module is app.i18n)
    return loader_i18n


def system_lang():
    name = QLocale.system().name().lower()
    if sys.platform == "darwin" and name in ("", "c", "posix"):
        # an .app opened from the Finder gets no LANG and Qt then reports the C locale: the loader
        # reads the system's language from AppleLocale instead
        return _loader_i18n().system_language()
    return "pt" if name.startswith("pt") else "en"


def set_lang(code):
    global _lang
    _lang = code if code in LANGS else system_lang()
    _loader_i18n().define(_lang)


def install_qt_translation(app):
    """Qt's own texts (standard buttons such as OK/Cancel/Yes, the macOS application menu) in the app's
    language: Qt's qtbase_pt_BR.qm, which PySide6 ships. True if installed."""
    if lang() != "pt":
        return False
    tr = QTranslator(app)
    if not tr.load("qtbase_pt_BR", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        return False
    app.installTranslator(tr)
    return True


def lang():
    if _lang is None:
        set_lang("")
    return _lang


def num(x, decimals=2):
    """A number as the language writes it: 238,10 / 10.952 in Portuguese, 238.10 / 10,952 in English."""
    s = f"{x:,.{decimals}f}"
    return s if lang() == "en" else s.translate(str.maketrans(",.", ".,"))


def t(pt, en):
    """The text in the current language: t("Próximo", "Next")."""
    return pt if lang() == "pt" else en
