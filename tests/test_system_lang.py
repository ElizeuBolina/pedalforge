"""The app's language when it follows the system (app/i18n.py system_lang): Qt's locale, and on macOS the
loader's AppleLocale reading when an .app opened from the Finder has no LANG (Qt then says "C")."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app import i18n  # noqa: E402


def qlocale(name):
    return mock.patch.object(i18n.QLocale, "system", return_value=mock.Mock(name=name, **{"name.return_value": name}))


class SystemLangTest(unittest.TestCase):
    def test_qt_locale(self):
        for name, want in (("pt_BR", "pt"), ("pt_PT", "pt"), ("en_US", "en"), ("de_DE", "en")):
            with qlocale(name):
                self.assertEqual(i18n.system_lang(), want, name)

    def test_mac_app_without_lang_reads_applelocale(self):
        loader = i18n._loader_i18n()
        for name in ("C", ""):
            with qlocale(name), mock.patch.object(sys, "platform", "darwin"), \
                    mock.patch.object(loader, "system_language", return_value="pt") as apple:
                self.assertEqual(i18n.system_lang(), "pt")
                apple.assert_called_once()

    def test_c_locale_elsewhere_is_english(self):
        loader = i18n._loader_i18n()
        with qlocale("C"), mock.patch.object(sys, "platform", "linux"), \
                mock.patch.object(loader, "system_language", side_effect=AssertionError("not on Linux")):
            self.assertEqual(i18n.system_lang(), "en")



class QtTranslationTest(unittest.TestCase):
    """Qt's standard buttons follow the app's language (qtbase_pt_BR.qm, shipped with PySide6)."""

    def test_portuguese_buttons(self):
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication(sys.argv)
        saved = i18n._lang
        try:
            i18n._lang = "en"
            self.assertFalse(i18n.install_qt_translation(app))
            i18n._lang = "pt"
            self.assertTrue(i18n.install_qt_translation(app))
            self.assertEqual(QCoreApplication.translate("QPlatformTheme", "Cancel"), "Cancelar")
        finally:
            i18n._lang = saved
            for tr in app.findChildren(i18n.QTranslator):
                app.removeTranslator(tr)


if __name__ == "__main__":
    unittest.main()
