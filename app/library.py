"""The user's pedals as files (.pfpedal, loader/pedal_pkg.py), as the Efeitos page uses them: where each one goes
in the next G3 image (settings "library_g3": [{"id", "host"}]; the Firmware page builds it with
g3/library/build_pedal.py), its size, and the dialog that chooses the Zoom effect it replaces. Importing and
removing are on the Efeitos page. Nothing here writes to the pedal."""
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QLabel, QVBoxLayout

from .i18n import num, t
from . import device, settings  # noqa: F401  (device puts loader/ on sys.path)

import pedal_pkg  # noqa: E402

RHYTHM_FREE = 87404      # what "rhythm without drums" frees (g3_rhythm.FREED)
ART = 512                # the pedal's screen in the image, about
SUGGESTED = (11, 3, 8, 14, 12, 13)   # MonoSynth, Slicer, BitCrush, WarpPhaser, SeqFilter, RndmFilter


def label(text="", name=None, wrap=False):
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def kb(n):
    return f"{num(n / 1024, 1)} KB"


def pedal_bytes(m):
    s = m.get("sizes") or {}
    return sum(int(s.get(k) or 0) for k in ("code", "const", "data")) or None


def placed(cfg):
    """{pedal id: host effect ID} set for the next G3 image."""
    out = {}
    for it in cfg.get("library_g3") or []:
        if isinstance(it, dict) and it.get("id"):
            out[it["id"]] = int(it.get("host", -1))
    return out


def set_placed(cfg, pid, host):
    items = [it for it in (cfg.get("library_g3") or []) if isinstance(it, dict) and it.get("id") != pid]
    if host is not None:
        items.append({"id": pid, "host": int(host)})
    cfg["library_g3"] = items


class PlaceDialog(QDialog):
    """Which Zoom effect the pedal replaces in the next G3 image."""

    def __init__(self, page, m):
        super().__init__(page)
        self.page, self.m = page, m
        win = page.win
        self.setWindowTitle(t(f"Colocar {m['name']} na pedaleira", f"Put {m['name']} on the pedal"))
        self.setMinimumWidth(560)
        v = QVBoxLayout(self)
        v.setSpacing(10)
        v.addWidget(label(t("O pedal entra na próxima imagem da G3 no lugar de um efeito da Zoom. Esse efeito some da "
                            "lista da pedaleira, e o pedal aparece com o nome dele. Patches que usavam o efeito passam a "
                            "tocar o pedal. Nada é gravado agora: grave pela página Firmware.",
                            "The pedal goes in the next G3 image in place of a Zoom effect. That effect leaves the pedal's "
                            "list and the pedal shows up with its own name. Patches that used the effect play the pedal "
                            "instead. Nothing is flashed now: flash from the Firmware page."), "muted", wrap=True))
        v.addWidget(label(t("No lugar de:", "In place of:")))
        self.combo = QComboBox()
        v.addWidget(self.combo)
        self.note = label("", "muted", wrap=True)
        v.addWidget(self.note)
        self.rhythm = QCheckBox(t("Ligar \"ritmo sem bateria\" (libera 85 KB; o metrônomo continua com o clique)",
                                  "Turn on \"rhythm without drums\" (frees 85 KB; the metronome keeps its click)"))
        v.addWidget(self.rhythm)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(t("Colocar", "Put it"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.ok = bb.button(QDialogButtonBox.Ok)

        fw = getattr(getattr(win, "firmware_page", None), "fw", None)
        if fw is None or fw.pedal.id != "g3":
            self.note.setText(t("Indique o updater oficial da G3 2.10 em Configurações primeiro.",
                                "Point to the official G3 2.10 updater in Settings first."))
            self.combo.setEnabled(False)
            self.rhythm.hide()
            self.ok.setEnabled(False)
            return
        import build_pedal as bp
        from .firmware import effect_names
        names = effect_names("g3")
        h = bp.hosts(fw.mem)
        fwp = win.firmware_page
        taken = {9: "CabIR"} if fwp.project.irs else {}
        for pid, host in placed(win.cfg).items():
            if pid != m["id"]:
                taken[host] = pid
        current = placed(win.cfg).get(m["id"])
        from .effects_page import budget, disabled, freeable
        removed = {i for i in disabled(win.cfg) if freeable(i) > 0}   # Efeitos: marked to leave, first (code goes too)
        allowed = []
        for eid in sorted(h, key=lambda i: (i not in removed, i not in SUGGESTED,
                                            SUGGESTED.index(i) if i in SUGGESTED else 0,
                                            names.get(i, h[i]["name"]).lower())):
            why = bp.host_problem(h, eid, len(m["knobs"]))
            if why or eid in taken:
                continue
            allowed.append(eid)
            tag = (t(f"  (removido: libera {kb(freeable(eid))})", f"  (removed: frees {kb(freeable(eid))})")
                   if eid in removed else t("  (sugestão)", "  (suggested)") if eid in SUGGESTED else "")
            self.combo.addItem(f"{names.get(eid, h[eid]['name'])}  ·  ID {eid}{tag}", eid)
        if current in allowed:
            self.combo.setCurrentIndex(allowed.index(current))

        need = (pedal_bytes(m) or 0) + ART + 12
        b = budget(win)                                 # the next image: room and what takes it (Efeitos page)
        free_now = b["total"] - b["in_use"] + (need if current is not None else 0)
        on = bool(win.cfg.get("g3_no_rhythm"))
        self.needs_rhythm = not on and need > free_now
        fits_with = need <= free_now + (0 if on else RHYTHM_FREE)
        text = t(f"Ocupa cerca de {kb(need)}. Livre agora para pedais: {kb(max(0, free_now))}",
                 f"Takes about {kb(need)}. Free for pedals now: {kb(max(0, free_now))}")
        text += t(" (já sem a bateria do ritmo)." if on else " (com a bateria do ritmo).",
                  " (rhythm drums already off)." if on else " (with the rhythm drums).")
        if not fits_with:
            text += t(" Não cabe nem sem a bateria: tire IRs do CabIR ou outros pedais.",
                      " It does not fit even without the drums: remove CabIR IRs or other pedals.")
        elif self.needs_rhythm:
            text += t(" Para caber, é preciso tirar a bateria do ritmo.", " To fit, the rhythm drums must go.")
        text += t(" Já conta IRs, NAM, outros pedais, afinador, 372 MHz e os efeitos removidos (página Efeitos); a "
                  "conta exata sai ao gerar a imagem.", " It already counts IRs, NAM, other pedals, tuner, 372 MHz and "
                  "the removed effects (Efeitos page); the exact count comes when the image is built.")
        self.note.setText(text)
        self.rhythm_offered = not on
        self.rhythm.setVisible(not on)
        self.rhythm.setChecked(self.needs_rhythm)
        self.rhythm.toggled.connect(lambda c: self.ok.setEnabled(c or not self.needs_rhythm))
        self.ok.setEnabled(bool(allowed) and fits_with)

    def choice(self):
        return self.combo.currentData(), getattr(self, "rhythm_offered", False) and self.rhythm.isChecked()
