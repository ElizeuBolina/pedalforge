"""G3 2.10 and G5 1.20 effect catalogues: ID, name, DSP cost and knobs, read from the firmware maps
(g3/docs/g3_effects_map_2.10.md, g5/docs/g5_effects_map_1.20.md), plus category and colour for the editor."""
import re
from dataclasses import dataclass
from pathlib import Path
from .i18n import t

MAP = Path(__file__).resolve().parent.parent / "g3" / "docs" / "g3_effects_map_2.10.md"
MAP_G5 = Path(__file__).resolve().parent.parent / "g5" / "docs" / "g5_effects_map_1.20.md"
THRU = 107
CABIR_ID = 9                     # Bomber on the original firmware, CabIR or NAM on a PedalForge one
EMPTIED = {2: t("Vazio", "Empty"), 0: t("Vazio2", "Empty2")}   # Z-Organ and M-Filter in a NAM image: their code areas
                                 # hold the weights (the image names them in the app's language: core.empty_names)
# NAM's declared cost per option = the G3's admission budget (210) - the room left for the other
# effects (28 / 62), as g3/nam/build_nam.py writes it (OPTIONS, measured 06/12/2026)
NAM_COST = {"full": 182.0, "eco": 148.0}
NAM_IRS = 5                      # IRs in the NAM + IR test image (knob IR 0..5)
DSP_LIMIT = 210.0                # the G3 admits effects up to this sum (209.97 accepted, 210.23 refused)
DSP_SCALE = 222.0
G3_BOOST = False                 # Configurações: G3 with the unlocked processing (372 MHz, g3/g3_clock372.py)
G3_BOOST_LIMIT = 260.0           # its admission limit (210 x 372 / 300; 259.57 played clean on a G3, 07/12/2026)


def g3_limit():
    """The G3's DSP limit in the editor: Configurações' value, scaled to 260 with the unlocked processing."""
    return DSP_LIMIT * (G3_BOOST_LIMIT / 210.0 if G3_BOOST else 1.0)

DSP_WARN = 180.0                 # amber from here, red from DSP_BAD (Configurações)
DSP_BAD = 200.0
G5_DSP_TESTED = 780.88           # the G5 ran its 8 heaviest amps (8 x 97.61) at once, every one heard in the sound and
                                 # no dropouts (24c loop, 06/12/2026): no limit found, so this is all 8 slots can sum
G5_NAM_LIMIT = 242.1             # a G5 patch with the NAM (182) in it: T Scream + NAM + AnalogDly + Arena (242.08)
                                 # played clean, with HD Reverb instead (250.94) it crackled, and 306 showed
                                 # "DSP Full!" (G5 1.20, Full option, 14/12/2026): the other effects get ~60


def is_nam(e):
    """True for the NAM entry of a PedalForge image (with_nam), on any host."""
    return e is not None and e.custom and e.name == "NAM"

CATS = {
    "dyn": (t("Dinâmica", "Dynamics"), "#5b6270"), "flt": (t("Filtro", "Filter"), "#7d8a2a"), "drv": ("Drive", "#c7781e"),
    "amp": ("Amp", "#a8402f"), "cab": ("IR", "#8a6a2c"), "mod": (t("Modulação", "Modulation"), "#2f6fa8"),
    "dly": ("Delay", "#1f8a7a"), "rev": ("Reverb", "#6b4fa8"), "thru": (t("Vazio", "Empty"), "#3a3c42"),
}
SPECIAL = {0: "flt", 1: "mod", 2: "mod", 3: "mod", 4: "dly", 5: "dly", 6: "dly", 7: "dly", 8: "mod", 9: "mod",
           10: "mod", 11: "mod", 12: "flt", 13: "flt", 14: "mod", 15: "dly", 16: "dly", 17: "rev", 18: "rev",
           19: "mod", 20: "flt", 21: "mod", 22: "drv", 37: "flt", 67: "flt", 68: "flt", 69: "mod", 70: "mod",
           105: "rev", 106: "mod", 107: "thru"}
RANGES = [(23, 29, "dyn"), (30, 36, "flt"), (37, 52, "mod"), (53, 59, "dly"), (60, 66, "rev"), (71, 91, "drv"),
          (92, 104, "amp"), (108, 116, "amp")]
# the G5's IDs from 115 on are its own (0..114 are the G3's, same names and order)
G5_CATS = {115: "flt", 116: "mod", 117: "mod", 118: "flt", 119: "flt", 120: "dyn", 121: "flt", 122: "flt",
           123: "mod", 124: "flt", 125: "dly", 126: "flt", 127: "flt", 128: "flt", 129: "flt", 130: "mod",
           131: "mod", 132: "mod", 133: "flt", 134: "dly", 135: "dyn", 136: "dyn", 137: "mod", 138: "mod",
           139: "dly", 140: "amp", 141: "amp", 142: "mod", 143: "drv", 144: "flt", 145: "drv", 146: "mod",
           147: "mod", 148: "mod", 149: "mod", 150: "dly", 151: "rev", 152: "dly", 153: "dly", 154: "mod",
           155: "mod", 156: "mod", 157: "drv", 158: "mod", 159: "mod", 160: "mod", 161: "dly", 162: "mod",
           163: "mod", 164: "dyn", 165: "thru"}
G5_EMPTY = 165                   # "ZP-None": the empty Z-Pedal choice (what the G5's slot 9 gets when emptied)
EMPTY = (THRU, G5_EMPTY)


# Words the effect search also takes (Patches > library), in Portuguese and English, without accents.
# A query word finds an effect when a word here starts with it (3 letters or more).
CAT_WORDS = {
    "dyn": "dinamica dynamics compressor compressao compression gate noise ruido chiado limiter limitador sustain",
    "flt": "filtro filter equalizador equalizer eq wah envelope",
    "drv": "distorcao distortion overdrive saturacao saturation fuzz boost booster ganho gain crunch",
    "amp": "amplificador amplifier ampli cabecote head combo valvulado valvula tube",
    "cab": "gabinete cabinet caixa falante speaker impulse",
    "mod": "modulacao modulation",
    "dly": "delay eco echo atraso repeticao repeat",
    "rev": "reverb reverberacao ambiente ambience",
    "thru": "vazio empty nada none",
}
# the gear some effects are modelled on (Zoom's manuals), so "marshall" or "tube screamer" find them
GEAR_WORDS = {
    "T Scream": "tube screamer ibanez ts808", "Governor": "guvnor marshall", "Dist+": "mxr",
    "Dist 1": "boss ds1", "Squeak": "proco rat", "FuzzSmile": "fuzz face", "GreatMuff": "big muff ehx",
    "MetalWRLD": "metal zone boss", "HotBox": "matchless", "Aco.Sim": "acustico acoustic violao",
    "TheVibe": "univibe", "Cry": "crybaby", "PedalCry": "crybaby", "PedalVx": "vox",
    "FD COMBO": "fender twin", "VX COMBO": "vox ac30", "US BLUES": "fender tweed bassman",
    "BG CRUNCH": "mesa boogie", "BG DRIVE": "mesa boogie rectifier", "HW STACK": "hiwatt",
    "TANGERINE": "orange", "MS CRUNCH": "marshall", "MS DRIVE": "marshall", "MS 1959": "marshall plexi",
    "DZ DRIVE": "diezel", "TW ROCK": "two rock", "MATCH 30": "matchless", "FD VIBRO": "fender vibroverb",
    "B-BREAKER": "marshall bluesbreaker", "BGN DRIVE": "bogner", "DELUXE-R": "fender deluxe",
    "VX JMI": "vox ac30", "CabIR": "cabir",
    # kinds of effect that are only some of their category's
    "Octave": "oitava octaver", "PitchSHFT": "oitava octave", "MonoPitch": "oitava octave",
    "PDL Pitch": "oitava octave whammy", "PDL MnPit": "oitava octave whammy", "OctPitch": "oitava octave",
    "HPS": "harmonizador harmonizer", "Rt Closet": "leslie rotativo rotary", "Rotary-Z": "leslie rotativo",
    "Chorus": "coro", "StereoCho": "coro chorus", "VintageCE": "coro chorus", "Ensemble": "coro chorus",
    "BendCho": "coro chorus", "Cho+Dly": "coro chorus", "Cho+Rev": "coro chorus", "CHO&REV": "coro chorus",
    "MonoSynth": "sintetizador", "Z-Syn": "sintetizador synth", "Z-Organ": "orgao organ",
    "Tremolo": "tremolo", "DuoTrem": "tremolo", "Tremolo-Z": "tremolo", "TRM&PHSR": "tremolo phaser",
    "Vibrato": "vibrato", "TheVibe": "univibe vibrato", "Slicer": "tremolo",
}


def search_words(e):
    """The extra words the search takes for effect e (its category's and its gear's)."""
    return (CAT_WORDS.get(e.cat, "") + " " + GEAR_WORDS.get(e.name, "")).split()


def is_empty(eid):
    return eid in EMPTY


def pedal_param(name):
    """PDL_L / PDL_R / PDL_V of the G5's Z-Pedal effects: the pedal's travel. The G5 ignores 31 for them
    (all other knobs of Echo-Z, HotSpice, FLNG&DLY and VolBoostZ take it; G5, 06/12/2026)."""
    return name.startswith("PDL_")


@dataclass
class Effect:
    id: int
    name: str
    cost: float
    params: list                 # [(name, max, default)] in parameter order (MIDI param 2 + k)
    cat: str
    custom: bool = False         # PedalForge's own (CabIR)
    hidden: bool = False         # in the firmware but not offered by the pedal (G5): decoded, not listed
    zpedal: bool = False         # G5 Z-Pedal effect: only in the G5's slot 9, the pedal's own unit

    @property
    def empty(self):
        return self.id in EMPTY

    @property
    def budget(self):
        """What it adds to the patch's DSP sum. The G5's Z-Pedal effects are in slot 9, which has DSP of
        its own: with slots 1-8 at 205.68 it took FuzzyBack (64.8) there (G5, 06/12/2026)."""
        return 0.0 if self.zpedal else self.cost

    @property
    def cat_label(self):
        return CATS[self.cat][0]

    @property
    def colour(self):
        return CATS[self.cat][1]


def category(i):
    if i in SPECIAL:
        return SPECIAL[i]
    return next((c for a, b, c in RANGES if a <= i <= b), "mod")


def load(path=MAP, pedal="g3"):
    """The pedal's catalogue {id: Effect} (pedal "g3" or "g5"; the G5 reads MAP_G5 by default)."""
    if pedal == "g5" and path == MAP:
        path = MAP_G5
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        m = re.match(r"\| (\d+) \| ([^|]+?) \|(?:[^|]*\|){2} ([\d.]+) \|([^|]*)\|[^|]*\| ([^|]*)\|", line)
        if not m:
            continue
        i, name, cost, params = int(m[1]), m[2].strip(), float(m[3]), m[5].strip()
        knobs = []
        for p in filter(None, (x.strip() for x in params.split(","))):
            pm = re.match(r"(.+) (\d+)/(\d+)$", p)
            if pm and pm[1] != "OnOff":
                knobs.append((pm[1], int(pm[2]), int(pm[3])))
        if pedal == "g5":
            zp = line.rstrip().rstrip("|").split("|")[-2].strip() == "sim"
            out[i] = Effect(i, name, cost, knobs, G5_CATS.get(i) or category(i),
                            hidden=m[4].strip() != "sim" or i == G5_EMPTY, zpedal=zp)
        else:
            out[i] = Effect(i, name, cost, knobs, category(i))
    want = 166 if pedal == "g5" else 117
    if len(out) != want:
        raise ValueError(f"effect map: {len(out)} effects read from {path}, {want} expected")
    out[THRU].name = t("Vazio", "Empty")
    if G5_EMPTY in out:
        out[G5_EMPTY].name = out[THRU].name
    return out


def with_cabir(effects, n_irs=10, eid=CABIR_ID):
    """The catalogue for a pedal flashed with PedalForge: ID 9 (or eid) is CabIR (IR, HPF, LPF, Level)."""
    effects = dict(effects)
    bomber = effects[eid]
    effects[eid] = Effect(eid, "CabIR", bomber.cost,
                               [("IR", max(0, n_irs - 1), 0), ("HPF", 10, 0), ("LPF", 10, 10), ("Level", 150, 100)],
                               "cab", custom=True)
    return effects


def with_nam(effects, option="full", n_irs=NAM_IRS, emptied=True, eid=CABIR_ID):
    """The catalogue for a pedal flashed with a NAM image: ID 9 is NAM + IR with the option's
    declared cost, and (on the G3, emptied) Z-Organ/M-Filter play the dry signal. The G5's NAM
    always has the 6 knobs (IR 0 = no cabinet). The pedal does not check the DSP sum of
    a patch sent over MIDI, so the editor's DSP bar is what keeps the patch inside the room."""
    effects = dict(effects)
    knobs = [("Input", 100, 50), ("Mix", 100, 100), ("Level", 150, 100)]
    if n_irs or not emptied:
        knobs += [("IR", n_irs, min(1, n_irs)), ("HPF", 10, 0), ("LPF", 10, 10)]
    effects[eid] = Effect(eid, "NAM", NAM_COST[option], knobs, "amp", custom=True)
    for i, name in (EMPTIED.items() if emptied else ()):
        effects[i] = Effect(i, name, effects[i].cost, [], effects[i].cat, custom=True)
    return effects


def catalogue_for(base, slot9, irs=None, unknown_irs=10, g5=False):
    """What ID 9 is on the pedal (Configurações): "cabir", "nam_full", "nam_eco" or "bomber".
    irs: the display names of the IRs flashed with it, when known (sets the IR knob's range).
    g5: the G5's NAM keeps Z-Organ and M-Filter and takes up to 14 IRs."""
    if slot9 == "bomber":
        return base
    if slot9 in ("nam_full", "nam_eco"):
        return with_nam(base, slot9[4:], (unknown_irs if g5 else NAM_IRS) if irs is None else len(irs), emptied=not g5)
    return with_cabir(base, unknown_irs if not irs else len(irs))


G5_HOSTS = {9: "Bomber", 2: "Z-Organ", 11: "MonoSynth"}   # what g5/g5_image.py may replace


def catalogue_for_hosts(base, hosts, unknown_irs=10, g5=False):
    """The catalogue with the effects PedalForge replaced (settings.hosts): {ID: (kind, irs)}."""
    out = dict(base)
    for eid, (kind, irs) in hosts.items():
        if eid not in out:
            continue
        if kind in ("nam_full", "nam_eco"):
            out = with_nam(out, kind[4:], (unknown_irs if g5 else NAM_IRS) if irs is None else len(irs),
                           emptied=not g5, eid=eid)
        elif kind == "cabir":
            out = with_cabir(out, unknown_irs if not irs else len(irs), eid=eid)
        elif kind == "vazio":
            out[eid] = Effect(eid, t("Vazio", "Empty"), out[eid].cost, [], out[eid].cat, custom=True)
        elif kind == "off":                     # removed from the image (Efeitos page): THRU's records, cost 0
            out[eid] = Effect(eid, t("Vazio", "Empty"), 0.0, [], out[eid].cat, custom=True)
        elif kind == "pedal" and irs:
            out[eid] = Effect(eid, irs[0], out[2].cost if 2 in out else out[eid].cost, pedal_knobs(irs[1:]),
                              out[eid].cat, custom=True)
    return out


def pedal_knobs(specs):
    """A library pedal's knobs as kept in settings.hosts: ["NAME:max:default", ...] -> [(name, max, default)]."""
    out = []
    for s in specs:
        try:
            name, mx, df = str(s).rsplit(":", 2)
            out.append((name, int(mx), int(df)))
        except ValueError:
            continue
    return out


def pedal_host_entry(m):
    """settings.hosts value for a library pedal (pedal_pkg manifest): ("pedal", [name, "NAME:max:default", ...])."""
    return ("pedal", [str(m.get("short") or m["title"])[:7]] + [f"{k['name']}:{k['max']}:{k['default']}" for k in m["knobs"]])


def ir_shown(slot9, irs, value):
    """The IR knob of ID 9 as a name: NAM 0 = no cabinet, 1..n = the IRs; CabIR 0..n-1. None if
    the names are not known."""
    if not irs or slot9 == "bomber":
        return None
    if slot9 in ("nam_full", "nam_eco"):
        if value == 0:
            return "NO CAB"
        value -= 1
    return irs[value] if 0 <= value < len(irs) else None


CAB_NAMES = ["FD COMBO 2x12", "DELUXE-R 1x12", "FD VIBRO 2x10", "US BLUES 4x10", "VX COMBO 2x12", "VX JMI 2x12",
             "BG CRUNCH 1x12", "MATCH 30 2x12", "CAR DRIVE 1x12", "TW ROCK 1x12", "TONE CITY 4x12", "HW STACK 4x12",
             "TANGERINE 4x12", "B-BREAKER 2x12", "MS CRUNCH 4x12", "MS 1959 4x12", "MS DRIVE 4x12", "BGN DRIVE 4x12",
             "BG DRIVE 4x12", "DZ DRIVE 4x12", "ALIEN 4x12", "REVO-1 4x12"]   # the amps' CAB knob, 0..21; 22 = none


def cab_shown(value):
    """The amps' CAB knob by its cabinet's name, as the pedal shows it."""
    if 0 <= value < len(CAB_NAMES):
        return CAB_NAMES[value]
    return "NO CAB" if value == len(CAB_NAMES) else str(value)


EQ_GAINS = {"160", "400", "800", "3.2k", "6.4k", "12k", "Gain1", "Gain2"}   # formatter 0xc0023a10, 0..24


def shown(param_name, value):
    """Value as the pedal shows it (PROTOCOL.md section 5: THRSH is stored as shown - 1; the EQ gains,
    GraphicEQ bands and ParaEQ Gain1/2, are stored 0..24 and shown as -12..+12 dB)."""
    if param_name in EQ_GAINS:
        db = value - 12
        return f"{db:+d} dB" if db else "0 dB"
    return value + 1 if param_name == "THRSH" else value
