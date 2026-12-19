"""Main window: the opening screen, then the header with Patches / Firmware / Configurações."""
from PySide6.QtCore import Qt
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from .i18n import t
from . import extensions, i18n, settings
from .editor import EditorPage
from .firmware import FirmwarePage
from .live import Live
from .settings_page import SettingsPage, apply as apply_settings
from .start import CARDS, StartScreen, pedal_name
from .widgets import Logo

PAGES = ["Patches", "Firmware", t("Configurações", "Settings")]


def label(text, name=None, wrap=False):
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def restyle(w, name):
    w.setObjectName(name)
    w.style().unpolish(w)
    w.style().polish(w)


class Placeholder(QWidget):
    def __init__(self, title, text):
        super().__init__()
        self.setObjectName("page")
        v = QVBoxLayout(self)
        v.setContentsMargins(28, 24, 28, 24)
        v.addWidget(label(title, "h1"))
        v.addWidget(label(text, "muted", wrap=True))
        v.addStretch(1)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg = settings.load()
        i18n.set_lang(self.cfg["language"])
        apply_settings(self.cfg)
        try:                                     # backups made before the folder could be chosen (in %APPDATA%)
            settings.move_backups(settings.OLD_BACKUPS, settings.backups(self.cfg))
        except OSError:
            pass
        self.found = None
        self.live = Live(self)
        self.live.port_name = self.cfg["midi_port"] or "ZOOM"
        self.setWindowTitle("PedalForge")
        self.resize(1280, 820)
        self.root = QStackedWidget()
        self.setCentralWidget(self.root)

        self.start = StartScreen(self.cfg)
        self.start.chosen.connect(self._chosen)
        self.root.addWidget(self.start)

        main = QWidget()
        mv = QVBoxLayout(main)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(0)
        mv.addWidget(self._header())
        self.pages = QStackedWidget()
        self.editor_page = EditorPage(self)
        self.pages.addWidget(self.editor_page)
        self.firmware_page = FirmwarePage(self)
        self.pages.addWidget(self.firmware_page)
        self.settings_page = SettingsPage(self)
        self.pages.addWidget(self.settings_page)
        self.extra_pages = []                    # add-ons' pages (app/extensions.py), after the app's own
        for _title, factory in extensions.pages:
            page = factory(self)
            self.extra_pages.append(page)
            self.pages.addWidget(page)
        mv.addWidget(self.pages, 1)
        self.root.addWidget(main)

        if self.cfg.get("remember") and self.cfg.get("pedal"):
            self._enter()
        else:
            self.root.setCurrentWidget(self.start)
            self.start.detect()
        import updates                           # loader/ (on sys.path through device)
        old = updates.cleanup_after_update()     # after an update: the old folder goes away
        if old:
            from version import VERSION
            self.statusBar().showMessage(t(f"PedalForge atualizado: versão {old} → {VERSION}.", f"PedalForge updated: version {old} → {VERSION}."), 15000)
        elif self.cfg["check_updates"]:
            QTimer.singleShot(3000, lambda: self.settings_page.check_updates(quiet=True))

    def _header(self):
        h = QWidget()
        h.setObjectName("header")
        row = QHBoxLayout(h)
        row.setContentsMargins(20, 10, 20, 10)
        row.setSpacing(18)
        row.addWidget(Logo())
        row.addWidget(label("PedalForge", "brand"))
        self.nav = QButtonGroup(self)
        nav_row = QHBoxLayout()
        nav_row.setSpacing(4)
        buttons = []
        for i, name in enumerate(PAGES + [title for title, _ in extensions.pages]):
            b = QPushButton(name)
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            self.nav.addButton(b, i)
            buttons.append(b)
        # shown order: Patches, the add-ons' pages, Firmware, Settings; the ids stay the indexes in self.pages
        for b in buttons[:1] + buttons[len(PAGES):] + buttons[1:len(PAGES)]:
            nav_row.addWidget(b)
        self.nav.idClicked.connect(self._go)
        row.addLayout(nav_row)
        row.addStretch(1)
        self.pill = label("", "pillOff")
        row.addWidget(self.pill)
        return h

    def _go(self, i):
        self.pages.setCurrentIndex(i)
        self.nav.button(i).setChecked(True)
        if i == 0 and self.editor_page.patch is not None:
            self.editor_page._refresh_all()          # DSP limits and wheel step may have changed
        if i == 1:
            self.firmware_page.refresh()
        if i == 2:
            self.settings_page.refresh()

    def _chosen(self, pid, remember, found):
        self.cfg.update(pedal=pid, remember=remember)
        settings.save(self.cfg)
        self.set_found(found)
        self._enter()

    def _enter(self):
        self.root.setCurrentIndex(1)
        self._go(0)
        self.set_found(self.found)
        self.editor_page.connect_pedal()       # editor mode on; the pill shows what answered
        if not self.cfg.get("tour_done"):
            QTimer.singleShot(700, self.show_tour)

    def show_tour(self):
        """The first-run tour (also from Configurações). Ticking "Não mostrar mais" stops it at start."""
        from .tour import Tour, steps
        if getattr(self, "tour", None) is not None or self.root.currentIndex() != 1:
            return
        self.tour = Tour(self, steps(self))

        def done(never):
            self.tour = None
            if never and not self.cfg.get("tour_done"):
                self.cfg["tour_done"] = True
                settings.save(self.cfg)
        self.tour.finished.connect(done)

    def show_start(self):
        if self.firmware_page.flashing:
            QMessageBox.warning(self, "PedalForge", t("Espere a gravação na pedaleira terminar.", "Wait for the flashing to finish."))
            return
        self.editor_page.before_disconnect()
        self.live.disconnect()
        self.root.setCurrentWidget(self.start)
        self.start.detect()

    def set_busy(self, busy):
        """While writing the firmware the other pages and the pedal choice are locked."""
        for i in [k for k in range(len(self.nav.buttons())) if k != 1]:   # add-ons' pages too
            self.nav.button(i).setEnabled(not busy)

    def closeEvent(self, e):
        if self.firmware_page.flashing:
            QMessageBox.warning(self, "PedalForge", t("Espere a gravação na pedaleira terminar. Fechar agora deixa a "
                                "pedaleira no modo de atualização.", "Wait for the flashing to finish. Closing now leaves the pedal in update mode."))
            e.ignore()
            return
        if not getattr(self, "updating", False) and self.firmware_page.dirty and self.firmware_page.project.irs \
                and QMessageBox.question(
                self, "PedalForge", t("O banco de IRs tem alterações que não foram salvas nem gravadas. Sair mesmo "
                "assim?", "The IR bank has changes that were neither saved nor flashed. Quit anyway?")) != QMessageBox.Yes:
            e.ignore()
            return
        self.editor_page.before_disconnect()
        self.live.disconnect()
        e.accept()

    def adopt_pedal(self, found):
        """Another pedal than the chosen one answered the editor (a G3 plugged in where the G5 was): the
        app switches to it, as if it had been chosen at the start. Not while flashing. True if it switched."""
        pid = self.cfg.get("pedal")
        if not found or found.pedal == pid or found.pedal not in {c[0] for c in CARDS if c[0] and c[3]} or self.firmware_page.flashing:
            return False
        self.cfg["pedal"] = found.pedal
        settings.save(self.cfg)
        if self.pages.currentIndex() == 1:
            self.firmware_page.refresh()
        elif self.pages.currentIndex() == 2:
            self.settings_page.refresh()
        self.statusBar().showMessage(t(f"{pedal_name(found.pedal)} conectada: o PedalForge passou da "
                                       f"{pedal_name(pid)} para a {pedal_name(found.pedal)}.",
                                       f"{pedal_name(found.pedal)} connected: PedalForge switched from the "
                                       f"{pedal_name(pid)} to the {pedal_name(found.pedal)}."), 10000)
        return True

    def set_found(self, found):
        self.found = found
        pid = self.cfg.get("pedal")
        if found and found.pedal == pid:
            mode = t(" · modo de atualização", " · update mode") if found.update_mode else ""
            self.pill.setText(t(f"●  {found.name} · versão {found.version}{mode} · USB MIDI", f"●  {found.name} · version {found.version}{mode} · USB MIDI"))
            restyle(self.pill, "pill")
        else:
            self.pill.setText(t(f"○  {pedal_name(pid)} · desconectada", f"○  {pedal_name(pid)} · disconnected"))
            restyle(self.pill, "pillOff")
        self.setWindowTitle(f"PedalForge - {pedal_name(pid)}" if pid else "PedalForge")
