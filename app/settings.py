r"""App settings in app.json, in %APPDATA%\pedalforge on Windows (see _config_dir). The first time, the loader's paths
(loader.json: updater, IR folder, output folder) are taken as a start."""
import json
import os
import sys
from pathlib import Path



def _config_dir():
    """%APPDATA%\\pedalforge on Windows, ~/Library/Application Support/pedalforge on macOS,
    $XDG_CONFIG_HOME (or ~/.config)/pedalforge elsewhere."""
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home())) / "pedalforge"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "pedalforge"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "pedalforge"


DIR = _config_dir()
FILE = DIR / "app.json"
DEFAULTS = {
    "pedal": None, "remember": False, "updater": {}, "ir_folder": "", "output": "", "project": "",
    "patch_names": {},
    "midi_port": "",                     # "" = find the ZOOM port by itself
    "flash_method": "usb",               # usb | official (Zoom's updater, with a copy carrying the image)
    "keep_images": True,                 # every image written stays in "output"
    "warn_replaced": True,               # before flashing, say which pedal effects the image replaces or empties
    "editshare_path": "",                # Edit&Share resources folder, when not found by itself
    "dsp_limit": 210.0, "dsp_warn": 190.0, "dsp_bad": 210.0,
    "g3_boost": False,                   # G3 "unlocked processing": images at 372 MHz and the editor's limit 210 -> 260
    "g3_tuner": False,                   # G3 improved tuner (g3/g3_tuner.py) in the images PedalForge builds
    "g3_no_rhythm": False,               # G3 without the rhythm's drum sounds, metronome kept (g3/g3_rhythm.py)
    "wheel_step": "normal",              # normal (1, or ~1% on delay times) | fine (always 1)
    "wheel_invert": False,
    "live_edit": True,                   # changes play on the pedal at once
    "confirm_store": True,
    "auto_save": True,                   # G3: leaving an edited patch keeps the changes (off: asks)
    "auto_save_g5": False,               # the same for the G5, off by default (a G5 often runs with AUTO SAVE off)
    "library_fit_only": False,           # effect library: hide the effects that do not fit the patch's DSP
    "ir_taps": 1024, "ir_normalize": True, "ir_trim": True,
    "check_updates": True,
    "syx_folder": "",
    "backup_dir": "",                    # patch backups; "" = Documents\PedalForge\Backups
    "slot9": "cabir",                    # what ID 9 is on the pedal: cabir, nam_full, nam_eco or bomber (DSP costs)
    "slot9_irs": None,                   # display names of the IRs flashed with it (None = not known)
    "slot9_g5": "cabir",                 # the same for the G5 (cabir, nam_full or bomber: its NAM is full rate only)
    "slot9_irs_g5": None,
    "hosts_g5": None,                    # G5 with NAM and/or CabIR in chosen effects: {"9": [kind, irs], "2": [...]}
    "hosts_g3": None,                    # G3 library pedals flashed in place of effects: {"11": ["pedal", [...]]},
                                         # and the effects removed: {"4": ["off", null]}
    "library_g3": [],                    # Biblioteca: pedals for the next G3 image [{"id", "host"}]
    "g3_disabled": [],                   # Efeitos: G3 effect IDs marked to leave the next image
    "fx_collapsed": [],                  # Efeitos: the types whose group of cards is closed
    "rig": {},                           # what PedalForge flashed on each pedal, for the tone assistant (settings.rig)
    "rig_manual": {},                    # what is on each pedal, told by hand (flashed on another PC): settings.rig_manual
    "last_flash": {},                    # the last image flashed on each pedal, as a reference (settings.last_flash)
    "language": "",                      # "" = Windows' language, "pt" or "en" (the tour and new screens so far)
    "tour_done": False,                  # first-run tour: shown at every start until "Não mostrar mais"
    "ai_tip_alert": True,                # an alert when a NAM capture or cabinet IR would suit the tone better
    "ai_setup": {},                      # the player's gear (ai_tone.Setup)
    "nam": {},                           # Firmware > NAM: {capture, option, irs} (core.NamProject without format)
}
OLD_BACKUPS = DIR / "backups"            # where backups went before backup_dir existed


def _from_loader():
    try:
        d = json.loads((DIR / "loader.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {"ir_folder": d.get("ir_folder", ""), "output": d.get("output", "")}
    if d.get("updater") and d.get("pedal"):
        out["updater"] = {d["pedal"]: d["updater"]}
    return out


def load():
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = _from_loader()
    import copy
    return {**copy.deepcopy(DEFAULTS), **{k: v for k, v in data.items() if k in DEFAULTS}}


LOGS = DIR / "logs"


def default_backups():
    """Documents\\PedalForge\\Backups (the real Documents folder, also when it was moved to OneDrive)."""
    try:
        from PySide6.QtCore import QStandardPaths
        docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
    except ImportError:
        docs = ""
    return Path(docs or Path.home() / "Documents") / "PedalForge" / "Backups"


def slot9(cfg, pedal):
    """(what ID 9 is, display names of its IRs or None) on that pedal ("g3" / "g5"): each pedal has its own,
    set when PedalForge flashes it or by hand in Configurações."""
    if pedal == "g5":
        kind = cfg.get("slot9_g5") or "cabir"
        return (kind if kind in ("cabir", "nam_full", "bomber") else "cabir"), cfg.get("slot9_irs_g5")
    return cfg.get("slot9") or "cabir", cfg.get("slot9_irs")


def auto_save(cfg, pedal):
    """The editor's "Salvar automaticamente" on that pedal ("g3" / "g5"): each pedal keeps its own."""
    return bool(cfg.get("auto_save_g5") if pedal == "g5" else cfg.get("auto_save"))


def set_auto_save(cfg, pedal, on):
    cfg["auto_save_g5" if pedal == "g5" else "auto_save"] = bool(on)


def set_slot9(cfg, pedal, kind, irs):
    """ID 9 only (chosen by hand in Configurações, or an image that changes only ID 9): on the G5 it
    also forgets the hosts of an image with the NAM/CabIR in other effects."""
    if pedal == "g5":
        cfg["slot9_g5"], cfg["slot9_irs_g5"] = kind, irs
        cfg["hosts_g5"] = None
    else:
        cfg["slot9"], cfg["slot9_irs"] = kind, irs
    if isinstance(cfg.get("rig"), dict):          # chosen by hand: the capture and IR files are not known
        cfg["rig"].pop(pedal, None)


def rig(cfg, pedal):
    """What PedalForge flashed on that pedal, for the tone assistant: {"nam": the capture's name,
    "label": its name on the art, "ir_files": {"effect ID": [IR file names]}}; {} when not known.
    Each pedal keeps its own (set by set_rig when an image is flashed)."""
    r = (cfg.get("rig") or {}).get(pedal)
    if isinstance(r, dict):
        return r
    # settings from before 2.7: one NAM page for both pedals; its capture is this pedal's only when no
    # other pedal has a NAM
    def has_nam(p):
        return any(k.startswith("nam") for k, _ in hosts(cfg, p).values())
    cap = (cfg.get("nam") or {}).get("capture") or ""
    other = "g3" if pedal == "g5" else "g5"
    if cap and has_nam(pedal) and not has_nam(other):
        return {"nam": Path(cap).stem}
    return {}


def set_rig(cfg, pedal, r):
    if not isinstance(cfg.get("rig"), dict):
        cfg["rig"] = {}
    cfg["rig"][pedal] = r


def rig_manual(cfg, pedal):
    """What the player says is on that pedal (Configurações > Assistente de IA), for a pedal flashed on another
    PC: {"nam": the capture's name, "irs": [IR names, in the IR knob's order]}; {} when not given."""
    r = (cfg.get("rig_manual") or {}).get(pedal)
    if not isinstance(r, dict):
        return {}
    nam = str(r.get("nam") or "").strip()
    irs = [str(x).strip() for x in (r.get("irs") or []) if str(x).strip()]
    return {k: v for k, v in (("nam", nam), ("irs", irs)) if v}


def set_rig_manual(cfg, pedal, nam, irs):
    """nam "" and irs [] forget it (a flash from this PC tells what is on the pedal again)."""
    if not isinstance(cfg.get("rig_manual"), dict):
        cfg["rig_manual"] = {}
    nam = str(nam or "").strip()
    irs = [str(x).strip() for x in (irs or []) if str(x).strip()]
    if nam or irs:
        cfg["rig_manual"][pedal] = {"nam": nam, "irs": irs}
    else:
        cfg["rig_manual"].pop(pedal, None)


def ai_rig(cfg, pedal):
    """(hosts, rig) for the tone assistant: hosts() and rig() with what was told by hand on top. The capture's
    name replaces the recorded one (and its art name and metadata, which were another capture's); the IRs go
    to the CabIR, or to the NAM when there is no CabIR, as the IR knob's names and files."""
    h = dict(hosts(cfg, pedal))
    r = dict(rig(cfg, pedal))
    m = rig_manual(cfg, pedal)
    if m.get("nam") and any(k.startswith("nam") for k, _ in h.values()):
        r["nam"] = m["nam"]
        r.pop("label", None)
        r.pop("meta", None)
    if m.get("irs"):
        to = ([i for i, (k, _) in sorted(h.items()) if k == "cabir"]
              or [i for i, (k, _) in sorted(h.items()) if k.startswith("nam")])
        if to:
            files = dict(r.get("ir_files") or {})
            files[str(to[0])] = list(m["irs"])
            r["ir_files"] = files
            h[to[0]] = (h[to[0]][0], [Path(x).stem for x in m["irs"]])
    return h, r


def last_flash(cfg, pedal):
    """The last image PedalForge flashed on that pedal: {"date", "original", "mode", "project" (the
    CabIR list and CAB swaps, core.Project json), "nam" (core.NamProject json or None), "image" (its kept
    copy or ""), "sha256", "boost"}; {} when not known."""
    r = (cfg.get("last_flash") or {}).get(pedal)
    return r if isinstance(r, dict) else {}


def g3_running_boost(cfg):
    """Whether the G3 runs at 372 MHz now (the editor's limit 260): what the last image PedalForge flashed on
    it says (the original firmware is 300 MHz); with no record, the setting (images built from now on)."""
    rec = last_flash(cfg, "g3")
    if rec:
        return bool(rec.get("boost")) and not rec.get("original")
    return bool(cfg.get("g3_boost"))


def set_last_flash(cfg, pedal, rec):
    if not isinstance(cfg.get("last_flash"), dict):
        cfg["last_flash"] = {}
    cfg["last_flash"][pedal] = rec


HOST_KINDS = ("cabir", "nam_full", "nam_eco", "vazio")


def hosts(cfg, pedal):
    """{effect ID: (kind, IR display names or None)} of the effects PedalForge replaced on that pedal:
    kind "cabir", "nam_full", "nam_eco" or "vazio" (an emptied effect). ID 9 "bomber" = nothing."""
    if pedal == "g5" and isinstance(cfg.get("hosts_g5"), dict):
        out = {}
        for k, v in cfg["hosts_g5"].items():
            try:
                kind, irs = v
                if kind in HOST_KINDS:
                    out[int(k)] = (kind, list(irs) if irs is not None else None)
            except (TypeError, ValueError):
                continue
        if out:
            return out
    kind, irs = slot9(cfg, pedal)
    out = {} if kind == "bomber" else {9: (kind, irs)}
    if pedal == "g3":                                  # library pedals flashed (g3/library/build_pedal.py)
        for k, v in (cfg.get("hosts_g3") or {}).items():
            try:
                if v[0] == "pedal" and v[1]:
                    out[int(k)] = ("pedal", [str(x) for x in v[1]])
                elif v[0] == "off":                    # removed from the image (Efeitos page, g3_disable.py)
                    out[int(k)] = ("off", None)
            except (TypeError, ValueError, IndexError):
                continue
    return out


def set_hosts(cfg, pedal, found):
    """found: {effect ID: (kind, irs)} of an image just flashed. The G3 keeps ID 9 (slot9) and its
    library pedals (hosts_g3); the G5 keeps all of them."""
    if pedal != "g5":
        kind, irs = found.get(9, ("bomber", []))
        if kind == "pedal":
            kind, irs = "bomber", []
        set_slot9(cfg, pedal, kind, irs)
        if pedal == "g3":
            cfg["hosts_g3"] = {str(k): ["pedal", list(v[1])] if v[0] == "pedal" else ["off", None]
                               for k, v in found.items() if (v[0] == "pedal" and v[1]) or v[0] == "off"}
        return
    nine = found.get(9)
    cfg["slot9_g5"], cfg["slot9_irs_g5"] = (nine[0], nine[1]) if nine and nine[0] != "vazio" else ("bomber", [])
    cfg["hosts_g5"] = {str(k): [kind, irs] for k, (kind, irs) in found.items()}


def backups(cfg):
    """Folder of the patch backups (.syx): the one chosen in Configurações, else the default."""
    return Path(cfg.get("backup_dir") or default_backups())


def move_backups(src, dst):
    """Moves the .syx files from src to dst (a name already in dst is kept in src). Returns how many."""
    src, dst = Path(src), Path(dst)
    if not src.is_dir() or src.resolve() == dst.resolve():
        return 0
    import shutil
    moved = 0
    for f in sorted(src.glob("*.syx")):
        if (dst / f.name).exists():
            continue
        dst.mkdir(parents=True, exist_ok=True)
        shutil.move(str(f), str(dst / f.name))
        moved += 1
    if not any(src.iterdir()):
        src.rmdir()
    return moved


def save(cfg):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(cfg, indent=1, ensure_ascii=False), encoding="utf-8")
