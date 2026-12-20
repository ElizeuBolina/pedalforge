"""Tone assistant panel in the editor (in place of the effect library while open).

The player's gear (saved once), what they want, then the patch Claude proposes plays as a preview: the open
patch is kept aside and comes back with Descartar; Usar este timbre leaves the proposal as the edited patch
(saved with Salvar no pedal, as always). Adjustments by text make new versions; any version can be heard
again. The request is copied to paste into the player's own AI chat, and the answer pasted back in a modal
(ai_dialog.py)."""
import copy
import json

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QMessageBox, QGridLayout, QHBoxLayout,
                               QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from . import ai_tone, extensions, settings
from .i18n import lang, num, t
from .widgets import Toggle  # noqa: F401  (same look as the editor's toggles)

PICKUP_TEXT = {"single": "Single coil", "humbucker": "Humbucker", "p90": "P90", "active": t("Ativo", "Active"),
               "hss": t("HSS (humbucker na ponte + 2 singles)", "HSS (bridge humbucker + 2 singles)"),
               "hsh": t("HSH (2 humbuckers + single no meio)", "HSH (2 humbuckers + middle single)")}
OUTPUT_TEXT = {"amp_input": t("Entrada de um amp", "An amp's input"),
               "fx_return": t("Retorno de efeitos (FX loop)", "Effects return (FX loop)"),
               "frfr": t("Monitores de som, caixa FRFR, PA ou mesa", "Studio monitors, FRFR speaker, PA or desk"),
               "headphones": t("Fone ou interface", "Headphones or interface")}
CHIPS = [t("Limpo", "Clean"), "Crunch", "Blues", "Rock", "Metal", t("Ambiente", "Ambient"), "Funk", "Solo"]


def _label(text="", name=None, wrap=True):
    from .editor import label
    return label(text, name, wrap=wrap)


class AiPanel(QFrame):
    closed = Signal()

    def __init__(self, editor):
        super().__init__()
        self.ed = editor
        self.cfg = editor.win.cfg
        self.setObjectName("card")
        self.ctx = None              # ai_tone.Context of the tone being made
        self.versions = []           # [(Checked, Patch)]
        self.current = -1            # the version playing
        self.original = None         # the open patch before the preview, and its number
        self.original_n = -1

        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(_label(t("Assistente de timbres", "Tone assistant"), "h2", wrap=False))
        top.addStretch(1)
        x = QPushButton(t("Fechar", "Close"))
        x.setToolTip(t("Volta para a biblioteca de efeitos (se houver um timbre gerado ainda não usado, pergunta "
                       "se fica no patch ou se volta o original)",
                       "Back to the effect library (a generated tone not used yet: asks whether it stays in the "
                       "patch or the original comes back)"))
        x.clicked.connect(self.close_panel)
        top.addWidget(x)
        v.addLayout(top)

        # gear
        self.btn_gear = QPushButton()
        self.btn_gear.setObjectName("chip")
        self.btn_gear.setCheckable(True)
        self.btn_gear.toggled.connect(self._show_gear)
        v.addWidget(self.btn_gear)
        self.gear = QWidget()
        g = QGridLayout(self.gear)
        g.setContentsMargins(0, 0, 0, 0)
        g.setVerticalSpacing(6)
        s = ai_tone.Setup.from_cfg(self.cfg.get("ai_setup"))
        self.guitar = QLineEdit(s.guitar)
        self.guitar.setPlaceholderText(t("ex.: Strato mexicana", "e.g. Mexican Strat"))
        self.pickups = QComboBox()
        for k in ai_tone.PICKUPS:
            self.pickups.addItem(PICKUP_TEXT[k], k)
        self.pickups.setCurrentIndex(ai_tone.PICKUPS.index(s.pickups))
        self.pickup_model = QLineEdit(s.pickup_model)
        self.pickup_model.setPlaceholderText(t("opcional: ex.: Seymour Duncan JB na ponte", "optional: e.g. Seymour Duncan JB in the bridge"))
        self.pickup_model.setToolTip(t("Marca e modelo dos captadores, se souber: ajuda a IA a acertar o ganho e o EQ.",
                                       "The pickups' make and model, if you know them: helps the AI get gain and EQ right."))
        self.output = QComboBox()
        for k in ai_tone.OUTPUTS:
            self.output.addItem(OUTPUT_TEXT[k], k)
        self.output.setCurrentIndex(ai_tone.OUTPUTS.index(s.output))
        self.amp = QLineEdit(s.amp)
        self.amp.setPlaceholderText(t("ex.: Fender Frontman 25R no limpo", "e.g. Fender Frontman 25R, clean"))
        self.notes = QLineEdit(s.notes)
        self.notes.setPlaceholderText(t("opcional: afinação, cordas, gosto...", "optional: tuning, strings, taste..."))
        for r, (name, w) in enumerate(((t("Guitarra", "Guitar"), self.guitar), (t("Captadores", "Pickups"), self.pickups),
                                       (t("Modelo", "Model"), self.pickup_model),
                                       (t("A pedaleira vai para", "The pedal goes to"), self.output),
                                       ("Amp", self.amp), (t("Observações", "Notes"), self.notes))):
            g.addWidget(_label(name, "muted", wrap=False), r, 0)
            g.addWidget(w, r, 1)
        for w in (self.guitar, self.pickup_model, self.amp, self.notes):
            w.editingFinished.connect(self._save_setup)
            w.textChanged.connect(lambda _=None: self._gear_title())
        self.pickups.currentIndexChanged.connect(self._save_setup)
        self.output.currentIndexChanged.connect(self._save_setup)
        v.addWidget(self.gear)

        # request
        self.request = QPlainTextEdit()
        self.request.setPlaceholderText(t("Descreva o som: \"solo do Gilmour em Comfortably Numb\", \"base de metal "
                                          "moderno apertada\"...", "Describe the sound: \"Gilmour's Comfortably Numb "
                                          "solo\", \"tight modern metal rhythm\"..."))
        self.request.setFixedHeight(64)
        v.addWidget(self.request)
        chips = QHBoxLayout()
        chips.setSpacing(4)
        for c in CHIPS:
            b = QPushButton(c)
            b.setObjectName("chip")
            b.clicked.connect(lambda _=False, c=c: self._add_word(c))
            chips.addWidget(b)
        chips.addStretch(1)
        v.addLayout(chips)
        self.from_current = QCheckBox(t("Partir do patch atual", "Start from the current patch"))
        v.addWidget(self.from_current)
        row = QHBoxLayout()
        self.btn_go = QPushButton()
        self.btn_go.setObjectName("primary")
        self.btn_go.clicked.connect(self._go)
        row.addWidget(self.btn_go)
        row.addStretch(1)
        self.btn_sent = QPushButton(t("Ver o que é enviado", "See what is sent"))
        self.btn_sent.clicked.connect(self._show_sent)
        row.addWidget(self.btn_sent)
        v.addLayout(row)

        self.status = _label("", "faint")
        v.addWidget(self.status)

        # result
        self.result = QWidget()
        rv = QVBoxLayout(self.result)
        rv.setContentsMargins(0, 4, 0, 0)
        rv.setSpacing(6)
        self.title = _label("", "h3")
        rv.addWidget(self.title)
        self.summary = _label("", "muted")
        rv.addWidget(self.summary)
        self.why = _label("", "faint")
        rv.addWidget(self.why)
        self.warn = _label("", "warn")
        rv.addWidget(self.warn)
        self.tip = QFrame()
        self.tip.setObjectName("tipBox")
        self.tip.setStyleSheet("QFrame#tipBox { background: #1b2a20; border: 1px solid #2f6b47; border-radius: 8px; }")
        tv = QVBoxLayout(self.tip)
        tv.setContentsMargins(10, 8, 10, 8)
        tv.setSpacing(6)
        self.tip_text = _label("", None)
        tv.addWidget(self.tip_text)
        b = QPushButton(t("Abrir Firmware (NAM e CabIR)", "Open Firmware (NAM and CabIR)"))
        b.setToolTip(t("A aba onde você carrega capturas NAM e IRs de caixa na pedaleira",
                       "The tab where you load NAM captures and cabinet IRs into the pedal"))
        b.clicked.connect(self._open_rig)
        tr = QHBoxLayout()
        tr.addWidget(b)
        b = QPushButton(t("Procurar no TONE3000", "Browse TONE3000"))
        b.setToolTip(t("Escolha uma captura NAM no TONE3000 (abre no navegador) e o PedalForge baixa",
                       "Pick a NAM capture on TONE3000 (opens in the browser) and PedalForge downloads it"))
        b.clicked.connect(self._t3k)
        tr.addWidget(b)
        tr.addStretch(1)
        tv.addLayout(tr)
        self.tip.hide()
        rv.addWidget(self.tip)
        self.vrow = QHBoxLayout()
        self.vrow.setSpacing(4)
        self.vgroup = QButtonGroup(self)
        self.vgroup.idClicked.connect(self._pick_version)
        rv.addLayout(self.vrow)
        arow = QHBoxLayout()
        self.adjust = QLineEdit()
        self.adjust.setPlaceholderText(t("Ajustar: \"menos grave\", \"tira o delay\"...", "Adjust: \"less bass\", \"remove the delay\"..."))
        self.adjust.returnPressed.connect(self._adjust)
        arow.addWidget(self.adjust, 1)
        self.btn_adjust = QPushButton(t("Ajustar", "Adjust"))
        self.btn_adjust.clicked.connect(self._adjust)
        arow.addWidget(self.btn_adjust)
        rv.addLayout(arow)
        brow = QHBoxLayout()
        self.btn_use = QPushButton(t("Usar este timbre", "Use this tone"))
        self.btn_use.setObjectName("primary")
        self.btn_use.setToolTip(t("Fica como o patch editado; grave com \"Salvar no pedal\".",
                                  "It stays as the edited patch; keep it with \"Save to pedal\"."))
        self.btn_use.clicked.connect(self._use)
        brow.addWidget(self.btn_use)
        self.btn_drop = QPushButton(t("Descartar", "Discard"))
        self.btn_drop.setToolTip(t("Volta o patch como estava antes do assistente", "Brings the patch back as it was before the assistant"))
        self.btn_drop.clicked.connect(self._drop)
        brow.addWidget(self.btn_drop)
        brow.addStretch(1)
        rv.addLayout(brow)
        self.result.hide()
        v.addWidget(self.result)
        v.addStretch(1)

        self._show_gear(not s.guitar)
        self.btn_gear.setChecked(not s.guitar)
        self.refresh_mode()

    # ------------------------------------------------------------ state
    def setup(self):
        return ai_tone.Setup(guitar=self.guitar.text().strip(), pickups=self.pickups.currentData(),
                             pickup_model=self.pickup_model.text().strip(), output=self.output.currentData(),
                             amp=self.amp.text().strip(), notes=self.notes.text().strip())

    def _save_setup(self):
        self.cfg["ai_setup"] = self.setup().to_cfg()
        settings.save(self.cfg)
        self._gear_title()

    def _gear_title(self):
        s = self.setup()
        what = ", ".join(x for x in (s.guitar, PICKUP_TEXT[s.pickups], OUTPUT_TEXT[s.output]) if x)
        self.btn_gear.setText(("▾ " if self.btn_gear.isChecked() else "▸ ") + t("Seu equipamento: ", "Your gear: ") + what)

    def _show_gear(self, on):
        self.gear.setVisible(on)
        self._gear_title()

    def refresh_mode(self):
        """The button's text and tip (also after Configurações changes the assistant's settings)."""
        text, tip = self.sender().button()
        self.btn_go.setText(text)
        self.btn_go.setToolTip(tip)

    def sender(self):
        """How the messages reach the AI: an add-on's sender when it is available, copy and paste otherwise."""
        s = extensions.tone_sender
        return s if s is not None and s.available(self) else PASTE

    def run_dialog(self, dlg):
        """Shows the modal; tests replace this to answer it."""
        return dlg.exec() == QDialog.Accepted

    def _add_word(self, w):
        txt = self.request.toPlainText().rstrip()
        self.request.setPlainText((txt + ", " if txt else "") + w.lower())

    # ------------------------------------------------------------ asking
    def _new_tone(self):
        """A new tone from the request: the context and versions start over (the preview stays until replaced)."""
        self.ctx = self.ed.ai_context()
        self.versions, self.current = [], -1
        self.tip_shown = False       # the NAM/IR tip pops up once per tone, not at every adjustment
        self._fill_versions()

    def first_text(self):
        """The first request of a tone, for a sender that keeps the system prompt apart (the chat's own text
        is paste_request)."""
        ctx = self.ed.ai_context()
        cur = self.ed.patch if self.from_current.isChecked() else None
        if self.original is not None and cur is not None:       # the open patch, not a preview
            cur = self.original
        return ai_tone.user_message(ctx, self.setup(), self.request.toPlainText(), lang(), cur)

    def paste_request(self):
        """The whole request as one text for an AI chat (the modal copies it)."""
        ctx = self.ed.ai_context()
        cur = (self.original or self.ed.patch) if self.from_current.isChecked() else None
        return ai_tone.copy_paste_prompt(ctx, self.setup(), self.request.toPlainText(), lang(), cur)

    def _go(self):
        if not self.request.toPlainText().strip():
            self.status.setText(t("Descreva o som que você quer.", "Describe the sound you want."))
            return
        if self.ed.patch is None:
            self.status.setText(t("Conecte a pedaleira e abra um patch primeiro.", "Connect the pedal and open a patch first."))
            return
        self._save_setup()
        self._new_tone()
        self.sender().first(self)

    def alert(self, title, text, details=(), ok=None, cancel=None):
        """A clear alert for something that went wrong (the panel's status line is easy to miss).
        details: the technical lines, behind "Mostrar detalhes". True = the main button was clicked."""
        box = QMessageBox(QMessageBox.Warning, "PedalForge", f"<b>{title}</b>", parent=self)
        box.setInformativeText(text)
        if details:
            box.setDetailedText("\n".join(details))
        go = box.addButton(ok or "OK", QMessageBox.AcceptRole)
        if cancel:
            box.addButton(cancel, QMessageBox.RejectRole)
        return self.run_alert(box) is go

    def run_alert(self, box):
        """Shows the alert; tests replace this. Returns the button clicked."""
        box.exec()
        return box.clickedButton()

    # ------------------------------------------------------------ answers
    def handle_answer(self, txt):
        """An answer from the AI (pasted, or brought by a sender): a new version, or a correction request."""
        try:
            answer = ai_tone.parse_answer(txt)
        except ai_tone.AnswerError:
            self._correct(t("Não achei o timbre na resposta colada", "I could not find the tone in the pasted answer"),
                          t("A resposta não tem o timbre no formato que o PedalForge lê (um bloco JSON). Talvez só "
                            "parte da resposta tenha sido copiada.", "The answer does not have the tone in the format "
                            "PedalForge reads (a JSON block). Maybe only part of the answer was copied."),
                          ["your answer had no JSON patch; answer with the patch as JSON"])
            return
        checked = ai_tone.check(answer, self.ed.ai_context(), self.setup())
        if not checked.ok:
            self._correct(t("A resposta da IA tem problemas", "The AI's answer has problems"),
                          t("O timbre usa algo que a sua pedaleira não aceita (efeito que não existe, DSP demais, "
                            "amps ou caixas que não combinam...).", "The tone uses something your pedal does not "
                            "accept (an effect it does not have, too much DSP, amps or cabinets that do not match...)."),
                          checked.errors)
            return
        self.status.setText("")
        self._add_version(checked)

    def _correct(self, title, why, errors):
        self.sender().correct(self, title, why, errors)

    # ------------------------------------------------------------ versions and preview
    def _add_version(self, checked):
        if self.original is None:
            self.original = copy.deepcopy(self.ed.patch)
            self.original_n = self.ed.program
        p = ai_tone.to_patch(checked, self.ed.ai_context(), self.original)
        self.versions.append((checked, p))
        self._fill_versions()
        self._pick_version(len(self.versions) - 1)
        self.result.show()
        self._tip_alert(checked)

    def _tip_alert(self, checked):
        """Configurações > Assistente de IA: an alert with the NAM/IR tip, once per tone, with "Não mostrar
        este aviso de novo". The tip also stays under the tone."""
        tip = rig_tip(checked, self.ed.ai_context(), self.setup())
        if not tip or getattr(self, "tip_shown", False) or not self.cfg.get("ai_tip_alert", True):
            return
        self.tip_shown = True
        box = QMessageBox(QMessageBox.Information, "PedalForge",
                          "<b>" + t("Uma captura NAM ou um IR deixaria este timbre mais perto",
                                    "A NAM capture or an IR would get this tone closer") + "</b>", parent=self)
        box.setInformativeText(tip.replace("💡 ", "") + "\n\n" + t(
            "O timbre já está montado com o que a pedaleira tem. A dica fica também embaixo do timbre.",
            "The tone is already built with what the pedal has. The tip also stays under the tone."))
        dont = QCheckBox(t("Não mostrar este aviso de novo", "Don't show this alert again"))
        box.setCheckBox(dont)
        acts = {}
        for d in checked.tip_use[:2]:                       # downloads that already suit: first
            b = box.addButton(t("Usar: ", "Use: ") + _short(d.get("title") or d["file"]), QMessageBox.ActionRole)
            acts[b] = lambda d=d: self._use_download(d)
        if checked.tip_nam:
            b = box.addButton(t("Procurar NAM no TONE3000", "Find a NAM on TONE3000"), QMessageBox.ActionRole)
            acts[b] = lambda: self._t3k(checked.tip_nam)
        if checked.tip_ir:
            b = box.addButton(t("Procurar IR no TONE3000", "Find an IR on TONE3000"), QMessageBox.ActionRole)
            acts[b] = lambda: self._t3k_ir(checked.tip_ir)
        if not acts:
            b = box.addButton(t("Procurar no TONE3000", "Browse TONE3000"), QMessageBox.ActionRole)
            acts[b] = self._t3k
        go = box.addButton(t("Abrir Firmware (NAM e CabIR)", "Open Firmware (NAM and CabIR)"), QMessageBox.AcceptRole)
        acts[go] = self._open_rig
        box.addButton("OK", QMessageBox.RejectRole)
        clicked = self.run_alert(box)
        if dont.isChecked():
            self.cfg["ai_tip_alert"] = False
            settings.save(self.cfg)
        if clicked in acts:
            acts[clicked]()

    def _fill_versions(self):
        for b in self.vgroup.buttons():
            self.vgroup.removeButton(b)
            b.deleteLater()
        while self.vrow.count():
            it = self.vrow.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if len(self.versions) > 1:
            self.vrow.addWidget(_label(t("Versões:", "Versions:"), "faint", wrap=False))
            for k in range(len(self.versions)):
                b = QPushButton(f"v{k + 1}")
                b.setObjectName("chip")
                b.setCheckable(True)
                self.vgroup.addButton(b, k)
                self.vrow.addWidget(b)
        self.vrow.addStretch(1)

    def _pick_version(self, k):
        self.current = k
        checked, p = self.versions[k]
        if self.vgroup.button(k):
            self.vgroup.button(k).setChecked(True)
        lim = self.ctx.limit_for(e for e, _, _ in checked.slots) if self.ctx else 0
        self.title.setText(f"{p.name} · DSP {num(checked.dsp, 1)} / {num(lim, 0)}")
        self.summary.setText(checked.summary)
        self.why.setText("\n".join("• " + w for w in checked.why))
        self.warn.setText("\n".join("⚠ " + w for w in checked.warnings))
        self.warn.setVisible(bool(checked.warnings))
        tip = rig_tip(checked, self.ed.ai_context(), self.setup())
        self.tip_text.setText(tip)
        self.tip.setVisible(bool(tip))
        self.ed.ai_show(copy.deepcopy(p))

    def _open_rig(self):
        self.ed.win._go(1)

    def _t3k(self, term=""):
        """The tip's "Procurar (NAM) no TONE3000": the NAM page, and TONE3000's picker for a capture of the right
        kind (a pedal into an amp's input, an amp otherwise); term: what the AI says to search for."""
        self._open_rig()
        out = self.setup().output
        self.ed.win.firmware_page.t3k_nam("pedal" if out == "amp_input" else "amp" if out == "fx_return" else None,
                                          term)

    def _t3k_ir(self, term=""):
        """The tip's "Procurar IR no TONE3000": the CabIR page and TONE3000's picker for a cabinet IR."""
        self._open_rig()
        self.ed.win.firmware_page.t3k_ir_for_tone(term)

    def _use_download(self, d):
        """The tip's "Usar: ...": a download the AI picked goes to the Firmware page (build and flash there)."""
        self._open_rig()
        self.ed.win.firmware_page.t3k_use(d["path"])

    def _adjust(self):
        text = self.adjust.text().strip()
        if not text or not self.versions:
            return
        msg = ai_tone.adjust_message(text)
        if self.current != len(self.versions) - 1:       # adjusting an older version: say which
            d = ai_tone.describe_patch(self.versions[self.current][1], self.ctx)
            msg = (f"Start from version {self.current + 1} instead of the last one: "
                   + json.dumps(d, ensure_ascii=False) + "\n" + msg)
        self.adjust.clear()
        self.sender().follow_up(self, msg, t("<b>Ajuste copiado</b> para a área de transferência.",
                                             "<b>Adjustment copied</b> to the clipboard."))

    def _use(self):
        """The preview stays as the edited patch: the assistant lets go of the original."""
        self.original, self.original_n = None, -1
        self.result.hide()
        self.status.setText(t("Timbre no patch. Use \"Salvar no pedal\" para gravar.", "Tone in the patch. Use \"Save to pedal\" to keep it."))

    def _drop(self):
        if self.original is not None and self.ed.program == self.original_n:
            self.ed.ai_show(self.original)
        self.original, self.original_n = None, -1
        self.result.hide()
        self.status.setText("")

    def patch_left(self):
        """The editor opened another patch: a preview there is no longer ours to undo."""
        if self.original is not None and self.ed.program != self.original_n:
            self.original, self.original_n = None, -1
            self.result.hide()

    def release(self):
        """Lets go of the tone in progress: a preview gives the open patch back."""
        if self.original is not None:
            self._drop()

    def ask_close(self):
        """Before the panel closes: a generated tone not used yet asks Manter (as Usar este timbre), Descartar
        (the original patch comes back) or Cancelar (the panel stays). True = it may close."""
        if self.original is None:
            return True
        box = QMessageBox(QMessageBox.Question, "PedalForge",
                          "<b>" + t("Manter o timbre gerado?", "Keep the generated tone?") + "</b>", parent=self)
        box.setInformativeText(t("O timbre do assistente está tocando, mas ainda não foi usado. Manter deixa ele "
                                 "como o patch editado; Descartar volta o patch como estava.",
                                 "The assistant's tone is playing but was not used yet. Keep leaves it as the "
                                 "edited patch; Discard brings the patch back as it was."))
        keep = box.addButton(t("Manter", "Keep"), QMessageBox.AcceptRole)
        drop = box.addButton(t("Descartar", "Discard"), QMessageBox.DestructiveRole)
        cancel = box.addButton(t("Cancelar", "Cancel"), QMessageBox.RejectRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(cancel)
        clicked = self.run_alert(box)
        if clicked is keep:
            self._use()
        elif clicked is drop:
            self._drop()
        else:
            return False
        return True

    def close_panel(self):
        if self.ask_close():
            self.closed.emit()

    def _show_sent(self):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox
        ctx = self.ed.ai_context()
        text = (ai_tone.system_prompt(ctx) + "\n----\n" + self.first_text()) if self.ed.patch is not None else \
            ai_tone.system_prompt(ctx)
        d = QDialog(self)
        d.setWindowTitle(t("O que é copiado para a IA", "What is copied for the AI"))
        d.resize(760, 560)
        lv = QVBoxLayout(d)
        lv.addWidget(_label(t("Só este texto é copiado para você colar no chat da IA (nada de áudio nem de arquivos).",
                              "Only this text is copied for you to paste into the AI chat (no audio, no files)."), "muted"))
        box = QPlainTextEdit(text)
        box.setReadOnly(True)
        lv.addWidget(box, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(d.reject)
        lv.addWidget(bb)
        d.exec()


class PasteSender:
    """The assistant's own way to reach an AI: each message goes to the clipboard and the answer is pasted
    back in the modal (ai_dialog.py). An add-on's sender (extensions.set_tone_sender) has the same methods and
    hands each answer to panel.handle_answer(text)."""

    def available(self, panel):
        return True

    def button(self):
        """The text and tip of the panel's main button."""
        return (t("Gerar timbre", "Make tone"),
                t("Copia o pedido para você colar no chat da sua IA (Claude, ChatGPT, Gemini...) e traz o timbre da "
                  "resposta.", "Copies the request to paste into your AI chat (Claude, ChatGPT, Gemini...) and "
                  "brings the tone from the answer."))

    def first(self, panel):
        """A new tone: the whole request, for a new chat."""
        from .ai_dialog import SendDialog
        text = panel.paste_request()
        QApplication.clipboard().setText(text)
        dlg = SendDialog(panel, clip=text)
        if panel.run_dialog(dlg):
            panel.handle_answer(dlg.answer)

    def follow_up(self, panel, text, intro):
        """An adjustment or a correction, in the same chat; intro: what the modal says was copied."""
        from .ai_dialog import SendDialog
        QApplication.clipboard().setText(text)
        dlg = SendDialog(panel, clip=text, intro=intro, first=False)
        if panel.run_dialog(dlg):
            panel.handle_answer(dlg.answer)

    def correct(self, panel, title, why, errors):
        """An answer that cannot be used: says so in an alert, copies the correction request and opens the
        paste step again."""
        msg = ai_tone.repair_message(errors)
        QApplication.clipboard().setText(msg)
        if not panel.alert(title, why + "<br><br>" + t("<b>Um pedido de correção foi copiado.</b> Cole na <b>mesma "
                                                       "conversa</b> da IA, envie e traga a nova resposta.",
                                                       "<b>A correction request was copied.</b> Paste it into the "
                                                       "<b>same chat</b>, send it and bring the new answer back."),
                           errors, ok=t("Colar a nova resposta", "Paste the new answer"), cancel=t("Cancelar", "Cancel")):
            return
        self.follow_up(panel, msg, t("<b>Pedido de correção copiado</b> para a área de transferência.",
                                     "<b>Correction request copied</b> to the clipboard."))


PASTE = PasteSender()


def _short(text, n=34):
    text = str(text)
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def rig_tip(checked, ctx, setup):
    """What to show under the tone about NAM and cabinet IRs: the AI's suggestion, or, when it gave none and
    the tone uses neither, a plain hint for the pedal's output (a cabinet IR only where there is no real
    speaker; into an amp, a NAM capture of the preamp or of the drive pedal)."""
    head = t("💡 Para chegar mais perto: ", "💡 To get closer: ")
    if checked.rig_tip or checked.tip_nam or checked.tip_ir or checked.tip_use:
        parts = [checked.rig_tip] if checked.rig_tip else []
        if not checked.rig_tip:
            if checked.tip_nam:
                parts.append(t(f"uma captura NAM: {checked.tip_nam}.", f"a NAM capture: {checked.tip_nam}."))
            if checked.tip_ir:
                parts.append(t(f"um IR de caixa: {checked.tip_ir}.", f"a cabinet IR: {checked.tip_ir}."))
        if checked.tip_use:
            parts.append(t("Você já baixou: ", "You already downloaded: ")
                         + "; ".join(d.get("title") or d["file"] for d in checked.tip_use) + ".")
        if checked.tip_note:
            parts.append(checked.tip_note)
        return head + " ".join(parts)
    if any(e.id in ctx.hosts and not e.empty for e, on, _ in checked.slots if on):
        return ""                                             # it already plays the pedal's NAM or CabIR
    amp = next((e.name for e, on, _ in checked.slots if on and e.cat == "amp" and not e.custom), "")
    drive = next((e.name for e, on, _ in checked.slots if on and e.cat == "drv"), "")
    if setup.output in ("frfr", "headphones"):
        what = t(f" parecido com o {amp}", f" like the {amp}") if amp else ""
        return head + t(f"um IR de uma caixa real (CabIR) ou uma captura NAM de um amp de verdade{what} costuma soar "
                        "bem mais natural em fones e monitores que o amp e a caixa da Zoom. Carregue pela aba "
                        "Firmware e o assistente passa a usá-los.", f"an IR of a real cabinet (CabIR) or a NAM capture "
                        f"of a real amp{what} usually sounds much more natural on headphones and monitors than the "
                        "Zoom amp and cabinet. Load them in the Firmware tab and the assistant will use them.")
    if setup.output == "fx_return" and amp:
        return head + t(f"o falante do seu amp já faz o papel da caixa, então um IR não entra aqui. Uma captura NAM "
                        f"só do pré-amp (sem caixa) de um amp parecido com o {amp} costuma soar mais real que o amp "
                        "da Zoom.", f"your amp's speaker already does the cabinet's job, so an IR does not apply here. "
                        f"A NAM capture of just the preamp (no cabinet) of an amp like the {amp} usually sounds more "
                        "real than the Zoom amp.")
    if setup.output in ("amp_input", "fx_return") and drive:
        return head + t(f"uma captura NAM de um pedal parecido com o {drive} pode chegar mais perto que a simulação "
                        "da Zoom. IR de caixa não entra aqui: o falante do amp faz esse papel.", f"a NAM capture of a "
                        f"pedal like the {drive} can get closer than Zoom's model. A cabinet IR does not apply here: "
                        "the amp's speaker does that job.")
    return ""
