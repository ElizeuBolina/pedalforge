"""Configurações, as in the mockup: pedal and connection, firmware writing, Edit&Share, patch
editor, IRs and general. Everything is saved at once in app.json (settings.py)."""
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6 import __version__ as PYSIDE_VERSION
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton, QScrollArea, QVBoxLayout,
                               QWidget)

from .i18n import num, t
from . import device, effects, extensions, settings  # noqa: F401  (device puts loader/ on sys.path)
from .start import pedal_name
from .widgets import Detector, Task

import core                                                   # noqa: E402
import make_cabir_zrc as es                                   # noqa: E402  (on sys.path through core)
import updates                                                # noqa: E402
import zoom_usb                                               # noqa: E402
from version import VERSION                                   # noqa: E402

SECTIONS = [("conexao", t("Pedaleira e conexão", "Pedal and connection")), ("gravacao", t("Gravação do firmware", "Firmware flashing")), ("editshare", "Edit&Share"),
            ("editor", t("Editor de patches", "Patch editor")), ("ia", t("Assistente de IA", "AI assistant")), ("irs", "IRs"), ("geral", t("Geral", "General")), ("dados", t("Dados locais", "Local data"))]
AUTO_PORT = t("Detectar sozinho (ZOOM)", "Detect automatically (ZOOM)")
# Dados locais: (key, title, note, checked by default). Backups and settings start unchecked.
LOCAL_DATA = [
    ("cab_fits", t("Cache dos ajustes de IR no lugar de um CAB", "Cache of the IR-in-place-of-a-CAB fits"),
     t("Deixa a troca de CAB instantânea para IRs já usados. Se apagar, o próximo uso de cada IR leva uns segundos.", "Makes swapping a CAB instant for IRs already used. If deleted, the next use of each IR takes a few seconds."), True),
    ("patch_names", t("Nomes dos patches lembrados", "Remembered patch names"), t("A lista de patches mostra os nomes de novo depois de ler a pedaleira.", "The patch list shows the names again after reading the pedal."), True),
    ("logs", t("Registros das gravações", "Flashing logs"), t("Usados no diagnóstico.", "Used in the diagnostics."), True),
    ("editshare", t("Arquivos de trabalho do Edit&Share", "Edit&Share work files"),
     t("O que já está instalado no Edit&Share não muda e ainda pode ser removido.", "What is already installed in Edit&Share does not change and can still be removed."), True),
    ("backups", t("Backups de patches (.syx)", "Patch backups (.syx)"), t("Os .syx da pasta de backups (Editor de patches, acima). Não dá para desfazer.", "The .syx files in the backups folder (Patch editor, above). This cannot be undone."), False),
    ("settings", t("Configurações", "Settings"),
     t("Pedaleira, porta MIDI, caminhos do updater e das pastas, preferências (também as do Loader antigo).", "Pedal, MIDI port, updater and folder paths, preferences (also the old Loader's)."), False),
]
LOCAL_DIRS = {"cab_fits": "cab_fits", "logs": "logs", "editshare": "editshare", "backups": "backups"}


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{num(n, 1)} {unit}"
        n /= 1024


def label(text="", name=None, wrap=False):
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def restyle(w, name):
    w.setObjectName(name)
    w.style().unpolish(w)
    w.style().polish(w)


def apply(cfg):
    """Settings that other modules read as module values (called at start and on each change)."""
    effects.DSP_LIMIT = float(cfg["dsp_limit"])
    effects.DSP_WARN = float(cfg["dsp_warn"])
    effects.DSP_BAD = float(cfg["dsp_bad"])
    effects.G3_BOOST = settings.g3_running_boost(cfg)        # the editor's limit follows what is on the G3
    from .editor import WheelSlider
    WheelSlider.invert = bool(cfg["wheel_invert"])


class SettingsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.cfg = win.cfg
        self.setObjectName("page")
        self.filling = False
        self.tasks = []
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(230)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(14, 20, 14, 20)
        sv.setSpacing(4)
        sv.addWidget(label(t("CONFIGURAÇÕES", "SETTINGS"), "sideTitle"))
        self.nav = QButtonGroup(self)
        sections = SECTIONS[:-1] + [(None, title) for title, _ in extensions.settings_cards] + SECTIONS[-1:]
        for i, (_, title) in enumerate(sections):
            b = QPushButton(title.replace("&", "&&"))
            b.setObjectName("sideItem")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            self.nav.addButton(b, i)
            sv.addWidget(b)
        self.nav.idClicked.connect(self._jump)
        sv.addStretch(1)
        row.addWidget(side)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("pageScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        body.setObjectName("page")
        outer = QHBoxLayout(body)
        outer.setContentsMargins(28, 24, 28, 40)
        col = QVBoxLayout()
        col.setSpacing(18)
        col.addWidget(label(t("Configurações", "Settings"), "h1"))
        col.addWidget(label(t("O que se ajusta uma vez. Tudo é salvo na hora, neste computador.", "What you set once. Everything is saved right away, on this computer."), "muted"))
        self.cards = [self._connection(), self._flashing(), self._editshare(), self._editor(), self._ai(), self._irs(),
                      self._general()]
        self.cards += [factory(self) for _, factory in extensions.settings_cards]   # add-ons, before Dados locais
        self.cards.append(self._local_data())
        for c in self.cards:
            col.addWidget(c)
        col.addStretch(1)
        wrap = QWidget()
        wrap.setLayout(col)
        wrap.setMaximumWidth(880)
        outer.addWidget(wrap, 1)
        outer.addStretch(0)
        self.scroll.setWidget(body)
        self.scroll.verticalScrollBar().valueChanged.connect(self._scrolled)
        row.addWidget(self.scroll, 1)
        self.nav.button(0).setChecked(True)

        self.detector = Detector(self)
        self.detector.finished.connect(self._tested)

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _card(title, text=None):
        f = QFrame()
        f.setObjectName("card")
        v = QVBoxLayout(f)
        v.setContentsMargins(20, 18, 20, 18)
        v.setSpacing(12)
        v.addWidget(label(title, "h2"))
        if text:
            v.addWidget(label(text, "muted", wrap=True))
        return f, v

    def _check(self, text, key, then=None):
        c = QCheckBox(text)
        c.toggled.connect(lambda on: self._set(key, on, then))
        c.key = key
        self.checks = getattr(self, "checks", []) + [c]
        return c

    def _set(self, key, value, then=None):
        if self.filling:
            return
        self.cfg[key] = value
        settings.save(self.cfg)
        apply(self.cfg)
        if then:
            then()

    def _top(self, card):
        return card.mapTo(self.scroll.widget(), QPoint(0, 0)).y()

    def _jump(self, i):
        self.jumping = True
        self.scroll.verticalScrollBar().setValue(self._top(self.cards[i]) - 16)
        self.jumping = False
        self.nav.button(i).setChecked(True)

    def _scrolled(self, y):
        if getattr(self, "jumping", False):
            return
        i = max((k for k, c in enumerate(self.cards) if self._top(c) - 40 <= y), default=0)
        if self.scroll.verticalScrollBar().value() >= self.scroll.verticalScrollBar().maximum() - 4:
            i = len(self.cards) - 1
        self.nav.button(i).setChecked(True)

    # ------------------------------------------------------------ sections
    def _connection(self):
        f, v = self._card(t("Pedaleira e conexão", "Pedal and connection"))
        row = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(label(t("Pedaleira escolhida", "Chosen pedal"), "faint"))
        self.pedal = label("", "h2")
        col.addWidget(self.pedal)
        row.addLayout(col)
        row.addSpacing(16)
        swap = QPushButton(t("Trocar de pedaleira", "Change pedal"))
        swap.clicked.connect(self.win.show_start)
        row.addWidget(swap, 0, Qt.AlignBottom)
        row.addStretch(1)
        v.addLayout(row)
        v.addWidget(self._check(t("Lembrar a escolha e abrir direto no editor", "Remember the choice and open the editor directly"), "remember"))
        row = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(label(t("Porta MIDI", "MIDI port"), "faint"))
        self.port = QComboBox()
        self.port.setMinimumWidth(280)
        self.port.activated.connect(self._port_chosen)
        col.addWidget(self.port)
        row.addLayout(col)
        row.addSpacing(12)
        self.test_btn = QPushButton(t("Testar conexão", "Test connection"))
        self.test_btn.clicked.connect(self._test)
        row.addWidget(self.test_btn, 0, Qt.AlignBottom)
        self.test_result = label("", "muted")
        row.addWidget(self.test_result, 1, Qt.AlignBottom)
        v.addLayout(row)
        return f

    def _flashing(self):
        f, v = self._card(t("Gravação do firmware", "Firmware flashing"))
        self.method = QButtonGroup(self)
        for key, title, sub in (
                ("usb", t("Gravar pela USB (recomendado)", "Flash over USB (recommended)"),
                 t("O PedalForge grava direto na pedaleira e mostra o progresso. Não abre nenhum programa da Zoom.", "PedalForge writes straight to the pedal and shows the progress. No Zoom program is opened.")),
                ("official", t("Usar o updater da Zoom", "Use Zoom's updater"),
                 t("Alternativa: abre o programa oficial com a sua imagem, e você clica em Execute.", "Alternative: opens the official program with your image, and you click Execute."))):
            b = QRadioButton(f"{title}\n{sub}")
            b.setObjectName("option")
            b.key = key
            self.method.addButton(b)
            v.addWidget(b)
        self.method.buttonToggled.connect(lambda b, on: on and self._set("flash_method", b.key, self._updater_note))

        v.addWidget(label(t("Processamento da G3", "G3 processing"), "h3"))
        v.addWidget(self._check(t("Liberar o processamento da G3 (372 MHz, como a G5)", "Unlock the G3's processing (372 MHz, like the G5)"),
                                "g3_boost", self._boost_changed))
        v.addWidget(label(t("As imagens da G3 geradas pelo PedalForge (CabIR, NAM, CABs) põem o processador a 372 MHz em vez "
                            "dos 300 do firmware da Zoom, e o limite de DSP sobe de 210 para 260: cabem mais efeitos juntos. "
                            "O chip da G3 é o mesmo da G5 e é especificado pela TI até 375 MHz, mas isto não é da Zoom: "
                            "use por sua conta. O editor conta com 260 quando a última imagem gravada na G3 tem isto ligado. "
                            "Para voltar, desligue, gere e grave de novo, ou grave o firmware original.",
                            "The G3 images PedalForge builds (CabIR, NAM, CABs) run the processor at 372 MHz instead of the "
                            "300 of Zoom's firmware, and the DSP limit goes from 210 to 260: more effects fit together. The "
                            "G3's chip is the G5's and TI rates it up to 375 MHz, but this is not Zoom's: use it at your own "
                            "risk. The editor counts 260 when the last image flashed on the G3 has this on. To go back, turn it off, "
                            "build and flash again, or flash the original firmware."), "faint", wrap=True))
        v.addWidget(self._check(t("Afinador melhorado na G3 (verde estável e relógio no visor)", "Improved tuner on the G3 (steady green and a gauge on the display)"),
                                "g3_tuner", None))
        v.addWidget(label(t("As imagens da G3 geradas pelo PedalForge trocam o afinador: a leitura é suavizada e o verde "
                            "acende com menos de 1,7 cent e só apaga acima de 3,5 cents, em vez de piscar perto da afinação "
                            "(principalmente nas cordas graves). No modo cromático, o visor do meio mostra um relógio de "
                            "-50 a +50 cents, com a nota, os cents e a frequência. Usa cerca de 3,9 KB da flash: com muitos IRs, use um "
                            "IR a menos ou IRs mais curtos.",
                            "The G3 images PedalForge builds change the tuner: the reading is smoothed and green comes on "
                            "below 1.7 cent and only goes off above 3.5 cents, instead of flickering near the pitch (mostly "
                            "on low strings). In chromatic mode the middle display shows a gauge from -50 to +50 cents, "
                            "with the note, the cents and the frequency. Uses about 3.9 KB of flash: with many IRs, use one IR less or "
                            "shorter IRs."), "faint", wrap=True))
        v.addWidget(self._check(t("Tirar a bateria do ritmo da G3 (mantém o metrônomo, com clique)",
                                  "Remove the drums from the G3's rhythm (keeps the metronome, as a click)"),
                                "g3_no_rhythm", None))
        v.addWidget(label(t("Os 5 sons de bateria do ritmo ocupam 88 KB da flash. Com isto, as imagens da G3 guardam só o "
                            "clique: o metrônomo (padrões GUIDE e Metro) e todos os outros padrões tocam o clique. O espaço "
                            "liberado vai para o CabIR (até 10 IRs de 1024 pontos) e para o que vier depois. Para ter a "
                            "bateria de volta, desligue, gere e grave de novo.",
                            "The rhythm's 5 drum sounds take 88 KB of flash. With this on, the G3 images keep only the "
                            "click: the metronome (GUIDE and Metro patterns) and every other pattern play the click. The "
                            "room goes to CabIR (up to 10 IRs of 1024 taps) and to what comes later. To get the drums "
                            "back, turn it off, build and flash again."), "faint", wrap=True))

        box = QFrame()
        box.setObjectName("subcard")
        bv = QVBoxLayout(box)
        bv.setContentsMargins(14, 12, 14, 12)
        bv.setSpacing(6)
        bv.addWidget(label(t("Updater original da Zoom (base do firmware e reconhecimento da pedaleira)", "Zoom's original updater (firmware base and pedal recognition)"), "faint"))
        r = QHBoxLayout()
        self.updater_state = label("", "muted")
        r.addWidget(self.updater_state)
        self.updater_file = label("", "faint")
        self.updater_file.setTextInteractionFlags(Qt.TextSelectableByMouse)
        r.addWidget(self.updater_file, 1)
        b = QPushButton(t("Trocar arquivo...", "Change file..."))
        b.clicked.connect(self._pick_updater)
        r.addWidget(b)
        bv.addLayout(r)
        self.updater_note = label("", "faint", wrap=True)
        bv.addWidget(self.updater_note)
        v.addWidget(box)

        v.addWidget(self._check(t("Guardar cada imagem gravada", "Keep each flashed image"), "keep_images"))
        v.addWidget(self._check(t("Antes de gravar, avisar quais efeitos da pedaleira a imagem substitui",
                                  "Before flashing, tell which pedal effects the image replaces"), "warn_replaced"))
        r = QHBoxLayout()
        r.setContentsMargins(28, 0, 0, 0)
        self.output = label("", "path")
        r.addWidget(self.output)
        b = QPushButton(t("Escolher pasta...", "Choose folder..."))
        b.clicked.connect(self._pick_output)
        r.addWidget(b)
        r.addStretch(1)
        v.addLayout(r)
        note = QFrame()
        note.setObjectName("okBox")
        nv = QVBoxLayout(note)
        nv.setContentsMargins(14, 12, 14, 12)
        nv.addWidget(label(t("Firmware original guardado", "Original firmware kept"), "h3"))
        self.original_note = label("", "okText", wrap=True)
        nv.addWidget(self.original_note)
        nv.addWidget(label(t("O carregador da pedaleira nunca é regravado: se uma gravação falhar, é só entrar no modo "
                           "de atualização e gravar outra vez.", "The pedal's boot loader is never rewritten: if a flash fails, just enter update mode and flash again."), "okText", wrap=True))
        v.addWidget(note)
        return f

    def _editshare(self):
        f, v = self._card("Edit&Share", t("Faz o Zoom Edit&Share mostrar o CabIR e os nomes dos seus IRs. O Windows pede "
                          "permissão de administrador para instalar ou remover.", "Makes Zoom Edit&Share show CabIR and your IRs' names. Windows asks for administrator permission to install or remove it."))
        r = QHBoxLayout()
        self.es_state = label("", "muted")
        self.es_state.setWordWrap(True)
        r.addWidget(self.es_state, 1)
        self.es_install = QPushButton(t("Instalar", "Install"))
        self.es_install.clicked.connect(self._es_install)
        r.addWidget(self.es_install)
        self.es_remove = QPushButton(t("Remover", "Remove"))
        self.es_remove.setObjectName("danger")
        self.es_remove.clicked.connect(self._es_remove)
        r.addWidget(self.es_remove)
        self.es_locate = QPushButton("Localizar...")
        self.es_locate.clicked.connect(self._es_locate)
        r.addWidget(self.es_locate)
        v.addLayout(r)
        self.es_names = label("", "faint", wrap=True)
        v.addWidget(self.es_names)
        return f

    def _ai(self):
        f, v = self._card(t("Assistente de IA", "AI assistant"),
                          t("O \"Criar timbre com IA\" do editor copia um pedido para você colar no chat da sua IA "
                            "(Claude, ChatGPT, Gemini...) e traz o timbre da resposta. Só texto vai no pedido (o catálogo "
                            "de efeitos, o seu equipamento e o som que você quer).",
                            "The editor's \"Make a tone with AI\" copies a request to paste into your AI chat (Claude, "
                            "ChatGPT, Gemini...) and brings the tone from the answer. Only text goes in the request (the "
                            "effect catalogue, your gear and the sound you want)."))
        v.addWidget(self._check(t("Avisar quando faltar uma captura NAM ou IR para o timbre",
                                  "Alert when a NAM capture or IR is missing for the tone"), "ai_tip_alert"))
        self.rig_title = label(t("O que tem na sua pedaleira", "What is on your pedal"), "h3")
        v.addWidget(self.rig_title)
        v.addWidget(label(t("Só se a pedaleira foi gravada em outro computador (ou antes de reinstalar): o assistente "
                            "passa a saber qual captura NAM e quais IRs estão nela. O tipo do efeito (CabIR ou NAM) se "
                            "escolhe em Editor de patches. Ao gravar por este computador, isto é apagado.",
                            "Only if the pedal was flashed on another computer (or before reinstalling): the assistant "
                            "then knows which NAM capture and which IRs are on it. The effect's kind (CabIR or NAM) is "
                            "chosen in Patch editor. Flashing from this computer clears it."), "faint", wrap=True))
        self.rig_nam = QLineEdit()
        self.rig_irs = QLineEdit()
        for w, text in ((self.rig_nam, t("Captura NAM", "NAM capture")),
                        (self.rig_irs, t("IRs, na ordem do knob IR (separados por vírgula)",
                                         "IRs, in the IR knob's order (comma separated)"))):
            v.addWidget(label(text, "muted"))
            w.setMaximumWidth(520)
            w.setClearButtonEnabled(True)
            w.editingFinished.connect(self._rig_changed)
            v.addWidget(w)
        return f

    def _editor(self):
        f, v = self._card(t("Editor de patches", "Patch editor"))
        self.slot9_title = label(t("Efeito no lugar do Bomber (ID 9)", "Effect in place of the Bomber (ID 9)"), "h3")
        v.addWidget(self.slot9_title)
        self.slot9 = QComboBox()
        for code, text in (("cabir", "CabIR"), ("nam_full", t("NAM + IR · Completa (custo 182)", "NAM + IR · Full (cost 182)")),
                           ("nam_eco", t("NAM + IR · Econômica (custo 148)", "NAM + IR · Economy (cost 148)")), ("bomber", t("Bomber (firmware original)", "Bomber (original firmware)"))):
            self.slot9.addItem(text, code)
        self.slot9.setFixedWidth(320)
        self.slot9.currentIndexChanged.connect(lambda i: self._slot9_changed(self.slot9.itemData(i)))
        v.addWidget(self.slot9)
        v.addWidget(label(t("O que está gravado na pedaleira. O NAM ocupa quase todo o DSP: com ele, o medidor mostra "
                          "quanto sobra para os outros efeitos. Patch mandado pelo app não passa pela conferência da "
                          "pedaleira, então é o medidor que avisa quando passa.", "What is flashed on the pedal. NAM takes almost all the DSP: with it, the meter shows how much is left for the other effects. A patch sent from the app skips the pedal's check, so the meter is what warns when it goes past."), "faint", wrap=True))
        v.addWidget(label(t("Medidor de DSP", "DSP meter"), "h3"))
        r = QHBoxLayout()
        self.spins = {}
        for key, text in (("dsp_limit", t("Limite", "Limit")), ("dsp_warn", t("Âmbar a partir de", "Amber from")),
                          ("dsp_bad", t("Vermelho a partir de", "Red from"))):
            col = QVBoxLayout()
            col.setSpacing(4)
            col.addWidget(label(text, "faint"))
            s = QDoubleSpinBox()
            s.setRange(100, 222)
            s.setDecimals(0)
            s.setFixedWidth(100)
            s.setButtonSymbols(QDoubleSpinBox.NoButtons)
            s.valueChanged.connect(lambda val, key=key: self._set(key, val))
            col.addWidget(s)
            self.spins[key] = s
            r.addLayout(col)
        r.addStretch(1)
        v.addLayout(r)
        v.addWidget(label(t("Na G3 o pedal aceita efeitos até a soma 210 (medido: 209,97 aceito, 210,23 recusado).", "On the G3 the pedal accepts effects up to a sum of 210 (measured: 209.97 accepted, 210.23 refused)."), "faint"))
        v.addWidget(label(t("Roda do mouse nos knobs", "Mouse wheel on the knobs"), "h3"))
        r = QHBoxLayout()
        self.step = QButtonGroup(self)
        for key, title, sub in (("normal", "Normal", t("passo 1, ou 1% da faixa nos tempos", "step 1, or 1% of the range for times")),
                                ("fine", t("Fino", "Fine"), t("sempre de 1 em 1", "always 1 by 1"))):
            b = QRadioButton(f"{title}\n{sub}")
            b.setObjectName("option")
            b.key = key
            self.step.addButton(b)
            r.addWidget(b)
        r.addStretch(1)
        self.step.buttonToggled.connect(lambda b, on: on and self._set("wheel_step", b.key))
        v.addLayout(r)
        v.addWidget(self._check(t("Inverter a direção (rolar para baixo aumenta)", "Invert the direction (scrolling down increases)"), "wheel_invert"))
        v.addWidget(self._check(t("Mudanças tocam na hora na pedaleira (modo editor)", "Changes play right away on the pedal (editor mode)"), "live_edit"))
        v.addWidget(label(t("Desligado, o que você muda fica só na tela até \"Salvar no pedal\".", "Off, what you change stays on screen until \"Save to pedal\"."), "faint"))
        v.addWidget(self._check(t("Pedir confirmação antes de \"Salvar no pedal\"", "Ask for confirmation before \"Save to pedal\""), "confirm_store"))
        v.addWidget(label(t("Pasta dos backups de patches", "Patch backups folder"), "h3"))
        r = QHBoxLayout()
        self.backup_dir = label("", "path")
        self.backup_dir.setTextInteractionFlags(Qt.TextSelectableByMouse)
        r.addWidget(self.backup_dir)
        b = QPushButton(t("Escolher pasta...", "Choose folder..."))
        b.clicked.connect(self._pick_backups)
        r.addWidget(b)
        b = QPushButton(t("Abrir a pasta", "Open the folder"))
        b.clicked.connect(lambda: self._open_folder(settings.backups(self.cfg)))
        r.addWidget(b)
        r.addStretch(1)
        v.addLayout(r)
        v.addWidget(label(t("O backup manual pergunta onde salvar, começando por aqui. Os automáticos (antes de importar, "
                          "restaurar ou trocar patches) vão direto para esta pasta. Para voltar a um backup: "
                          "Patches → \"Restaurar backup...\".", "The manual backup asks where to save, starting here. The automatic ones (before importing, restoring or swapping patches) go straight to this folder. To go back to a backup: Patches → \"Restore backup...\"."), "faint", wrap=True))
        return f

    def _pick_backups(self):
        old = settings.backups(self.cfg)
        folder = QFileDialog.getExistingDirectory(self, t("Pasta dos backups de patches", "Patch backups folder"), str(old))
        if not folder or Path(folder).resolve() == old.resolve():
            return
        n = len(list(old.glob("*.syx"))) if old.is_dir() else 0
        if n and QMessageBox.question(self, "PedalForge", t(f"Mover os {n} backup(s) que já existem para a pasta nova?", f"Move the {n} existing backup(s) to the new folder?")
                                      ) == QMessageBox.Yes:
            try:
                settings.move_backups(old, folder)
            except OSError as e:
                QMessageBox.warning(self, "PedalForge", t(f"Nem todos os backups foram movidos:\n\n{e}", f"Not all backups were moved:\n\n{e}"))
        self._set("backup_dir", folder)
        self.backup_dir.setText(folder)
        self._refresh_local_data()

    def _irs(self):
        f, v = self._card("IRs", t("Como cada IR novo entra no CabIR. Dá para mudar depois, IR por IR.", "How each new IR goes into CabIR. You can change it later, IR by IR."))
        v.addWidget(label(t("Resolução inicial", "Initial resolution"), "faint"))
        r = QHBoxLayout()
        r.setSpacing(0)
        self.taps = QButtonGroup(self)
        for i, n in enumerate(core.TAPS[::-1]):
            b = QPushButton(str(n))
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setProperty("pos", "first" if i == 0 else "last" if i == len(core.TAPS) - 1 else "mid")
            self.taps.addButton(b, n)
            r.addWidget(b)
        r.addStretch(1)
        self.taps.idClicked.connect(lambda n: self._set("ir_taps", n))
        v.addLayout(r)
        v.addWidget(self._check(t("Igualar volume", "Match volume"), "ir_normalize"))
        v.addWidget(self._check(t("Cortar silêncio inicial", "Trim leading silence"), "ir_trim"))
        return f

    def _general(self):
        f, v = self._card(t("Geral", "General"))
        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(label(t("Idioma", "Language"), "faint"))
        lr = QHBoxLayout()
        lr.setSpacing(10)
        self.lang = QComboBox()
        for code, text in (("", t("Automático (idioma do Windows)", "Automatic (Windows language)")), ("pt", t("Português (Brasil)", "Português (Brasil)")), ("en", "English")):
            self.lang.addItem(text, code)
        self.lang.setFixedWidth(240)
        self.lang.setToolTip(t("Por enquanto só o tutorial muda de idioma; o resto do app ganha o inglês aos poucos.", "Changing the language takes effect when PedalForge opens again."))
        self.lang.currentIndexChanged.connect(
            lambda i: self._set("language", self.lang.itemData(i), then=self._lang_changed))
        lr.addWidget(self.lang)
        self.t_tour = QPushButton(t("Ver o tutorial", "Show the tour"))
        self.t_tour.setToolTip(t("Mostra de novo o tour pelas partes do app", "Shows the tour of the app's parts again"))
        self.t_tour.clicked.connect(lambda: self.win.show_tour())
        lr.addWidget(self.t_tour)
        lr.addStretch(1)
        col.addLayout(lr)
        v.addLayout(col)
        r = QHBoxLayout()
        r.addWidget(self._check(t("Procurar atualizações ao abrir", "Check for updates on startup"), "check_updates"))
        self.update_state = label(f"PedalForge {VERSION}", "muted")
        r.addWidget(self.update_state)
        self.update_info = None
        self.btn_update = QPushButton(t("Atualizar", "Update"))
        self.btn_update.setObjectName("primary")
        self.btn_update.clicked.connect(self._update)
        self.btn_update.hide()
        r.addWidget(self.btn_update)
        b = QPushButton(t("Procurar agora", "Check now"))
        b.clicked.connect(self.check_updates)
        r.addWidget(b)
        r.addStretch(1)
        v.addLayout(r)
        v.addWidget(label(t("Diagnóstico", "Diagnostics"), "h3"))
        v.addWidget(label(t("Se uma gravação ou a conexão der problema, mande o diagnóstico junto com a dúvida. Ele traz "
                          "versões, porta MIDI e o registro da última gravação; não traz seus patches nem arquivos.", "If a flash or the connection has a problem, send the diagnostics along with the question. It has versions, MIDI port and the last flash's log; it does not have your patches or files."),
                          "muted", wrap=True))
        r = QHBoxLayout()
        self.copy_btn = QPushButton(t("Copiar diagnóstico", "Copy diagnostics"))
        self.copy_btn.clicked.connect(self._copy_diagnostics)
        r.addWidget(self.copy_btn)
        b = QPushButton(t("Abrir pasta de registros", "Open logs folder"))
        b.clicked.connect(self._open_logs)
        r.addWidget(b)
        r.addStretch(1)
        v.addLayout(r)
        return f

    def _local_data(self):
        f, v = self._card(t("Dados locais", "Local data"), t("O que o PedalForge guarda neste computador, em %APPDATA%\\pedalforge (os "
                          "backups de patches ficam na pasta escolhida em Editor de patches). Imagens geradas, projetos "
                          "e IRs nas suas pastas nunca são apagados por aqui.", "What PedalForge keeps on this computer, in %APPDATA%\\pedalforge (patch backups are in the folder chosen in Patch editor). Generated images, projects and IRs in your folders are never deleted from here."))
        self.data_checks = {}
        for key, title, note, on in LOCAL_DATA:
            box = QVBoxLayout()
            box.setSpacing(1)
            c = QCheckBox(title.replace("&", "&&"))
            c.setChecked(on)
            c.toggled.connect(self._data_selection)
            box.addWidget(c)
            n = label(note, "warnText" if key in ("backups", "settings") else "faint", wrap=True)
            n.setContentsMargins(26, 0, 0, 0)
            box.addWidget(n)
            v.addLayout(box)
            self.data_checks[key] = c
        r = QHBoxLayout()
        self.clear_btn = QPushButton(t("Limpar selecionados...", "Clear selected..."))
        self.clear_btn.setObjectName("danger")
        self.clear_btn.clicked.connect(self._clear_data)
        r.addWidget(self.clear_btn)
        b = QPushButton(t("Abrir a pasta", "Open the folder"))
        b.clicked.connect(lambda: self._open_folder(settings.DIR))
        r.addWidget(b)
        self.data_total = label("", "muted")
        r.addWidget(self.data_total)
        r.addStretch(1)
        v.addLayout(r)
        return f

    def _data_dir(self, key):
        return settings.backups(self.cfg) if key == "backups" else settings.DIR / LOCAL_DIRS[key]

    def _data_size(self, key):
        """Bytes the item takes now (the patch names and settings are counted as their share of app.json)."""
        if key == "patch_names":
            return len(json.dumps(self.cfg.get("patch_names", {}), ensure_ascii=False).encode())
        if key == "settings":
            return sum(p.stat().st_size for p in (settings.FILE, settings.DIR / "loader.json") if p.exists())
        folder = self._data_dir(key)
        files = folder.glob("*.syx") if key == "backups" else folder.rglob("*")
        return sum(p.stat().st_size for p in files if p.is_file()) if folder.exists() else 0

    def _refresh_local_data(self):
        for key, title, _note, _on in LOCAL_DATA:
            self.data_checks[key].setText(f"{title} · {human_size(self._data_size(key))}".replace("&", "&&"))
        self._data_selection()

    def _data_selection(self, *_):
        keys = [k for k, c in self.data_checks.items() if c.isChecked()]
        self.clear_btn.setEnabled(bool(keys))
        self.data_total.setText(t(f"{human_size(sum(self._data_size(k) for k in keys))} selecionados", f"{human_size(sum(self._data_size(k) for k in keys))} selected") if keys else "")

    def _clear_data(self):
        keys = [k for k, c in self.data_checks.items() if c.isChecked()]
        if not keys:
            return
        if self.win.firmware_page.flashing:
            QMessageBox.warning(self, "PedalForge", t("Espere a gravação na pedaleira terminar.", "Wait for the flashing to finish."))
            return
        titles = {k: t for k, t, _n, _o in LOCAL_DATA}
        text = t("Apagar do computador:\n\n", "Delete from the computer:\n\n") + "\n".join(f"•  {titles[k]}" for k in keys)
        if "backups" in keys:
            text += t("\n\nOs backups de patches não podem ser recuperados depois.", "\n\nPatch backups cannot be recovered afterwards.")
        if "settings" in keys:
            text += t("\n\nAs configurações voltam ao padrão e o PedalForge volta à tela de escolher a pedaleira.", "\n\nThe settings go back to the defaults and PedalForge goes back to the pedal choice screen.")
        box = QMessageBox(QMessageBox.Warning, "PedalForge", text, QMessageBox.Cancel, self)
        go = box.addButton(t("Apagar", "Delete"), QMessageBox.DestructiveRole)
        box.setDefaultButton(QMessageBox.Cancel)
        box.exec()
        if box.clickedButton() is not go:
            return
        freed = sum(self._data_size(k) for k in keys)
        errors = []
        for k in keys:
            try:
                if k in LOCAL_DIRS:
                    if k == "backups":                       # the user's folder: only the .syx files
                        for f in self._data_dir(k).glob("*.syx"):
                            f.unlink()
                    else:
                        shutil.rmtree(self._data_dir(k))
                elif k == "patch_names":
                    self.cfg["patch_names"] = {}
            except FileNotFoundError:
                pass
            except OSError as e:
                errors.append(f"{titles[k]}: {e}")
        if "cab_fits" in keys:
            self.win.firmware_page.fits.clear()
        if "settings" in keys:
            (settings.DIR / "loader.json").unlink(missing_ok=True)
            settings.FILE.unlink(missing_ok=True)
            self.cfg.clear()
            self.cfg.update(settings.load())             # no app.json/loader.json left: the defaults
        settings.save(self.cfg)
        apply(self.cfg)
        if "patch_names" in keys or "settings" in keys:
            self.win.editor_page._fill_patches()
        self._refresh_local_data()
        if errors:
            QMessageBox.warning(self, "PedalForge", t("Algumas coisas não puderam ser apagadas (arquivo aberto em outro "
                                "programa?):\n\n", "Some things could not be deleted (file open in another program?):\n\n") + "\n".join(errors))
        else:
            QMessageBox.information(self, "PedalForge", t(f"Pronto: {human_size(freed)} liberados.", f"Done: {human_size(freed)} freed."))
        if "settings" in keys:
            self.win.show_start()
        else:
            self.refresh()

    def _open_folder(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(folder)                            # noqa: S606
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])

    # ------------------------------------------------------------ refresh
    def _lang_changed(self):
        QMessageBox.information(self, "PedalForge", t("O idioma muda quando o PedalForge abrir de novo.",
                                                      "The language changes when PedalForge opens again."))

    def _slot9_pedal(self):
        """The pedal the ID 9 choice is for: the one connected, else the one chosen at the start."""
        return self.win.editor_page.spec.pedal

    def _rig_changed(self):
        if self.filling:
            return
        irs = [x for x in self.rig_irs.text().split(",") if x.strip()]
        pedal = self._slot9_pedal()
        if settings.rig_manual(self.cfg, pedal) == settings.rig_manual(
                {"rig_manual": {pedal: {"nam": self.rig_nam.text(), "irs": irs}}}, pedal):
            return
        settings.set_rig_manual(self.cfg, pedal, self.rig_nam.text(), irs)
        settings.save(self.cfg)

    def _refresh_rig(self, pedal):
        """The hand-told fields of this pedal; their placeholders show what this PC flashed on it, if known."""
        self.rig_title.setText(t(f"O que tem na sua pedaleira · {pedal.upper()}", f"What is on your pedal · {pedal.upper()}"))
        m = settings.rig_manual(self.cfg, pedal)
        r = settings.rig(self.cfg, pedal)
        known = [x for v in (r.get("ir_files") or {}).values() for x in v]
        self.rig_nam.setText(m.get("nam", ""))
        self.rig_irs.setText(", ".join(m.get("irs", [])))
        self.rig_nam.setPlaceholderText(str(r.get("nam") or "") or t("ex.: JCM800 Crunch", "e.g. JCM800 Crunch"))
        self.rig_irs.setPlaceholderText(", ".join(known) or t("ex.: Marshall 4x12, Fender 2x12", "e.g. Marshall 4x12, Fender 2x12"))

    def _boost_changed(self):
        ed = self.win.editor_page
        if ed.patch is not None:
            ed._refresh_all()

    def _slot9_changed(self, kind):
        if self.filling or kind is None:
            return
        settings.set_slot9(self.cfg, self._slot9_pedal(), kind, None)   # chosen by hand: the IRs' names are not known
        settings.save(self.cfg)
        apply(self.cfg)
        ed = self.win.editor_page
        if ed.patch is not None:
            ed._refresh_all()
        ed = self.win.editor_page
        if ed.patch is not None:
            ed._refresh_all()

    def refresh(self):
        self.filling = True
        c = self.cfg
        pedal = self._slot9_pedal()
        for i in range(self.slot9.count()):           # the G5's NAM is full rate only
            self.slot9.model().item(i).setEnabled(pedal != "g5" or self.slot9.itemData(i) != "nam_eco")
        self.slot9_title.setText(t(f"Efeito no lugar do Bomber (ID 9) · {pedal.upper()}", f"Effect in place of the Bomber (ID 9) · {pedal.upper()}"))
        self.slot9.setCurrentIndex(max(0, self.slot9.findData(settings.slot9(c, pedal)[0])))
        self._refresh_rig(pedal)
        self.pedal.setText(pedal_name(c["pedal"]))
        self.lang.setCurrentIndex(max(0, self.lang.findData(c["language"])))
        for ch in self.checks:
            ch.setChecked(bool(c[ch.key]))
        self._fill_ports()
        for b in self.method.buttons():
            b.setChecked(b.key == c["flash_method"])
        for b in self.step.buttons():
            b.setChecked(b.key == c["wheel_step"])
        for key, s in self.spins.items():
            s.setValue(float(c[key]))
        b = self.taps.button(int(c["ir_taps"]))
        if b:
            b.setChecked(True)
        self.output.setText(c["output"] or t("escolhida na primeira vez que gerar", "chosen the first time you build"))
        self.backup_dir.setText(str(settings.backups(c)))
        self.filling = False
        self._updater_note()
        self._refresh_updater()
        self._refresh_editshare()
        self._refresh_local_data()

    def _fill_ports(self):
        self.port.clear()
        self.port.addItem(AUTO_PORT, "")
        try:
            ins, outs = zoom_usb.ports()
        except Exception:                                    # noqa: BLE001
            ins, outs = [], []
        for name in sorted(set(ins) & set(outs)):
            self.port.addItem(name, name)
        cur = self.cfg["midi_port"]
        if cur and self.port.findData(cur) < 0:
            self.port.addItem(t(f"{cur} (não encontrada)", f"{cur} (not found)"), cur)
        self.port.setCurrentIndex(max(0, self.port.findData(cur)))

    def _port_chosen(self, _i):
        self._set("midi_port", self.port.currentData() or "")
        self.win.live.port_name = self.cfg["midi_port"] or "ZOOM"

    def _updater_note(self):
        usb = self.cfg["flash_method"] == "usb"
        self.updater_note.setText(t("Só é lido, nunca aberto: a imagem original e a identificação vêm dele.", "Only read, never opened: the original image and the identification come from it.") if usb else
                                  t("O PedalForge monta uma cópia dele com a sua imagem e abre essa cópia.", "PedalForge makes a copy of it with your image and opens that copy."))

    def _refresh_updater(self):
        fwp = self.win.firmware_page
        p = fwp.pedal
        path = self.cfg.get("updater", {}).get(p.id, "")
        self.updater_file.setText(Path(path).name if path else "")
        self.updater_file.setToolTip(path)
        if fwp.fw is None and path and not fwp.fw_task:
            fwp._load_updater(path)
            if fwp.fw_task:
                fwp.fw_task.done.connect(lambda _: self._refresh_updater())
                fwp.fw_task.failed.connect(lambda _: self._refresh_updater())
        if fwp.fw is not None:
            self.updater_state.setText(t(f"● {p.name} {p.firmware} reconhecido", f"● {p.name} {p.firmware} recognized"))
            restyle(self.updater_state, "ok")
        elif path:
            self.updater_state.setText(t("lendo...", "reading...") if fwp.fw_task else t("✗ não reconhecido", "✗ not recognized"))
            restyle(self.updater_state, "muted" if fwp.fw_task else "error")
        else:
            self.updater_state.setText(t(f"Nenhum. Indique o updater da {p.name} {p.firmware}.", f"None. Point to the {p.name} {p.firmware} updater."))
            restyle(self.updater_state, "error")
        self.original_note.setText(t(f"A imagem original da {p.name} {p.firmware} sai do próprio updater. Em Firmware, "
                                   "\"Firmware original\" grava ela de novo pela USB.", f"The original image of the {p.name} {p.firmware} comes from the updater itself. In Firmware, \"Original firmware\" flashes it again over USB."))

    def _pick_updater(self):
        self.win.firmware_page._pick_updater()
        self._refresh_updater()
        if self.win.firmware_page.fw_task:
            self.win.firmware_page.fw_task.done.connect(lambda _: self._refresh_updater())

    def _pick_output(self):
        if self.win.firmware_page._pick_output():
            self.output.setText(self.cfg["output"])

    # ------------------------------------------------------------ connection test
    def _test(self):
        self.test_btn.setEnabled(False)
        self.test_result.setText(t("Perguntando à pedaleira...", "Asking the pedal..."))
        restyle(self.test_result, "muted")
        live = self.win.live
        if live.thread is not None and live.thread.is_alive():     # the editor holds the port: ask it instead
            self._tested(live.found, "" if live.found else t("O editor está conectando; tente de novo em instantes.", "The editor is connecting; try again in a moment."))
            return
        self.detector.start()

    def _tested(self, found, msg):
        self.test_btn.setEnabled(True)
        self.win.set_found(found)
        if found is None:
            self.test_result.setText(msg)
            restyle(self.test_result, "error")
        elif found.pedal != self.cfg["pedal"]:
            self.test_result.setText(t(f"Respondeu {found.name}, mas a escolhida é a {pedal_name(self.cfg['pedal'])}.", f"{found.name} answered, but the chosen one is the {pedal_name(self.cfg['pedal'])}."))
            restyle(self.test_result, "error")
        else:
            mode = t(" · modo de atualização", " · update mode") if found.update_mode else " · pronta"
            self.test_result.setText(t(f"Respondeu: {found.name} · versão {found.version}{mode}", f"Answered: {found.name} · version {found.version}{mode}"))
            restyle(self.test_result, "ok")

    # ------------------------------------------------------------ Edit&Share
    def _es_resources(self):
        return es.find_resources(self.cfg.get("editshare_path") or None)

    def _refresh_editshare(self):
        pid = self.cfg["pedal"]
        res = self._es_resources()
        supported = pid in es.MODELS
        irs = self.win.firmware_page.project.irs
        self.es_locate.setVisible(res is None)
        self.es_names.setText("")
        if not supported:
            self.es_state.setText(t(f"Ainda não disponível para a {pedal_name(pid)}.", f"Not available yet for the {pedal_name(pid)}."))
            restyle(self.es_state, "muted")
            self.es_install.hide()
            self.es_remove.hide()
            return
        if res is None:
            self.es_state.setText(t("Edit&Share não encontrado neste PC. Se ele estiver instalado, localize a pasta.", "Edit&Share not found on this PC. If it is installed, locate the folder."))
            restyle(self.es_state, "error")
            self.es_install.hide()
            self.es_remove.hide()
            return
        names = es.installed_names(pid, res)
        mine = es.names_from_lines([ir.lines for ir in irs]) if irs else []
        if names:
            same = names == mine
            self.es_state.setText(t("● CabIR instalado", "● CabIR installed") + (t(" · mesmos IRs do banco aberto em Firmware", " · same IRs as the bank open in Firmware") if same else ""))
            restyle(self.es_state, "ok")
            self.es_names.setText(t("IRs no Edit&Share: ", "IRs in Edit&Share: ") + " · ".join(f"{i} {n}" for i, n in enumerate(names)))
            self.es_install.setText(t("Atualizar nomes dos IRs", "Update the IR names"))
            self.es_install.setVisible(bool(mine) and not same)
            self.es_remove.show()
        else:
            self.es_state.setText(t("○ O Edit&Share mostra o Bomber original.", "○ Edit&Share shows the original Bomber."))
            restyle(self.es_state, "muted")
            self.es_install.setText(t("Instalar", "Install"))
            self.es_install.show()
            self.es_remove.hide()
        self.es_install.setEnabled(bool(mine))
        self.es_install.setToolTip("" if mine else t("Abra ou monte o banco de IRs em Firmware primeiro: o Edit&Share "
                                   "mostra os nomes dos IRs que estão na pedaleira.", "Open or build the IR bank in Firmware first: Edit&Share shows the names of the IRs that are on the pedal."))

    def _es_locate(self):
        folder = QFileDialog.getExistingDirectory(self, t("Pasta do Zoom Edit&Share (a que tem bin e resources)", "Zoom Edit&Share folder (the one with bin and resources)"))
        if not folder:
            return
        res = es.resources_in(folder)
        if res is None:
            QMessageBox.warning(self, "PedalForge", t("Esta pasta não é do Edit&Share 5 (falta resources\\G3X\\Module.xml).", "This folder is not Edit&Share 5's (resources\\G3X\\Module.xml is missing)."))
            return
        self._set("editshare_path", str(res))
        self._refresh_editshare()

    def _es_run(self, fn, done_text):
        self.es_install.setEnabled(False)
        self.es_remove.setEnabled(False)
        self.es_state.setText(t("Esperando a permissão do Windows...", "Waiting for Windows' permission..."))
        restyle(self.es_state, "muted")
        task = Task(fn, self)
        self.tasks.append(task)

        def end(err=None):
            self.tasks.remove(task)
            self.es_remove.setEnabled(True)
            self._refresh_editshare()
            if err is None:
                QMessageBox.information(self, "PedalForge", done_text)
            else:
                QMessageBox.warning(self, "PedalForge", t(f"Não deu certo:\n{err}", f"It did not work:\n{err}"))
        task.done.connect(lambda _: end())
        task.failed.connect(end)
        task.start()

    def _es_install(self):
        pid, res = self.cfg["pedal"], self._es_resources()
        names = es.names_from_lines([ir.lines for ir in self.win.firmware_page.project.irs])
        out = settings.DIR / "editshare"
        if QMessageBox.question(self, "PedalForge", t("Instalar o CabIR no Edit&Share com estes IRs?\n\n", "Install CabIR in Edit&Share with these IRs?\n\n")
                                + "\n".join(f"{i}  {n}" for i, n in enumerate(names))
                                + t("\n\nUse depois de gravar este banco na pedaleira: o Edit&Share deve mostrar os "
                                "mesmos IRs que estão nela. O Module.xml original fica guardado.", "\n\nUse it after flashing this bank to the pedal: Edit&Share should show the same IRs that are on it. The original Module.xml is kept.")) != QMessageBox.Yes:
            return

        def run():
            es.build(pid, names, out, res)
            if not es.is_installed(pid, out, res):
                es.install_elevated(pid, out, res)
        self._es_run(run, t("Instalado. Se o Edit&Share estiver aberto, feche e abra de novo.", "Installed. If Edit&Share is open, close it and open it again."))

    def _es_remove(self):
        if QMessageBox.question(self, "PedalForge", t("Voltar o Edit&Share ao original (Bomber no lugar do CabIR)?", "Put Edit&Share back to the original (Bomber in place of CabIR)?")) \
                != QMessageBox.Yes:
            return
        pid, res = self.cfg["pedal"], self._es_resources()
        self._es_run(lambda: es.uninstall_elevated(pid, settings.DIR / "editshare", res),
                     t("O Edit&Share voltou ao original. Se ele estiver aberto, feche e abra de novo.", "Edit&Share is back to the original. If it is open, close it and open it again."))

    # ------------------------------------------------------------ general
    def _update(self):
        """Downloads and checks the new version, then closes: apply_update.py swaps the folders and
        opens the new one (the same updater as the 1.x loader, loader/updates.py)."""
        info = self.update_info
        if info is None:
            return
        if updates.can_self_update(info) is not None:          # from the source code, or a read-only folder
            import webbrowser
            webbrowser.open(info["url"])
            return
        fw = self.win.firmware_page
        if fw.flashing:
            QMessageBox.warning(self, "PedalForge", t("Espere a gravação na pedaleira terminar.", "Wait for the flashing to finish."))
            return
        if QMessageBox.question(self, "PedalForge", t(f"Atualizar para a versão {info['version']}?\n\nO PedalForge "
                                "baixa a versão nova do GitHub, confere o arquivo (SHA-256), fecha e abre de novo já "
                                "atualizado. A versão atual fica guardada até a nova abrir.", f"Update to version {info['version']}?\n\nPedalForge downloads the new version from GitHub, checks the file (SHA-256), closes and opens again already updated. The current version is kept until the new one opens.")) != QMessageBox.Yes:
            return
        if fw.dirty and fw.project.irs and QMessageBox.question(
                self, "PedalForge", t("O banco de IRs tem alterações que não foram salvas nem gravadas. Atualizar "
                "mesmo assim?", "The IR bank has changes that were neither saved nor flashed. Update anyway?")) != QMessageBox.Yes:
            return
        self.btn_update.setEnabled(False)
        self.update_state.setText(t(f"PedalForge {VERSION} · baixando a versão {info['version']}...", f"PedalForge {VERSION} · downloading version {info['version']}..."))
        task = Task(lambda: updates.download(info, log=lambda p: None), self)
        self.tasks.append(task)

        def ok(staging):
            self.tasks.remove(task)
            try:
                updates.start_apply(staging)
            except Exception as e:                              # noqa: BLE001
                bad(e)
                return
            self.win.updating = True                            # close without asking again
            self.win.close()

        def bad(e):
            if task in self.tasks:
                self.tasks.remove(task)
            self.btn_update.setEnabled(True)
            self.update_state.setText(t(f"PedalForge {VERSION} · versão {info['version']} disponível", f"PedalForge {VERSION} · version {info['version']} available"))
            QMessageBox.critical(self, "PedalForge", t(f"A atualização não foi feita (nada mudou):\n{e}", f"The update was not done (nothing changed):\n{e}"))
        task.done.connect(ok)
        task.failed.connect(bad)
        task.start()

    def check_updates(self, quiet=False):
        self.update_state.setText(f"PedalForge {VERSION} · procurando...")
        def fn():
            info = updates.latest()
            a, b = updates.parse(info["version"]), updates.parse(VERSION)
            return info if a and b and a > b else None
        task = Task(fn, self)
        self.tasks.append(task)

        def ok(info):
            self.tasks.remove(task)
            if info:
                ver = info["version"]
                self.update_info = info
                self.update_state.setText(t(f"PedalForge {VERSION} · versão {ver} disponível", f"PedalForge {VERSION} · version {ver} available"))
                restyle(self.update_state, "warn")
                self.btn_update.setText(t(f"Atualizar para {ver}", f"Update to {ver}") if updates.can_self_update(info) is None
                                        else "Baixar...")
                self.btn_update.show()
                if quiet:
                    self.win.statusBar().showMessage(t(f"PedalForge {ver} disponível (Configurações > Geral)", f"PedalForge {ver} available (Settings > General)"), 15000)
            else:
                self.update_state.setText(t(f"PedalForge {VERSION} · você está na mais nova", f"PedalForge {VERSION} · you are on the newest"))
                restyle(self.update_state, "muted")

        def bad(e):
            self.tasks.remove(task)
            self.update_state.setText(t(f"PedalForge {VERSION} · não consegui procurar ({e})", f"PedalForge {VERSION} · could not check ({e})"))
            restyle(self.update_state, "muted")
        task.done.connect(ok)
        task.failed.connect(bad)
        task.start()

    def diagnostics(self):
        live = self.win.live
        found = live.found or self.win.found
        lines = [f"PedalForge {VERSION} (app novo)", f"Windows {platform.version()} · Python {sys.version.split()[0]} · "
                 f"PySide6 {PYSIDE_VERSION}", f"Pedaleira escolhida: {pedal_name(self.cfg['pedal'])}",
                 f"Respondeu: {found.name} versão {found.version}" + (" (modo de atualização)" if found.update_mode
                                                                       else "") if found else "Respondeu: nada",
                 f"Porta MIDI: {self.cfg['midi_port'] or 'automática'}", f"Gravação: {self.cfg['flash_method']}"]
        try:
            ins, outs = zoom_usb.ports()
            lines.append(f"Portas MIDI: entradas {ins} · saídas {outs}")
        except Exception as e:                               # noqa: BLE001
            lines.append(f"Portas MIDI: erro {e}")
        fwp = self.win.firmware_page
        lines.append(f"Updater reconhecido: {'sim' if fwp.fw is not None else 'não'} · IRs no banco: {len(fwp.project.irs)}")
        try:
            lines.append(f"Edit&Share: {es.installed_names(self.cfg['pedal'], self._es_resources())}")
        except Exception as e:                               # noqa: BLE001
            lines.append(f"Edit&Share: erro {e}")
        last = settings.LOGS / "ultima_gravacao.txt"
        lines.append("")
        lines.append("Registro da última gravação:")
        lines.append(last.read_text(encoding="utf-8")[-6000:] if last.exists() else "(nenhuma gravação ainda)")
        return "\n".join(lines)

    def _copy_diagnostics(self):
        QApplication.clipboard().setText(self.diagnostics())
        self.copy_btn.setText(t("Diagnóstico copiado", "Diagnostics copied"))

    def _open_logs(self):
        settings.LOGS.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(settings.LOGS)                     # noqa: S606
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(settings.LOGS)])
