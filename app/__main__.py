"""PedalForge app (PySide6): python -m app"""
import multiprocessing
import sys
from pathlib import Path

from . import oscheck
oscheck.require_windows10()               # before PySide6: on Windows < 10 its DLLs fail to load

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from . import i18n, settings
from .theme import QSS

ICON = Path(__file__).resolve().parent.parent / "loader" / "icon.ico"   # loader/make_icon.py


def main():
    multiprocessing.freeze_support()      # the CAB fit runs in worker processes (app/fitpool.py), also in the .exe
    i18n.set_lang(settings.load()["language"])   # before the screens' modules are imported
    from . import effects_page, extensions, library
    extensions.add_page(i18n.t("Efeitos", "Effects"), effects_page.EffectsPage)  # right after Patches
    extensions.add_page(i18n.t("Biblioteca", "Library"), library.LibraryPage)
    extensions.load()                     # optional add-ons, before the window is built
    from .window import MainWindow
    if sys.platform == "win32":           # its own taskbar entry and icon (not python.exe's, when run from source)
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PedalForge.App")
    app = QApplication(sys.argv)
    i18n.install_qt_translation(app)      # Qt's standard buttons and the macOS app menu in the app's language
    if sys.platform == "darwin":          # the first CoreMIDI client on this thread: a pedal plugged in later shows up
        import zoom_usb                   # loader/ (on sys.path through i18n)
        zoom_usb.coremidi_main_client()
    app.setApplicationName("PedalForge")
    app.setWindowIcon(QIcon(str(ICON)))
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    win = MainWindow()
    win.show()
    code = app.exec()
    from . import fitpool
    fitpool.shutdown()
    sys.exit(code)


if __name__ == "__main__":
    main()
