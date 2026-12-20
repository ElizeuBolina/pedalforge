"""Tone assistant core (no Qt, no network): what is sent to the AI and what comes back.

The request carries the pedal's catalogue as the editor has it (NAM/CabIR/emptied effects included), the
gear each effect is modelled on (gear.json), the user's setup and what they want; the answer is a patch as
JSON (effects and knobs by name), checked here against the catalogue and the DSP limit and turned into a
patch.Patch the editor can play. The player copies it into their own AI chat and pastes the answer back
(copy_paste_prompt / parse_answer)."""
import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import effects, patch

GEAR = Path(__file__).resolve().parent / "gear.json"
# CABs 0..21 of the amps' CAB knob (G3 2.10 and G5 1.20, read from the updaters' display table on 08/12/2026);
# 22 is the neutral one. PedalForge can put IRs in place of CABs: then their labels change on the pedal.
CAB_NAMES = effects.CAB_NAMES
TIME_KNOBS = {"Time", "DlyTm"}
TIME_MAX_MS = 1999           # raw 0..1999 = 1..2000 ms on every delay; above it the delays differ (to check)
LEVEL_MAX = 130              # Level knobs: 100 = unity; the assistant may not go past this (volume safety)
CAT_EN = {"dyn": "dynamics", "flt": "filter", "drv": "drive", "amp": "amp", "cab": "cabinet",
          "mod": "modulation", "dly": "delay", "rev": "reverb"}
MAX_REPAIRS = 2              # automatic "fix these errors" rounds before giving up

PICKUPS = ("single", "humbucker", "p90", "hss", "hsh", "active")
PICKUP_DESC = {
    "single": "single coils (e.g. Strat SSS, Telecaster)",
    "humbucker": "humbuckers (e.g. Les Paul, SG)",
    "p90": "P90s",
    "hss": "HSS: humbucker at the bridge, single coils in the middle and at the neck",
    "hsh": "HSH: humbuckers at the bridge and at the neck, a single coil in the middle",
    "active": "active pickups (high output, e.g. EMG)",
}
OLD_PICKUPS = {"mixed": "hss"}   # names saved by earlier versions
OUTPUTS = ("amp_input", "fx_return", "frfr", "headphones")
OUTPUT_TEXT = {
    "amp_input": "the input of a guitar amp (the amp's own preamp and speaker colour the sound)",
    "fx_return": "the effects return of a guitar amp (power amp and speaker only, no preamp)",
    "frfr": "studio monitors, a full-range flat (FRFR) speaker, PA or mixing desk",
    "headphones": "headphones or an audio interface",
}


@dataclass
class Setup:
    """The user's gear (Configurações: ai_setup)."""
    guitar: str = ""
    pickups: str = "humbucker"
    pickup_model: str = ""        # free text: the pickups' make and model (e.g. "Seymour Duncan JB / Jazz")
    output: str = "headphones"
    amp: str = ""                 # when output is amp_input / fx_return
    notes: str = ""

    @classmethod
    def from_cfg(cls, d):
        d = d if isinstance(d, dict) else {}
        s = cls(**{k: str(v) for k, v in d.items() if k in cls.__dataclass_fields__})
        s.pickups = OLD_PICKUPS.get(s.pickups, s.pickups)
        if s.pickups not in PICKUPS:
            s.pickups = "humbucker"
        if s.output not in OUTPUTS:
            s.output = "headphones"
        return s

    def to_cfg(self):
        return dict(self.__dict__)

    def text(self):
        lines = [f"Guitar: {self.guitar or 'not given'}", f"Pickups: {PICKUP_DESC[self.pickups]}"
                 + (f" - model: {self.pickup_model}" if self.pickup_model else ""),
                 f"The pedal's output goes to {OUTPUT_TEXT[self.output]}"]
        if self.amp and self.output in ("amp_input", "fx_return"):
            lines.append(f"Amp: {self.amp}")
        if self.notes:
            lines.append(f"Notes: {self.notes}")
        return "\n".join(lines)


@dataclass
class Context:
    """What the assistant may use: the editor's catalogue, layout and limits."""
    spec: patch.Spec
    cat: dict                     # {id: effects.Effect} as the editor has it (editor.catalogue)
    dsp_limit: float              # without the NAM in the patch (limit_for)
    hosts: dict = field(default_factory=dict)    # settings.hosts: {id: (kind, IR names or None)}
    nam_name: str = ""            # the NAM capture's name, when known
    ir_files: dict = field(default_factory=dict)  # {effect ID: [IR file names]} when known (settings.rig)
    nam_label: str = ""           # the capture's name on the G5's art, when given
    nam_meta: dict = field(default_factory=dict)  # the .nam file's metadata: name, gear_make/model/type, tone_type
    # captures and IRs downloaded from TONE3000 that are on the PC, not on the pedal (Baixados):
    # [{"file": file name, "kind": "nam" | "ir", "title": the tone's title, "gear": amp / amp-cab / cab / pedal...}]
    downloads: list = field(default_factory=list)

    def limit_for(self, fx):
        """The DSP limit of a patch with these effects.Effect: on the G5, effects.G5_NAM_LIMIT with the NAM."""
        if self.g5 and any(effects.is_nam(e) for e in fx):
            return min(self.dsp_limit, effects.G5_NAM_LIMIT)
        return self.dsp_limit

    def nam_ids(self):
        return [i for i, e in self.cat.items() if effects.is_nam(e)]

    @property
    def has_nam(self):
        return any(k.startswith("nam") for k, _ in self.hosts.values())

    @property
    def nam_full_rig(self):
        """The capture already has the cabinet in it: its metadata says so (gear type amp_cab) or its name
        does ("FullRig", "full rig")."""
        if "cab" in str(self.nam_meta.get("gear_type") or "").lower():
            return True
        names = " ".join(str(x) for x in (self.nam_name, self.nam_label, self.nam_meta.get("name")) if x)
        return bool(re.search(r"full[\s_-]*rig", names, re.I))

    @property
    def one_host(self):
        """The G3 has one place for PedalForge's effects (the Bomber's): NAM or CabIR, never both."""
        return not self.g5

    @property
    def has_cabir(self):
        return any(k == "cabir" for k, _ in self.hosts.values())

    @property
    def g5(self):
        return self.spec is patch.G5

    @property
    def chain_slots(self):
        """Slots in the chain (the G5's slot 9 is the Z pedal's own unit, apart)."""
        return self.spec.slots - 1 if self.g5 else self.spec.slots

    def usable(self, zpedal=False):
        """Effects the assistant may choose, by name: not hidden, not empty or emptied; on the G5, the
        Z-Pedal ones only for the pedal's unit and the others only for the chain."""
        out = {}
        for e in sorted(self.cat.values(), key=lambda e: e.id):
            if e.hidden or e.empty or (e.custom and not e.params):
                continue
            if self.g5 and e.zpedal != zpedal:
                continue
            out.setdefault(e.name, e)
        return out


def load_gear():
    d = json.loads(GEAR.read_text(encoding="utf-8"))
    d.pop("_about", None)
    return d


# ---------------------------------------------------------------- what is sent

def _knob_hint(e, name, mx):
    if name in effects.EQ_GAINS:
        return "0..24 = -12..+12 dB, 12 = flat"
    if name == "THRSH":
        return "shown as value+1"
    if name in TIME_KNOBS and mx >= 2000:
        return f"ms - 1 (0..{TIME_MAX_MS} = 1..2000 ms; do not go above {TIME_MAX_MS})"
    if name == "CAB":
        return "cabinet 0..21 from the CAB list, 22 = neutral"
    if name == "Level":
        return f"100 = unity, at most {LEVEL_MAX}"
    if name.startswith("PDL_"):
        return "expression pedal travel, leave at default"
    return ""


def _host_text(ctx, e):
    host = ctx.hosts.get(e.id)
    if not host:
        return ""
    kind, irs = host
    files = ctx.ir_files.get(e.id) or []

    def ir_name(k, n):
        f = files[k] if k < len(files) else ""
        return f"{n} (file {f})" if f else n
    if kind in ("nam_full", "nam_eco"):
        names = [x for x in (ctx.nam_name, ctx.nam_label) if x]
        cap = (" of '" + "' / '".join(dict.fromkeys(names)) + "'") if names else " (its name is not known)"
        ir = ""
        if irs:
            ir = (" IR knob: 0 = no cabinet, " + ", ".join(f"{k + 1} = {ir_name(k, n)}" for k, n in enumerate(irs))
                  + ".")
        m = ctx.nam_meta
        about = []
        gear = " ".join(x for x in (m.get("gear_make"), m.get("gear_model")) if x)
        if gear:
            about.append(f"captured gear: {gear}")
        if m.get("gear_type"):
            about.append(f"gear type: {m['gear_type']}")
        if m.get("tone_type"):
            about.append(f"tone: {m['tone_type']}")
        if m.get("name") and m["name"] not in names:
            about.append(f"capture title: '{m['name']}'")
        info = (" Its metadata - " + ", ".join(about) + ".") if about else ""
        cab = (" This capture already includes the cabinet (full rig): keep the IR knob at 0 unless the request "
               "asks for another cabinet." if ctx.nam_full_rig else "")
        return (f" PedalForge's NAM: a neural capture{cap} (a complete amp, maybe with drive).{info} Input = drive "
                f"into the capture, Mix = wet/dry, then IR (cabinet), HPF/LPF (0..10) after it.{ir}{cab} Use it "
                f"instead of a Zoom amp when its capture suits the request; put no Zoom amp or CAB with it.")
    if kind == "cabir":
        ir = (" IR knob: " + ", ".join(f"{k} = {ir_name(k, n)}" for k, n in enumerate(irs)) + ".") if irs else ""
        return (f" PedalForge's CabIR: a cabinet impulse response (speaker cabinet) for use after an amp whose "
                f"CAB is set to 22 (neutral), or after drives with no amp.{ir}")
    return ""


def catalogue_text(ctx):
    """The effect list for the request: one line per effect, with its knobs (name raw-max default)."""
    gear = load_gear()
    lines = []

    def emit(e):
        knobs = []
        for name, mx, dflt in e.params:
            h = _knob_hint(e, name, mx)
            knobs.append(f"{name} 0..{mx} default {dflt}" + (f" ({h})" if h else ""))
        about = gear.get(e.name) or ""
        cost = "no DSP cost (own unit)" if e.zpedal else f"DSP {e.cost:g}"
        lines.append(f"- {e.name} [{CAT_EN.get(e.cat, e.cat)}; {cost}]"
                     + (f" {about}" if about else "") + _host_text(ctx, e)
                     + (" Knobs: " + "; ".join(knobs) if knobs else " No knobs."))

    for e in ctx.usable().values():
        emit(e)
    if ctx.g5:
        lines.append("")
        lines.append("Z-PEDAL EFFECTS (only for the G5's Z pedal unit, field 'zpedal'):")
        for e in ctx.usable(zpedal=True).values():
            emit(e)
    return "\n".join(lines)


def rig_rules(ctx):
    """The rules for PedalForge's NAM and CabIR: the Zoom amps first when one is modelled on the request's amp,
    the pedal's capture when it is closer; and 'rig_tip', what would be worth loading (or flashing from the
    player's downloads) to get closer."""
    out = ["PEDALFORGE'S NAM AND CABIR (the player's own captures and cabinet IRs)"]
    out.append("- The amp, in this order: (1) a Zoom amp modelled on the amp the request names or implies (Hiwatt -> "
               "HW STACK, JCM800 -> MS CRUNCH, AC30 -> VX COMBO...); (2) the pedal's NAM capture when its amp is "
               "that amp or clearly closer to the request than any Zoom amp; (3) else the closest Zoom amp. Say "
               "in 'summary' which one you used and why.")
    if ctx.has_nam:
        out.append("- This pedal has a NAM capture (effect 'NAM' below). When you use it: a drive or boost before it "
                   "for more gain, EQ after it to shape; no Zoom amp or CAB with it.")
    out.append("- The cabinet (only where the output needs one): an IR on the pedal that suits the request beats the "
               "Zoom CAB; else the amp's own CAB.")
    if ctx.has_cabir:
        out.append("- With CabIR: set the Zoom amp's CAB to 22 and put CabIR right after it, with the IR that suits "
                   "the request.")
    if ctx.has_nam:
        out.append("- The NAM's IR knob is the cabinet only for the NAM (IRs there cannot follow a Zoom amp)."
                   + (" A capture that already has its cabinet (full rig): IR knob at 0." if ctx.nam_full_rig else ""))
    out.append("- Into a guitar amp's input or effects return the real speaker is the cabinet: no IR, CAB 22, and "
               "no capture that has a cabinet in it (it would be a second cabinet).")
    out.append("- 'rig_tip' says what would get closer than what the pedal has (all fields empty when the patch "
               "already uses an amp and cabinet that suit the tone):")
    out.append("  'nam': what to search on TONE3000 for a NAM capture (make, model, channel, preamp only or amp only "
               "or a pedal), only when no Zoom amp is modelled on the request's amp, or when the patch uses the "
               "pedal's NAM and another capture would suit better. Into an amp's input or return: a preamp-only or "
               "pedal capture, never one with a cabinet.")
    out.append("  'ir': what to search for a cabinet IR (cabinet, speakers, microphone), only when the output needs "
               "a cabinet, the pedal has no IR that suits it and the capture suggested or used has no cabinet "
               "of its own. Never into an amp's input or return.")
    out.append("  'use': file names from PLAYER'S DOWNLOADS (in the request) that already suit, best first; prefer "
               "them to new searches (leave 'nam'/'ir' empty when a download covers it).")
    if ctx.one_host:
        out.append("  This pedal holds either the NAM or CabIR, not both: when the best is a Zoom amp with an IR, "
                   "suggest the IR anyway; 'text' says it goes in a CabIR image, which takes the NAM's place.")
    out.append("  'text': one or two short sentences for the player, in the request's language, saying what to load "
               "and why (and which download to use).")
    return "\n".join(out)


def downloads_text(ctx):
    """PLAYER'S DOWNLOADS for the request (empty when there are none)."""
    if not ctx.downloads:
        return ""
    lines = ["PLAYER'S DOWNLOADS (from TONE3000, on the PC, not on the pedal; PedalForge can flash them)"]
    for d in ctx.downloads[:40]:
        kind = "NAM capture" if d.get("kind") == "nam" else "cabinet IR"
        gear = f", gear: {d['gear']}" if d.get("gear") else ""
        lines.append(f"- {d['file']} ({kind}; tone: {d.get('title') or '?'}{gear})")
    return "\n".join(lines)


def system_prompt(ctx):
    """The fixed part of the request (same bytes for every request with this catalogue: it is cached)."""
    pedal = "Zoom G5 (firmware 1.20)" if ctx.g5 else "Zoom G3 (firmware 2.10)"
    chain = (f"The patch has {ctx.chain_slots} effect slots in series, slot 1 first in the signal path, plus the "
             f"Z pedal's own unit (field 'zpedal'), which takes only the Z-PEDAL EFFECTS and has its own DSP."
             if ctx.g5 else
             f"The patch has {ctx.chain_slots} effect slots in series, slot 1 first in the signal path.")
    return f"""You design guitar tones for a {pedal} multi-effects pedal, through PedalForge (an open-source editor).
Answer with one patch that fits the request and the player's gear. Explain choices briefly and in the language given in the request.

PEDAL RULES
- {chain}
- Use only the effects listed below, by their exact name, and only the knobs listed for each, by exact name.
  Knob values are raw integers from 0 to the given maximum; a knob you leave out keeps its default.
- Each slot effect has a DSP cost; the sum of the costs of all slots must not exceed the limit given in the request.
  Effects that are off still count.
- Zoom amp effects include a cabinet (knob CAB). The CAB list (0..21): {", ".join(f"{k} {n}" for k, n in enumerate(CAB_NAMES))}; 22 = neutral (no cabinet).
- Order as on a real pedalboard unless there is a reason not to: dynamics/filter/wah, drive, amp, modulation,
  delay, reverb. A noise reduction (ZNR) goes after high gain.
- Keep levels safe: patch loudness close to unity, Level knobs at most {LEVEL_MAX}.
- Into the input of a guitar amp: normally no Zoom amp and no cabinet (CAB 22) - use drives and effects;
  a Zoom amp only if the request needs it, with CAB 22 and moderate gain.
  Into an amp's effects return: amp with CAB 22 (the real speaker is there), or the capture's IR knob at 0.
  Into studio monitors, a flat speaker, PA, desk, headphones or interface: an amp (or NAM) WITH a cabinet is required.
- Single coils have less output than humbuckers: a bit more gain for them; humbuckers into high gain need less.
  With HSS or HSH, say in 'summary' which pickup position the tone is meant for (bridge, middle, neck or a combination).
- Use 'off' slots only when the request asks for something to switch on later (a solo boost, for example).
- Name: up to 10 characters (letters, digits, space and simple punctuation).

{rig_rules(ctx)}

EFFECTS
{catalogue_text(ctx)}
"""


ANSWER_SCHEMA_TEXT = """{"name": "...", "slots": [{"effect": "...", "on": true, "knobs": [{"name": "...", "value": 0}], "why": "..."}],%ZP% "summary": "...", "rig_tip": {"text": "", "nam": "", "ir": "", "use": []}}"""
EMPTY_TIP = {"text": "", "nam": "", "ir": "", "use": []}


def answer_schema(ctx):
    """JSON schema of the answer (structured outputs: no numeric/length constraints, those are checked here)."""
    def slot(names):
        return {"type": "object", "additionalProperties": False, "required": ["effect", "on", "knobs", "why"],
                "properties": {
                    "effect": {"type": "string", "enum": names},
                    "on": {"type": "boolean"},
                    "knobs": {"type": "array", "items": {
                        "type": "object", "additionalProperties": False, "required": ["name", "value"],
                        "properties": {"name": {"type": "string"}, "value": {"type": "integer"}}}},
                    "why": {"type": "string"}}}
    props = {"name": {"type": "string"},
             "slots": {"type": "array", "items": slot(sorted(ctx.usable()))},
             "summary": {"type": "string"},
             "rig_tip": {"type": "object", "additionalProperties": False, "required": ["text", "nam", "ir", "use"],
                         "properties": {"text": {"type": "string"}, "nam": {"type": "string"},
                                        "ir": {"type": "string"},
                                        "use": {"type": "array", "items": {"type": "string"}}}}}
    required = ["name", "slots", "summary", "rig_tip"]
    if ctx.g5:
        props["zpedal"] = {"anyOf": [slot(sorted(ctx.usable(zpedal=True))), {"type": "null"}]}
        required.insert(2, "zpedal")
    return {"type": "object", "additionalProperties": False, "required": required, "properties": props}


def describe_patch(p, ctx):
    """A patch in the answer's format (for "start from the current patch" and the history)."""
    usable = {e.id: e for e in ctx.cat.values()}

    def one(s):
        e = usable.get(s.effect)
        if e is None or e.empty or (e.custom and not e.params):
            return None
        return {"effect": e.name, "on": s.on,
                "knobs": [{"name": n, "value": int(s.knobs[k])} for k, (n, _, _) in enumerate(e.params)
                          if k < len(s.knobs)], "why": ""}
    chain = p.slots[:ctx.chain_slots]
    out = {"name": p.name, "slots": [x for x in (one(s) for s in chain) if x]}
    if ctx.g5:
        out["zpedal"] = one(p.slots[ctx.chain_slots]) if len(p.slots) > ctx.chain_slots else None
    out["summary"] = ""
    out["rig_tip"] = dict(EMPTY_TIP)
    return out


def user_message(ctx, setup, request, lang="pt", current=None):
    """The request's variable part: limits, gear, what the player wants (and the patch to start from)."""
    language = "Brazilian Portuguese" if lang == "pt" else "English"
    parts = [f"Language for 'why' and 'summary': {language}.",
             f"DSP limit for the slots: {ctx.dsp_limit:g}"
             + (f" (with the NAM in the patch: {effects.G5_NAM_LIMIT:g}; past that the NAM crackles)." if ctx.g5 and ctx.nam_ids()
                else "."),
             "PLAYER'S GEAR", setup.text(), "",
             "REQUEST", request.strip()]
    dl = downloads_text(ctx)
    if dl:
        parts[5:5] = [dl, ""]
    if current is not None:
        parts += ["", "Start from this current patch (change what the request needs, keep the rest):",
                  json.dumps(describe_patch(current, ctx), ensure_ascii=False)]
    return "\n".join(parts)


def adjust_message(text):
    return ("Adjust the last patch: " + text.strip() + "\nAnswer with the whole patch again, in the same format.")


def repair_message(errors):
    return ("The patch has these problems, fix them and answer with the whole patch again:\n"
            + "\n".join(f"- {e}" for e in errors))


def copy_paste_prompt(ctx, setup, request, lang="pt", current=None, history=()):
    """The whole request as one text to paste into an AI chat: the fixed part, the answer's format
    and the request, plus the earlier turns (history: [(answer JSON text, follow-up message)])."""
    zp = ' "zpedal": {...same as a slot...} or null,' if ctx.g5 else ""
    out = [system_prompt(ctx),
           "ANSWER FORMAT: only one JSON object, in a ```json block, exactly like this:",
           ANSWER_SCHEMA_TEXT.replace("%ZP%", zp), "",
           user_message(ctx, setup, request, lang, current)]
    for answer, follow in history:
        out += ["", "Your previous answer:", answer, "", follow]
    return "\n".join(out)


# ---------------------------------------------------------------- what comes back

class AnswerError(ValueError):
    pass


def parse_answer(text):
    """The answer's JSON object: alone, in a ```json block or with text around it."""
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidates = [m.group(1)] if m else []
    start = text.find("{")
    if start >= 0:                                  # the first balanced {...}
        depth, in_str, esc = 0, False, False
        for k in range(start, len(text)):
            c = text[k]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
                continue
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    candidates.append(text[start:k + 1])
                    break
    for c in candidates:
        try:
            d = json.loads(c)
        except ValueError:
            continue
        if isinstance(d, dict):
            return d
    raise AnswerError("no JSON object found in the answer")


@dataclass
class Checked:
    """A validated answer: the slots to build ([(Effect, on, {knob: value})], zpedal likewise or None),
    errors (to send back) and warnings (to show)."""
    name: str = ""
    slots: list = field(default_factory=list)
    zpedal: tuple = None
    summary: str = ""
    rig_tip: str = ""             # a NAM capture or cabinet IR worth loading for this tone ("" = none): the text
    tip_nam: str = ""             # what to search on TONE3000 for a capture ("" = none)
    tip_ir: str = ""              # ... for a cabinet IR
    tip_use: list = field(default_factory=list)   # downloads (ctx.downloads entries) that already suit
    tip_note: str = ""            # the app's own line under a tip with no text (G3: the IR takes the NAM's place)
    why: list = field(default_factory=list)       # one line per slot, then the zpedal's
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    dsp: float = 0.0

    @property
    def ok(self):
        return not self.errors


def _clean_name(name):
    name = "".join(c if c in patch.NAME_CHARS else " " for c in str(name)).strip()
    return name[:patch.NAME_LEN].rstrip() or "AI TONE"


def check(answer, ctx, setup=None):
    """Checks an answer (dict) against the catalogue and limits: unknown effects or knobs, too many slots
    and the DSP sum are errors; values out of range are clamped with a warning."""
    from .i18n import t
    out = Checked(name=_clean_name(answer.get("name", "")), summary=str(answer.get("summary", "")))
    _read_tip(out, answer.get("rig_tip"), ctx, setup)
    chain_fx, pedal_fx = ctx.usable(), ctx.usable(zpedal=True) if ctx.g5 else {}

    def one(s, where, names, other):
        if not isinstance(s, dict):
            out.errors.append(f"{where}: not an object")
            return None
        name = str(s.get("effect", ""))
        e = names.get(name)
        if e is None:
            if name in other:
                out.errors.append(f"{where}: '{name}' is a Z-PEDAL effect, it goes only in 'zpedal'"
                                  if ctx.g5 and where != "zpedal" else
                                  f"{where}: '{name}' is not a Z-PEDAL effect, it cannot go in 'zpedal'")
            else:
                out.errors.append(f"{where}: unknown effect '{name}'")
            return None
        values = {}
        params = {n: (mx, d) for n, mx, d in e.params}
        for kv in s.get("knobs") or []:
            if not isinstance(kv, dict):
                continue
            kn = str(kv.get("name", ""))
            if kn not in params:
                out.errors.append(f"{where} ({name}): no knob '{kn}' (knobs: {', '.join(params) or 'none'})")
                continue
            try:
                v = int(kv.get("value"))
            except (TypeError, ValueError):
                out.errors.append(f"{where} ({name}): knob '{kn}' needs an integer")
                continue
            mx = params[kn][0]
            hi = mx
            if kn in TIME_KNOBS and mx >= 2000:
                hi = TIME_MAX_MS
            elif kn == "Level":
                hi = min(mx, LEVEL_MAX)
            if not 0 <= v <= hi:
                nv = max(0, min(v, hi))
                out.warnings.append(t(f"{name}: {kn} {v} fora da faixa, ficou {nv}",
                                      f"{name}: {kn} {v} out of range, set to {nv}"))
                v = nv
            values[kn] = v
        out.why.append(f"{name}: {s.get('why', '')}".strip().rstrip(":"))
        return e, bool(s.get("on", True)), values

    slots = answer.get("slots")
    if not isinstance(slots, list):
        out.errors.append("'slots' must be a list")
        slots = []
    if len(slots) > ctx.chain_slots:
        out.errors.append(f"{len(slots)} slots, the pedal has {ctx.chain_slots}")
    for k, s in enumerate(slots[:ctx.chain_slots]):
        r = one(s, f"slot {k + 1}", chain_fx, pedal_fx)
        if r:
            out.slots.append(r)
    if ctx.g5 and answer.get("zpedal"):
        out.zpedal = one(answer["zpedal"], "zpedal", pedal_fx, chain_fx)
    out.dsp = round(sum(e.budget for e, _, _ in out.slots), 2)
    limit = ctx.limit_for(e for e, _, _ in out.slots)
    if out.dsp > limit + 1e-6:
        out.errors.append(f"DSP sum {out.dsp:g} is over the limit {limit:g}"
                          + (" with the NAM" if limit < ctx.dsp_limit else "") + ": use lighter effects or fewer")
    _check_cabinets(out, ctx, setup)
    _tidy_tip(out, ctx)
    if setup is not None and setup.output == "amp_input":
        amps = [e.name for e, on, v in out.slots if on and e.cat == "amp" and not e.custom
                and v.get("CAB", dict((n, d) for n, _, d in e.params).get("CAB")) != 22]
        if amps:
            out.warnings.append(t(f"{', '.join(amps)} com gabinete ligado na entrada de um amp: o som pode ficar abafado",
                                  f"{', '.join(amps)} with a cabinet into an amp's input: it may sound muffled"))
    return out


def _read_tip(out, tip, ctx, setup):
    """'rig_tip' as an object (text, nam, ir, use) or, from other AIs and older answers, a plain text. An IR is
    dropped into an amp's input or return (the real speaker is the cabinet); 'use' keeps only real downloads."""
    if not isinstance(tip, dict):
        out.rig_tip = str(tip or "").strip()
        return
    out.rig_tip = str(tip.get("text") or "").strip()
    out.tip_nam = str(tip.get("nam") or "").strip()
    out.tip_ir = str(tip.get("ir") or "").strip()
    into_amp = setup is not None and setup.output in ("amp_input", "fx_return")
    if into_amp:
        out.tip_ir = ""
    by_name = {d["file"].lower(): d for d in ctx.downloads}
    use = tip.get("use") if isinstance(tip.get("use"), list) else []
    for name in use:
        d = by_name.get(Path(str(name)).name.lower())
        if d is not None and d not in out.tip_use and not (into_amp and d.get("kind") == "ir"):
            out.tip_use.append(d)


def _brand(desc):
    """The maker in a gear.json description: 'Hiwatt Custom 100. ...' -> {'hiwatt'}, 'Mesa/Boogie Mark ...'
    -> {'mesa', 'boogie'}; Zoom's own designs -> empty."""
    first = desc.split(" ", 1)[0].strip(".,'").lower()
    return set() if first.startswith("zoom") else {w for w in first.split("/") if w}


def _tidy_tip(out, ctx):
    """What the AI's 'rig_tip' gets wrong, put right: (1) no NAM search when the tone already plays a Zoom
    amp modelled on the same maker's amp (Hiwatt asked, HW STACK used, a Hiwatt capture suggested); a text
    that spoke of that capture goes too, and the tip is rebuilt from what is left; (2) on the G3 an IR
    needs a CabIR image, which takes the NAM's place: said when the text does not say it."""
    from .i18n import t
    on = [e for e, o, _ in out.slots if o]
    uses_nam = any((ctx.hosts.get(e.id) or ("",))[0].startswith("nam") for e in on)
    if out.tip_nam and not uses_nam:
        gear = load_gear()
        makers = set().union(*[_brand(gear.get(e.name, "")) for e in on if e.cat == "amp" and not e.custom] or [set()])
        words = set(re.findall(r"[a-z0-9]+", out.tip_nam.lower()))
        if makers & words:
            out.tip_nam = ""
            if re.search(r"\bnam\b|captur|capture", out.rig_tip, re.I):
                out.rig_tip = ""
    tip_irs = bool(out.tip_ir) or any(d.get("kind") == "ir" for d in out.tip_use)
    if ctx.one_host and tip_irs and not ctx.has_cabir and not re.search(r"cab\s*ir", out.rig_tip, re.I):
        note = t("O IR entra numa imagem CabIR, que ocupa o lugar do NAM na G3.",
                 "The IR goes in a CabIR image, which takes the NAM's place on the G3.") if ctx.has_nam else \
            t("O IR entra numa imagem CabIR (aba Firmware).", "The IR goes in a CabIR image (Firmware tab).")
        if out.rig_tip:
            out.rig_tip = out.rig_tip.rstrip() + " " + note
        else:
            out.tip_note = note


def _check_cabinets(out, ctx, setup):
    """Amps and cabinets that do not add up are errors (sent back for correction): the NAM with a Zoom amp,
    two cabinets in a row, and no cabinet at all into monitors or headphones."""
    def knob(e, v, name):
        return v.get(name, dict((n, d) for n, _, d in e.params).get(name))
    on = [(e, v) for e, o, v in out.slots if o]
    kinds = {e.id: k for e, _ in on for k in [(ctx.hosts.get(e.id) or ("",))[0]]}
    nam = [(e, v) for e, v in on if kinds.get(e.id, "").startswith("nam")]
    cabir = [(e, v) for e, v in on if kinds.get(e.id) == "cabir"]
    zoom_amps = [(e, v) for e, v in on if e.cat == "amp" and not e.custom]
    if nam and zoom_amps:
        out.errors.append(f"the NAM capture is already a complete amp: do not use it together with "
                          f"{', '.join(e.name for e, _ in zoom_amps)} (use one amp)")
    cab_amps = [e.name for e, v in zoom_amps if knob(e, v, "CAB") != 22]
    nam_ir = [e for e, v in nam if knob(e, v, "IR")]
    if cabir and (cab_amps or nam_ir):
        out.errors.append(f"two cabinets in a row: {', '.join(cab_amps + [e.name + ' IR' for e in nam_ir])} and "
                          f"CabIR; set the amp's CAB to 22 (or the NAM's IR to 0) when CabIR is the cabinet")
    if setup is not None and setup.output in ("amp_input", "fx_return") and nam:
        if nam_ir:
            out.errors.append("into a guitar amp the real speaker is the cabinet: set the NAM's IR knob to 0")
        elif ctx.nam_full_rig:
            out.errors.append("the NAM capture has its cabinet in it, and into a guitar amp the real speaker is "
                              "already the cabinet (two cabinets): use a Zoom amp with CAB 22 instead, and suggest "
                              "an amp-only or preamp capture in 'rig_tip'")
    if setup is not None and setup.output in ("frfr", "headphones") and (nam or zoom_amps):
        has_cab = bool(cabir or cab_amps or nam_ir or (nam and ctx.nam_full_rig))
        if not has_cab:
            out.errors.append("into monitors or headphones the amp needs a cabinet: an IR (NAM's IR knob or "
                              "CabIR) or the Zoom amp's CAB")


def to_patch(c, ctx, base):
    """The checked answer as a patch built on base (a copy: its unknown bytes and level are kept)."""
    p = copy.deepcopy(base)
    n = ctx.spec.knobs

    def slot(item, empty_id):
        if item is None:
            return patch.Slot(False, empty_id, [0] * n)
        e, on, values = item
        knobs = [values.get(name, dflt) for name, _, dflt in e.params][:n]
        return patch.Slot(on, e.id, knobs + [0] * (n - len(knobs)))

    p.slots = [slot(c.slots[k] if k < len(c.slots) else None, effects.THRU) for k in range(ctx.chain_slots)]
    if ctx.g5:
        p.slots.append(slot(c.zpedal, effects.G5_EMPTY))
    p.name = c.name
    return p


def blank_patch(spec):
    """An empty patch for tests and for building without the pedal's copy (level 100)."""
    p = patch.Patch([patch.Slot(False, effects.THRU, [0] * spec.knobs) for _ in range(spec.slots)], 100, "",
                    bytes(spec.size), spec)
    if spec is patch.G5:
        p.slots[-1].effect = effects.G5_EMPTY
    return p
