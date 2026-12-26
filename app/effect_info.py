"""What each effect is, for people: full name, type, description and what each knob does. The page Efeitos
(app/effects_page.py) edits it; the editor shows it in tooltips.

The defaults ship in effect_info.json, next to this file. The user's changes go in effect_info.json in the
settings folder (settings.DIR) and are applied over the defaults, field by field. Only the user's own pedals take changes (editable()). Both files are keyed by the
name the pedal shows (Effect.name: "T Scream"), so one entry serves the G3 and the G5, and it also covers
PedalForge's own effects (CabIR, NAM). A text can be a string or {"pt": ..., "en": ...}.

The user's pedals (Biblioteca, .pfpedal) bring their own texts in pedal.json "info" (loader/pedal_pkg.py): they are
the defaults of the effect with the pedal's short name.

The type is one of effects.CATS (without "thru"). When it is set it replaces the effect's category in the
editor's catalogue (colour, filter chips and search), see apply()."""
import json
from dataclasses import dataclass, field
from pathlib import Path

from . import effects, i18n, settings

DEFAULTS = Path(__file__).resolve().with_name("effect_info.json")
USER_NAME = "effect_info.json"
TYPES = [c for c in effects.CATS if c != "thru"]

_defaults = None
_user = None
_packages = None

# a pedal's free-text "category" -> a type, when its info has none
CATEGORY_WORDS = (("amp", "amp"), ("cab", "cab"), ("drive", "drv"), ("fuzz", "drv"), ("dist", "drv"),
                  ("boost", "drv"), ("comp", "dyn"), ("gate", "dyn"), ("limit", "dyn"), ("delay", "dly"),
                  ("echo", "dly"), ("reverb", "rev"), ("verb", "rev"), ("wah", "flt"), ("filter", "flt"),
                  ("eq", "flt"), ("chorus", "mod"), ("flang", "mod"), ("phas", "mod"), ("trem", "mod"),
                  ("vibr", "mod"), ("pitch", "mod"), ("octav", "mod"))


def short_name(m):
    """The name a library pedal shows on the pedal (app/effects.py pedal_host_entry)."""
    return str(m.get("short") or m.get("title") or "")[:7]


def package_type(m):
    typ = (m.get("info") or {}).get("type")
    if typ in TYPES:
        return typ
    cat = str(m.get("category") or "").lower()
    return next((v for k, v in CATEGORY_WORDS if k in cat), "flt")


def packages():
    """{short name: manifest} of the library's pedals (read once; reload() reads again)."""
    global _packages
    if _packages is None:
        _packages = {}
        try:
            import pedal_pkg
            for m, _p in pedal_pkg.listing(settings.DIR):
                _packages.setdefault(short_name(m), m)
        except Exception:                                    # noqa: BLE001 - no library yet
            pass
    return _packages


def package_entry(m):
    """A pedal's "info" as an effect_info.json entry (name falls back to the manifest's name)."""
    info = dict(m.get("info") or {})
    info.setdefault("name", m.get("name") or "")
    info.setdefault("desc", "")
    info["type"] = package_type(m)
    return info


def user_file():
    return settings.DIR / USER_NAME


def text(v):
    """A stored text in the app's language ("" when missing)."""
    if isinstance(v, dict):
        return v.get(i18n.lang()) or v.get("pt") or v.get("en") or ""
    return v or ""


def defaults():
    global _defaults
    if _defaults is None:
        try:
            _defaults = json.loads(DEFAULTS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _defaults = {}
        _defaults.setdefault("params", {})
        _defaults.setdefault("effects", {})
    return _defaults


def user():
    """The user's changes: {"effects": {name: {"name", "type", "desc", "params": {knob: text}}}}."""
    global _user
    if _user is None:
        try:
            _user = json.loads(user_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _user = {}
        if not isinstance(_user.get("effects"), dict):
            _user["effects"] = {}
    return _user


def reload():
    """Forgets what was read (tests, or after the file changed outside the app)."""
    global _defaults, _user, _packages
    _defaults = _user = _packages = None


@dataclass
class Info:
    abbr: str                        # what the pedal shows (the key)
    name: str                        # full name ("" if none)
    type: str                        # a key of effects.CATS
    desc: str
    params: dict = field(default_factory=dict)   # {knob name: what it does}
    edited: bool = False             # the user changed something of this effect

    @property
    def title(self):
        """ "T Scream · Tube Screamer (Ibanez TS808)", or just the abbreviation."""
        return f"{self.abbr} · {self.name}" if self.name and self.name != self.abbr else self.abbr


def default_info(e):
    """The shipped info of effect e (an effects.Effect), without the user's changes."""
    d = defaults()
    own = d["effects"].get(e.name) or {}
    if not own and e.custom and e.name in packages():
        own = package_entry(packages()[e.name])
    knobs = {}
    generic = {k.lower(): v for k, v in d["params"].items()}     # a pedal's "LEVEL" finds "Level"
    for k, _mx, _df in e.params:
        knobs[k] = text((own.get("params") or {}).get(k)) or text(d["params"].get(k)) or text(generic.get(k.lower()))
    typ = own.get("type") if own.get("type") in TYPES else e.cat
    return Info(e.name, text(own.get("name")), typ, text(own.get("desc")), knobs)


def get(e):
    """The info of effect e: the defaults with the user's changes over them."""
    info = default_info(e)
    mine = user()["effects"].get(e.name) if editable(e) else None
    if not mine:
        return info
    info.edited = True
    if "name" in mine:
        info.name = text(mine["name"])
    if mine.get("type") in TYPES:
        info.type = mine["type"]
    if "desc" in mine:
        info.desc = text(mine["desc"])
    for k, v in (mine.get("params") or {}).items():
        if k in info.params:
            info.params[k] = text(v)
    return info


FIXED = {"CabIR", "NAM"}             # PedalForge's own effects: described here, not by the user


def editable(e):
    """No effect is edited in the app: the stock ones, CabIR and NAM keep the texts that ship with the app, and the
    user's pedals bring theirs in the .pfpedal ("info", checked on import: pedal_pkg.missing_info)."""
    return False


def save(e, name, typ, desc, params):
    """Keeps what differs from the defaults for effect e (nothing left: the entry goes). Writes the file."""
    base = default_info(e)
    entry = {}
    if name.strip() != base.name:
        entry["name"] = name.strip()
    if typ != base.type and typ in TYPES:
        entry["type"] = typ
    if desc.strip() != base.desc:
        entry["desc"] = desc.strip()
    knobs = {k: v.strip() for k, v in params.items() if k in base.params and v.strip() != base.params[k]}
    if knobs:
        entry["params"] = knobs
    u = user()
    if entry:
        u["effects"][e.name] = entry
    else:
        u["effects"].pop(e.name, None)
    _write(u)


def reset(e):
    """Back to the shipped info for effect e."""
    u = user()
    if u["effects"].pop(e.name, None) is not None:
        _write(u)


def _write(u):
    f = user_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(u, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def apply(catalogue):
    """The catalogue with the user's types: an effect whose type was changed gets it as its category
    (a copy of the Effect: the loaded catalogue is shared). Empty effects keep theirs."""
    mine = user()["effects"]
    pk = packages()
    if not mine and not pk:
        return catalogue
    out = dict(catalogue)
    for i, e in catalogue.items():
        typ = (mine.get(e.name) or {}).get("type") if editable(e) else None
        if typ is None and e.custom and e.name in pk:
            typ = package_type(pk[e.name])
        if typ in TYPES and typ != e.cat and not e.empty:
            out[i] = effects.Effect(e.id, e.name, e.cost, e.params, typ, e.custom, e.hidden, e.zpedal)
    return out


def knob_tip(e, k):
    """What knob k of effect e does ("" if nothing is written)."""
    if k >= len(e.params):
        return ""
    return get(e).params.get(e.params[k][0], "")


def effect_tip(e):
    """Full name and description of effect e, for a tooltip ("" if nothing is written)."""
    if e.empty:
        return ""
    info = get(e)
    parts = [p for p in (info.name if info.name != e.name else "", info.desc) if p]
    return "\n".join(parts)
