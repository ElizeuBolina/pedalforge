#!/usr/bin/env python3
"""
core.py - headless core of the Zoom G3/G5 IR loader.

Used by the app (app/firmware.py) and usable from the command line:
  - reads the official updater the user downloaded and recognizes the pedal by its
    SHA-256 (pedals.py): G3 2.10 or G5 1.20;
  - processes each IR (.wav from any folder): channel, sound onset, number of
    taps (256/512/768/1024), normalization, int16 quantization;
  - computes the space: the pedal's precompiled CabIR model gives the new-section size
    (G3: 10,952 B, flash limit 0xF3000; G5: 30,068 B, the free RAM window);
  - builds the CabIR section from the precompiled model, without needing TI's compiler;
  - optionally fits IRs to the amps' CABs (g3_cab_fit, biquads only, 0 B in the section;
    the G5 has the same 23 CAB blocks);
  - generates the .bin with the pedal's builder (g3/g3_rebuild_image.py or
    g5/g5_image.py), with their usual checks;
  - if Zoom Edit&Share is installed, also writes <output>/Edit&Share with CabIR's
    effect for it (IR knob with this bank's names; editshare/make_cabir_zrc.py).

Command-line usage (project saved by the window):
    python core.py project.json <updater.exe> <output_dir>
"""
import json
import os
import struct
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (HERE, ROOT / "g3", ROOT / "g3" / "cabir", ROOT / "g3" / "nam", ROOT / "g3" / "library", ROOT / "editshare"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import pedals                                                   # noqa: E402
from i18n import t                                              # noqa: E402

DEFAULT_MODEL = pedals.G3.model
DEFAULT_KNOBS = ROOT / "g3" / "cabir" / "f14_knobs.json"         # G3 knob records (the G5 builder makes its own)
TAPS = (256, 512, 768, 1024)
CHANNELS = ("left", "right", "average")
FS = 44100
ESTIMATED_ART = 396                    # size of the art generated from G3 2.10 (checked when generating)
LINE_MAX = 9                          # characters per name line on the display (bank maximum)
LIMITS = (6, 5, 6)                    # CabIR name, per line (max 6): the 2nd one past 5-6 spills into the neighboring element (pedal, 29/11)
LABEL_LIMITS = (9, 5, 9)             # CAB labels: firmware texts that already exist
PROJECT_FORMAT = "pedalforge-loader-2"
OLD_FORMATS = ("pedalforge-loader-1", "stompsmith-g3-loader-1")   # Portuguese keys; still open
# keys and channel values of the old project formats
LEGACY_KEYS = {"caminho": "path", "linhas": "lines", "pontos": "taps", "canal": "channel",
               "normalizar": "normalize", "cortar_inicio": "trim_start", "rotulo": "label"}
LEGACY_CHANNELS = {"esquerdo": "left", "direito": "right", "media": "average"}
N_CABS = 22                            # CABs 0..21 (22 is the neutral one)
TAP_GRID = np.geomspace(40, 16000, 200)   # curve grid for the window


# ---------------------------------------------------------------- precompiled model
class Model:
    def __init__(self, d):
        self.d = d
        self.nir_max = d["nir_max"]
        self.magic = int(d["magic"], 16)
        self.sec_lo = int(d["section_lo"], 16)
        self.sec_tam = d["section_size"]
        self.code = bytes.fromhex(d["code_hex"])
        self.code_addr = int(d["code_addr"], 16)
        self.code_limit = int(d["code_limit"], 16)
        self.prefix = bytes.fromhex(d["prefix_hex"])
        self.sym = {k: int(v, 16) for k, v in d["symbols"].items()}
        self.tested = bool(d.get("tested_on_pedal"))
        if self.sec_lo + len(self.prefix) != self.sym["cabir_bank_samples"]:
            raise ValueError("inconsistent model: the prefix does not end at the samples")

    @classmethod
    def load(cls, path=DEFAULT_MODEL):
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    def build_section(self, irs, art):
        """irs: list of (q int16, scale, (L1, L2, L3)). Returns the new section's bytes
        (without the art if art == b""). The art goes right after the samples, 4-aligned."""
        n = len(irs)
        if n > self.nir_max:
            raise ValueError(t("no maximo {n} IRs", n=self.nir_max))
        N = self.nir_max
        sec = bytearray(self.prefix)
        sizes = [len(q) for q, _, _ in irs]
        starts = [sum(sizes[:k]) for k in range(n)]
        pad = [0] * (N - n)
        cab = struct.pack(f"<II{N}f{N}i{N}I{N}I", self.magic, n,
                          *([float(e) for _, e, _ in irs] + pad),
                          *([int(np.sum(q, dtype=np.int64)) for q, _, _ in irs] + pad),
                          *(starts + pad), *(sizes + pad))
        o = self.sym["cabir_bank"] - self.sec_lo
        sec[o:o + len(cab)] = cab
        names = bytearray(N * 3 * 12)
        for k, (_, _, lin) in enumerate(irs):
            for j, text in enumerate(lin):
                b = text.encode("ascii")
                names[(k * 3 + j) * 12:(k * 3 + j) * 12 + len(b)] = b
        o = self.sym["cabir_bank_name"] - self.sec_lo
        sec[o:o + len(names)] = names
        for q, _, _ in irs:
            sec += np.asarray(q, dtype="<i2").tobytes()
        if art:
            sec += bytes(-len(sec) % 4) + art + bytes(-len(art) % 4)
        return bytes(sec)

    def art_addr(self, total_taps):
        o = len(self.prefix) + 2 * total_taps
        return self.sec_lo + o + (-o % 4)

    def space(self, taps, art=ESTIMATED_ART, limit=None):
        """New section usage for a list of tap counts. limit: the section's room when it is not
        sec_tam (G3 without the rhythm's sounds: cabir_limit)."""
        limit = limit or self.sec_tam
        fixed = len(self.prefix)
        samples = 2 * sum(taps)
        align = -(fixed + samples) % 4
        art_t = art + (-art % 4)
        total = fixed + samples + align + art_t
        return dict(limit=limit, fixed=fixed, samples=samples, art=art_t + align,
                    per_ir=[2 * p for p in taps], total=total, free=limit - total,
                    code=len(self.code), code_limit=self.code_limit - self.code_addr)


# ---------------------------------------------------------------- IRs
@dataclass
class IR:
    path: str
    lines: list = field(default_factory=lambda: ["IR", "", ""])
    taps: int = 1024
    channel: str = "left"
    normalize: bool = True
    trim_start: bool = True

    def validate(self):
        if self.taps not in TAPS:
            raise ValueError(t("{filename}: pontos tem de ser um de {taps}", filename=self.file_name(), taps=TAPS))
        if self.channel not in CHANNELS:
            raise ValueError(t("{filename}: canal invalido", filename=self.file_name()))
        error = validate_lines(self.lines)
        if error:
            raise ValueError(f"{self.file_name()}: {error}")

    def file_name(self):
        return Path(self.path).name


def validate_lines(lines, limits=LIMITS):
    if len(lines) != 3:
        return t("o nome precisa de 3 linhas")
    for j, lin in enumerate(lines):
        if len(lin) > limits[j]:
            return t("linha {n} ('{text}') passa de {lim} caracteres", n=j + 1, text=lin, lim=limits[j])
        if not all(32 <= ord(c) < 127 for c in lin) or '"' in lin or "\\" in lin:
            return t("'{text}': use so letras, numeros e simbolos simples (sem acentos, aspas ou \\)", text=lin)
    if not any(lin.strip() for lin in lines):
        return t("o nome nao pode ficar vazio")
    return None


def fit_lines(lines, limits=LIMITS):
    """Fits a name to validate_lines: 3 lines, simple ASCII only, cut to the limits.
    E.g. ['MARSHALL', '4x12', 'GREENBACK'] -> ['MARSHA', '4x12', 'GREENB']."""
    lin = [str(x) for x in (list(lines or []) + ["", "", ""])[:3]]
    out = []
    for j, x in enumerate(lin):
        x = "".join(c for c in x if 32 <= ord(c) < 127 and c not in '"\\')
        out.append(x[:limits[j]].rstrip())
    if not any(x.strip() for x in out):
        out[0] = "IR"
    return out


def suggested_name(path):
    """3 lines from the first 3 words of the file name, truncated to LIMITS.
    E.g. 'Orange 4x12 V30 shure57 cn.wav' -> ORANGE / 4x12 / V30."""
    import re
    pal = [p for p in Path(path).stem.replace("_", " ").replace("-", " ").split() if p]
    lin = []
    for j, p in enumerate(pal[:3]):
        p = "".join(c for c in p if 32 <= ord(c) < 127 and c not in '"\\')
        p = re.sub(r"(\d)X(\d)", r"\1x\2", p.upper())            # 4X12 -> 4x12
        lin.append(p[:LIMITS[j]])
    return (lin + ["", "", ""])[:3]


def read_wav(path):
    """(fs, channels, float matrix [samples, channels])."""
    try:
        import soundfile as sf
        x, fs = sf.read(str(path), dtype="float64", always_2d=True)
    except Exception:                                          # noqa: BLE001
        from scipy.io import wavfile
        fs, x = wavfile.read(path)
        if np.issubdtype(x.dtype, np.integer):
            x = x.astype(np.float64) / np.iinfo(x.dtype).max
        x = np.atleast_2d(x.astype(np.float64).T).T
    if x.size == 0:
        raise ValueError(t("{filename}: arquivo sem amostras", filename=Path(path).name))
    return fs, x.shape[1], x


def _signal(ir):
    """IR signal at 44.1 kHz, with channel and onset applied."""
    from math import gcd
    fs, ch, x = read_wav(ir.path)
    if ir.channel == "right" and ch > 1:
        s = x[:, 1]
    elif ir.channel == "average" and ch > 1:
        s = x.mean(axis=1)
    else:
        s = x[:, 0]
    if ir.trim_start:                                        # same criterion as g3_ir_survey.load
        pk = np.max(np.abs(s)) or 1
        on = int(np.argmax(np.abs(s) > pk * 0.01))
        s = s[max(0, on - 8):]
    if fs != FS:
        from scipy.signal import resample_poly
        g = gcd(FS, fs)
        s = resample_poly(s, FS // g, fs // g)
    return fs, ch, s


def _curve(h):
    n = 1 << 15
    f = np.fft.rfftfreq(n, 1 / FS)
    p = np.abs(np.fft.rfft(h, n)) ** 2
    out = np.empty(len(TAP_GRID))
    for i, g in enumerate(TAP_GRID):                               # 1/6 octave
        m = (f[1:] >= g * 2 ** (-1 / 12)) & (f[1:] <= g * 2 ** (1 / 12))
        out[i] = 10 * np.log10(np.mean(p[1:][m]) + 1e-20) if m.any() else np.nan
    return out


def process(ir):
    """Converts an IR. Returns a dict with q (int16), esc, q_error_db, tail_pct, duration_ms, fs,
    channels and the curves (dB on TAP_GRID) of the full IR and the truncated IR."""
    from make_ir_header import convert
    ir.validate()
    fs, ch, s = _signal(ir)
    q, scl, err = convert(s, FS, ir.taps, normalize=ir.normalize)
    e = s ** 2
    tot = float(np.sum(e)) or 1.0
    tail_cut = 100.0 * float(np.sum(e[ir.taps:])) / tot
    h = q.astype(np.float64) * scl
    # the full IR on the same scale as the truncated one (same normalization gain)
    m = min(len(s), ir.taps)
    k = float(np.dot(h[:m], s[:m]) / (np.dot(s[:m], s[:m]) or 1))
    return dict(q=q, scl=float(np.float32(scl)), q_error_db=float(err), tail_pct=tail_cut,
                duration_ms=1000.0 * len(s) / FS, fs=fs, channels=ch,
                full_curve=_curve(s * k), cut_curve=_curve(h))


# ---------------------------------------------------------------- firmware
def estimated_art(pedal):
    """Display art size in the new section before the updater is read (G3 only; the G5's
    art goes over Bomber's)."""
    return ESTIMATED_ART if pedal.art else 0


class Firmware:
    """Official updater, read, checked and recognized (self.pedal: pedals.G3 or pedals.G5)."""

    def __init__(self, path):
        import pefile
        from g3_map_effects import Mem
        self.path = Path(path)
        exe = self.path.read_bytes()
        self.pedal = pedals.by_updater(exe)
        if self.pedal is None:
            raise ValueError(t("este arquivo nao e um updater oficial suportado (SHA-256 diferente). "
                               "Suportados:\n{entries}", entries=pedals.updater_names()))
        pe = pefile.PE(data=exe)
        for entry in pe.DIRECTORY_ENTRY_RESOURCE.entries:
            if entry.name and entry.name.decode() == "BIN":
                r = entry.directory.entries[0].directory.entries[0].data.struct
                off = pe.get_offset_from_rva(r.OffsetToData)
                self.blob = exe[off:off + r.Size]
                break
        else:
            raise ValueError(t("recurso BIN nao encontrado no updater"))
        if pedals.sha256(self.blob) != self.pedal.bin_sha:
            raise ValueError(t("o firmware dentro do updater nao e o {version} esperado", version=self.pedal.firmware))
        self.mem = Mem.from_ais(self.blob)
        self._art = None
        self._cabs = None
        self._model = None

    def model(self):
        """The pedal's precompiled CabIR model."""
        if self._model is None:
            self._model = Model.load(self.pedal.model)
        return self._model

    def art(self):
        """CabIR display art that goes in the new section (G3); b"" on the G5, where
        g5_image.py writes it over Bomber's art instead."""
        if self._art is None:
            if self.pedal.art:
                from make_art import build_art
                self._art = build_art(self.mem, self.pedal.zorgan_art)[0]
            else:
                self._art = b""
        return self._art

    def _cstr(self, addr):
        r = self.mem.raw(addr, 16)
        return r[:r.index(0)].decode("ascii", "replace")

    def cab_names(self):
        """[(L1, L2, L3)] of CABs 0..21 as they appear on the display."""
        return [tuple(self._cstr(self.mem.u32(self.pedal.cab_names_addr + k * 12 + 4 * j)) for j in range(3))
                for k in range(N_CABS)]

    def cabs(self):
        """(pointers, blocks of 55 floats) of the 23 CABs (22 is the neutral one)."""
        if self._cabs is None:
            ptrs = tuple(self.mem.u32(self.pedal.cab_blocks + 4 * k) for k in range(N_CABS + 1))
            self._cabs = ptrs, [struct.unpack("<55f", self.mem.raw(p, 220)) for p in ptrs]
        return self._cabs

    def _text_section(self):
        return next(d for i, _, d in self.mem.secs if i == self.pedal.text_section)

    def firmware_texts(self):
        """(Whole) texts that already exist in the firmware's text section: the only ones accepted in CAB labels."""
        s = self._text_section()
        out, seg_start = set(), 0
        for k, b in enumerate(s):
            if b == 0:
                txt = s[seg_start:k]
                if 1 <= len(txt) <= LINE_MAX and all(32 <= c < 127 for c in txt):
                    out.add(txt.decode())
                seg_start = k + 1
        return sorted(out, key=lambda x: (x.upper(), x))

    def text_exists(self, text):
        return (text.encode("ascii", "replace") + b"\0") in self._text_section()


# ---------------------------------------------------------------- IR in place of a CAB
@dataclass
class CabSwap:
    path: str
    channel: str = "left"
    label: list = None                # None = keep the CAB's original label


RESTARTS_CAB = 48                      # g3_cab_fit.fit tries; 12 can land in a worse local minimum


def fit_still_valid(adj, swap):
    """True if a cached fit_cab() result still matches the swap (same IR file and channel)."""
    return bool(adj) and adj.get("ir") == swap.path and adj.get("channel") == swap.channel


FIT_CACHE_VERSION = 1                  # bump when the fit (target, restarts, block) changes its result


def fit_cache_key(fw, path, channel):
    """Key of a CAB fit: the IR's bytes (not its name: a renamed or moved file still hits), the
    channel, the firmware (reference level and neutral CAB) and the fit's version. The CAB number
    is not in it: the same IR fits every CAB the same way, only the 'original' curve changes."""
    import hashlib
    h = hashlib.sha256(Path(path).read_bytes())
    h.update(f"|{channel}|{fw.pedal.id}|{RESTARTS_CAB}|{FIT_CACHE_VERSION}".encode())
    return h.hexdigest()[:32]


def fit_cab(fw, swap, n_cab, progress=None, pool=None, cache_dir=None):
    """Fits the IR to a CAB's biquads (g3_cab_fit). Returns the block and the curves.
    progress(done, total) after each restart; pool: executor for the restarts (same result);
    cache_dir: folder of earlier fits, read before fitting and written after (a hit takes ms)."""
    import g3_cab_fit as cf
    from g3_cab_response import response
    path, channel = swap.path, swap.channel                 # read once: the window may edit the swap meanwhile
    ptrs, cabs = fw.cabs()
    cached = None
    if cache_dir is not None:
        key = fit_cache_key(fw, path, channel)
        cached = Path(cache_dir) / f"{key}.json"
        try:
            adj = json.loads(cached.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        else:
            return dict(adj, cab=n_cab, ir=path, channel=channel, cached=True,
                        original_curve=response(cabs[n_cab], cf.GRID, FS)[0].tolist())
    adj = _fit_cab(cf, response, fw, path, channel, progress, pool)
    if cached is not None:
        try:
            cached.parent.mkdir(parents=True, exist_ok=True)
            tmp = cached.with_suffix(".tmp")
            tmp.write_text(json.dumps(adj), encoding="utf-8")
            tmp.replace(cached)
        except OSError:
            pass                                            # a cache that can't be written only costs time
    return dict(adj, cab=n_cab, ir=path, channel=channel,
                original_curve=response(cabs[n_cab], cf.GRID, FS)[0].tolist())


def _fit_cab(cf, response, fw, path, channel, progress, pool):
    """The fit itself, without the CAB-specific parts (cab, ir, original curve)."""
    ir = IR(path, taps=1024, channel=channel, trim_start=True)
    _, _, s = _signal(ir)
    n = 1 << int(np.ceil(np.log2(max(len(s), 4096) * 2)))
    H = np.fft.rfft(s, n)
    f = np.fft.rfftfreq(n, 1 / FS)
    db = 20 * np.log10(np.abs(H) + 1e-12)
    keep = (f >= 20) & (f <= 20000)
    target = np.interp(np.log(cf.GRID), np.log(f[keep]), cf.smooth_oct(f[keep], db[keep]))
    ptrs, cabs = fw.cabs()
    ref = cf.reference_level(cabs)
    target = target - np.mean(target[cf.BAND]) + ref
    secs, rms, mx = cf.fit(target, restarts=RESTARTS_CAB, progress=progress, pool=pool)
    blk = cf.build_block(cabs[22], secs)
    radius = cf.check_stable(blk)
    if radius >= 0.9999:
        raise ValueError(t("ajuste instavel (raio {radius:.5f}); tente outro IR", radius=radius))
    return dict(rms_error_db=round(rms, 2), max_error_db=round(mx, 2),
                max_pole_radius=round(radius, 5), block_hex=struct.pack("<55f", *blk).hex(),
                tap_grid=cf.GRID.tolist(), target_curve=target.tolist(),
                fit_curve=response(blk, cf.GRID, FS)[0].tolist())


# ---------------------------------------------------------------- project
def app_dirs():
    """Folders the output must stay out of: the project, and in the release .exe also the
    program's folder (a new version replaces it; on macOS the whole PedalForge.app)."""
    dirs = [ROOT]
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        dirs.append(exe.parents[2] if sys.platform == "darwin" else exe.parent)
    return dirs


def inside_app(path):
    p = Path(path).resolve()
    return any(p == d or d in p.parents for d in app_dirs())


def _from_legacy(d):
    """Project dict in an old format (Portuguese keys and channel names) -> current keys."""
    def item(x):
        x = {LEGACY_KEYS.get(k, k): v for k, v in x.items()}
        if "channel" in x:
            x["channel"] = LEGACY_CHANNELS.get(x["channel"], x["channel"])
        return x
    return dict(format=PROJECT_FORMAT, irs=[item(i) for i in d.get("irs", [])],
                cabs={k: item(v) for k, v in d.get("cabs", {}).items()})


@dataclass
class Project:
    irs: list = field(default_factory=list)                     # [IR]
    cabs: dict = field(default_factory=dict)                    # {n_cab: CabSwap}

    def to_json(self):
        return dict(format=PROJECT_FORMAT,
                    irs=[asdict(i) for i in self.irs],
                    cabs={str(k): asdict(v) for k, v in sorted(self.cabs.items())})

    @classmethod
    def from_json(cls, d):
        """Also fits IR names saved under older limits (e.g. 9/5/9) to LIMITS;
        the changes are listed in .fits as (file, old lines, new lines)."""
        fmt = d.get("format", d.get("formato"))
        if fmt not in (PROJECT_FORMAT, *OLD_FORMATS):
            raise ValueError(t("arquivo de projeto desconhecido"))
        if fmt in OLD_FORMATS:
            d = _from_legacy(d)
        pr = cls(irs=[IR(**i) for i in d.get("irs", [])],
                 cabs={int(k): CabSwap(**v) for k, v in d.get("cabs", {}).items()})
        pr.fits = []
        for ir in pr.irs:
            new_secs = fit_lines(ir.lines)
            if new_secs != list(ir.lines):
                pr.fits.append((ir.file_name(), list(ir.lines), new_secs))
                ir.lines = new_secs
        return pr

    def save(self, path):
        Path(path).write_text(json.dumps(self.to_json(), indent=1, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path):
        return cls.from_json(json.loads(Path(path).read_text(encoding="utf-8")))


def knobs_for(n_irs, path=DEFAULT_KNOBS):
    """CabIR knob records with the IR knob maximum = n_irs - 1 (field +0x0A)."""
    kn = json.loads(Path(path).read_text(encoding="utf-8"))
    r = bytearray(bytes.fromhex(kn[0]["after"]))
    if r[:3] != b"IR\0":
        raise ValueError("the 1st knob record is not IR")
    struct.pack_into("<H", r, 0x0A, n_irs - 1)
    struct.pack_into("<H", r, 0x0C, 0)                          # default = IR 0
    kn[0]["after"] = r.hex()
    return kn


def cabir_limit(pedal_id, rhythm, freed=0):
    """Room of the CabIR section: larger on a G3 image without the rhythm's sounds (g3_rhythm.py)
    or with stock effects removed (freed: flash they give back, g3_disable.py), whose flash goes to
    the new sections, up to its RAM window (g3_rhythm.CABIR_LIMIT); None = the model's own."""
    if pedal_id != "g3" or not (rhythm or freed > 0):
        return None
    import g3_rhythm as rh
    from build_cabir_section import SEC_SIZE
    return min(rh.CABIR_LIMIT, SEC_SIZE + freed + (rh.FREED if rhythm else 0))


def disable_taken(pedal_id, irs=False, nam=False, library=()):
    """G3 effect IDs other parts of the next image use, so they cannot be removed: CabIR's host
    (Bomber, 9), NAM's (Bomber, and Z-Organ / M-Filter, whose code areas hold its weights), the
    library pedals' hosts."""
    if pedal_id != "g3":
        return set()
    taken = {int(h) for _, h in library}
    if irs:
        taken.add(9)
    if nam:
        taken |= {0, 2, 9}
    return taken


_freed_cache = {}
ANCHOR = 0xC00D8240          # start of g3_rebuild_image.FREE_RAM, below the library pedals (build_pedal.LIB_LO)


def disabled_freed(fw, ids, taken=()):   # noqa: D401 - ids already filtered by the caller (library hosts count)
    """Flash the G3 effects in ids give back when removed (those in taken are kept)."""
    if fw is None or fw.pedal.id != "g3":
        return 0
    import g3_disable as gd
    ids = tuple(sorted(int(i) for i in ids if int(i) not in taken and not gd.blocked(i)))
    if ids not in _freed_cache:
        _freed_cache[ids] = gd.freed_by(ids, fw.mem)
    return _freed_cache[ids]


def _disable_args(fw, disabled, tmp, log, taken=(), cut_only=()):
    """Builder arguments that remove stock G3 effects (g3_disable.py): their records point at THRU's
    and their own code and art leave the image. cut_only: library pedal hosts (their records become
    the pedal's): only their code and art are cut. Returns (args, flash freed)."""
    import g3_disable as gd
    ids = sorted({int(i) for i in disabled} - gd.NOT_DISABLED)
    locked = [i for i in ids if gd.blocked(i)]
    if locked:
        log(t("efeitos mantidos (compartilham código com outros): {ids}", ids=", ".join(map(str, locked))))
    ids = [i for i in ids if not gd.blocked(i)]
    kept = [i for i in ids if i in taken and i not in cut_only]
    if kept:
        log(t("efeitos mantidos (outra parte da imagem usa): {ids}", ids=", ".join(map(str, kept))))
    ids = [i for i in ids if i not in taken or i in cut_only]
    if not ids:
        return [], 0
    alts, cuts, freed, info = gd.plan(fw.mem, ids, name=empty_names()[0],
                                      taken=set(taken) - set(cut_only), cut_only=set(cut_only))
    (tmp / "disable.json").write_text(json.dumps(alts, indent=1), encoding="utf-8")
    for i in info:
        log(t("efeito {name} removido: {n} B de flash liberados", name=i["name"], n=i["freed"]))
    log(t("{k} efeitos removidos: {n} B de flash liberados (EXPERIMENTAL)", k=len(info), n=freed))
    return ["--changes", str(tmp / "disable.json")] + [f"--cut={a:X}-{b:X}" for a, b in cuts], freed


def _process_irs(project, model, art, log, limit=None):
    """Processes the project's IRs and checks the space. Returns [(q, scale, lines)]."""
    proc = []
    for k, ir in enumerate(project.irs):
        r = process(ir)
        proc.append((r["q"], r["scl"], tuple(ir.lines)))
        log(t("IR {k}: {filename} -> {taps} pontos, '{name}', cauda cortada {tail_cut:.2f}%", k=k,
              filename=ir.file_name(), taps=ir.taps, name=" / ".join(ir.lines), tail_cut=r["tail_pct"]))
    room = model.space([len(q) for q, _, _ in proc], len(art), limit)
    if room["free"] < 0:
        raise ValueError(t("nao cabe: faltam {n} B na secao nova", n=-room["free"]))
    return proc, room


def generate(fw, project, output, model=None, fits=None, log=print, editshare=None, cabir_host=9, boost=False,
             tuner=False, rhythm=False, library=None, disabled=()):
    """Generates <output>/bin_resource_mod.bin for fw.pedal. fits: {n_cab: fit_cab result} already
    computed (missing ones are computed here). editshare: an Edit&Share folder the user chose
    (else it is looked up). boost: G3 with the unlocked processing (372 MHz, g3_clock372.py).
    tuner: G3 with the steadier tuner (g3_tuner.py). rhythm: G3 without the rhythm's drum sounds,
    metronome kept (g3_rhythm.py). library: G3 pedals from the library, [(.pfpedal path, host effect ID)]
    (g3/library/build_pedal.py). disabled: G3 stock effect IDs to remove from the image
    (g3_disable.py; needs a new section to take the flash they free). Returns the path of the .bin."""
    pedal = fw.pedal
    model = model or fw.model()
    library = list(library or [])
    if library and pedal.id != "g3":
        raise ValueError(t("pedais da biblioteca: só na G3 por enquanto"))
    output = Path(output).resolve()
    if inside_app(output):
        raise ValueError(t("escolha uma pasta de saida fora da pasta do projeto PedalForge"))
    if not project.irs and not project.cabs and not library and not (disabled and pedal.id == "g3"):
        raise ValueError(t("nada a fazer: adicione IRs ao CabIR ou troque algum CAB"))
    if len(project.irs) > model.nir_max:
        raise ValueError(t("no maximo {n} IRs no CabIR", n=model.nir_max))
    args = []
    sec_len = 0                                                  # G3: bytes of the new section (CabIR)
    tmp = Path(tempfile.mkdtemp(prefix="pedalforge_loader_"))
    dis_args, freed = [], 0
    if disabled and pedal.id == "g3":
        dis_args, freed = _disable_args(fw, disabled, tmp, log,
                                        disable_taken(pedal.id, irs=bool(project.irs), library=library),
                                        cut_only={int(h) for _, h in library} - ({9} if project.irs else set()))
        if dis_args and not (project.irs or library or tuner or boost):
            # no other new section to take the padding up to 0xF3000: a 4-byte anchor in the free RAM window
            (tmp / "anchor.bin").write_bytes(bytes(4))
            dis_args += ["--new-section", f"{ANCHOR:X}={tmp / 'anchor.bin'}"]
        if not dis_args and not (project.irs or project.cabs or library):
            raise ValueError(t("nada a fazer: adicione IRs ao CabIR ou troque algum CAB"))
    if project.irs and pedal.id == "g3":
        from build_cabir_section import entry_changes
        art = fw.art()
        proc, room = _process_irs(project, model, art, log, cabir_limit(pedal.id, rhythm, freed))
        sec = model.build_section(proc, art)
        if len(sec) != room["total"]:
            raise ValueError("section size differs from the computed one")
        sym = dict(model.sym)
        sym["cabir_art"] = model.art_addr(sum(len(q) for q, _, _ in proc))
        if sec[sym["cabir_art"] - model.sec_lo:][:len(art)] != art:
            raise ValueError("art out of place")
        alts = entry_changes(fw.mem, sym, model.code, knobs_for(len(proc)))
        (tmp / "cabir.json").write_text(json.dumps(alts, indent=1), encoding="utf-8")
        (tmp / "section.bin").write_bytes(sec)
        sec_len = len(sec)
        args += ["--changes", str(tmp / "cabir.json"),
                 "--new-section", f"{model.sec_lo:X}={tmp / 'section.bin'}"]
        log(t("secao nova: {n} de {size} B ({free} B livres)", n=len(sec), size=room["limit"], free=room["free"]))
    elif project.irs:                                            # G5: g5_image.py builds the section and the patches
        _, room = _process_irs(project, model, b"", log)
        Project(irs=project.irs).save(tmp / "cabir_irs.json")
        args += ["--cabir", str(tmp / "cabir_irs.json"), "--cabir-host", str(cabir_host), "--empty-name", empty_names()[0]]
        log(t("secao nova: {n} de {size} B ({free} B livres)", n=room["total"], size=model.sec_tam,
              free=room["free"]))
    lib_cost = 0
    if library:
        lib_args, lib_cost = _library_args(fw, library, tmp, log, taken={9} if project.irs else set())
        args = lib_args + args                                   # before CabIR's: the last section gets the padding
        from build_cabir_section import SEC_SIZE
        room = SEC_SIZE + freed - sec_len - lib_cost
        if rhythm:
            import g3_rhythm as rh
            room += rh.FREED
        if room < 0:
            raise ValueError(t("os pedais da biblioteca não cabem: faltam {n} B de flash. Use menos IRs ou menos pedais.", n=-room)
                             if rhythm else t("os pedais da biblioteca não cabem: faltam {n} B de flash. Ligue \"ritmo sem "
                                              "bateria\" em Configurações ou use menos IRs.", n=-room))
    fits = dict(fits or {})
    for n, swap in sorted(project.cabs.items()):
        adj = fits.get(n)
        if not fit_still_valid(adj, swap):
            log(t("CAB {n}: ajustando {filename} ...", n=n, filename=Path(swap.path).name))
            adj = fit_cab(fw, swap, n)
        (tmp / f"cab{n}.json").write_text(json.dumps(adj), encoding="utf-8")
        args += ["--cab", f"{n}={tmp / f'cab{n}.json'}"]
        log(t("CAB {n}: {filename}, erro RMS {rms} dB", n=n, filename=Path(swap.path).name, rms=adj["rms_error_db"]))
        if swap.label:
            error = validate_lines(swap.label, LABEL_LIMITS)
            missing = [x for x in swap.label if not fw.text_exists(x)]
            if error or missing:
                raise ValueError(t("rotulo do CAB {n}: {error}", n=n, error=error or t(
                    "textos que nao existem no firmware: {texts}", texts=", ".join(missing))))
            args += ["--label", f"{n}={'/'.join(swap.label)}"]
    if (boost or tuner or rhythm) and pedal.id == "g3":
        from build_cabir_section import SEC_SIZE
        args = _g3_extra_args(fw, SEC_SIZE + freed - sec_len - lib_cost, tmp, log, boost=boost, tuner=tuner,
                              rhythm=rhythm, has_section=bool(sec_len or library)) + args
    _run_builder(fw, output, args + dis_args, log)
    project.save(output / "loader_project.json")
    if project.irs and cabir_host != 9:
        log(t("Edit&Share: o CabIR no lugar de outro efeito que não o Bomber não tem arquivos para ele"))
    elif project.irs:
        editshare_files(pedal, project, output, log, editshare)
    return output / "bin_resource_mod.bin"


def _library_args(fw, library, tmp, log, taken=()):
    """Builder arguments for library pedals (g3/library/build_pedal.py), one new section each, packed
    from build_pedal.LIB_LO. taken: effect IDs other parts of the image already replace.
    Returns (args, flash bytes they take)."""
    import build_pedal as bp
    args, cost, addr, used = [], 0, bp.LIB_LO, set(taken)
    for k, (path, host) in enumerate(library):
        host = int(host)
        if host in used:
            raise ValueError(t("dois itens no lugar do mesmo efeito (ID {id})", id=host))
        used.add(host)
        try:
            alts, sec, info = bp.build(fw.mem, path, host, addr, limit=bp.LIB_HI - addr)
        except ValueError as e:
            raise ValueError(t("pedal {file}: {err}", file=Path(path).name, err=e)) from None
        (tmp / f"pedal{k}.json").write_text(json.dumps(alts, indent=1), encoding="utf-8")
        (tmp / f"pedal{k}.bin").write_bytes(sec)
        args += ["--changes", str(tmp / f"pedal{k}.json"), "--new-section", f"{addr:X}={tmp / f'pedal{k}.bin'}"]
        cost += 12 + len(sec)
        log(t("pedal {name} no lugar do {host}: {n} B (código e dados {code} B, tela {art} B)", name=info["name"],
              host=info["host_name"], n=len(sec), code=info["code"], art=info["art"]))
        addr = (addr + len(sec) + 255) & ~255
    return args, cost


def empty_names():
    """Display names of the effects an image empties (their code areas hold PedalForge's code), in
    the app's language: ("Vazio", "Vazio2") or ("Empty", "Empty2")."""
    import i18n
    return ("Empty", "Empty2") if i18n.LANG == "en" else ("Vazio", "Vazio2")


def _boost_args(fw, flash_free, tmp, log, nam_alts=None):
    """Builder arguments for the G3's unlocked processing (372 MHz): its patches and, when the flash
    has room, the hook's own new section. They go BEFORE the other new section (the last one is
    padded to the end of the flash)."""
    import g3_clock372 as ck
    try:
        alts, secs = ck.plan(fw.mem, flash_free, nam_alts)
    except ValueError:
        raise ValueError(t("sem espaço para o processamento liberado ({n} B): use um IR a menos",
                           n=ck.SECTION_COST)) from None
    (tmp / "clock372.json").write_text(json.dumps(alts, indent=1), encoding="utf-8")
    args = ["--changes", str(tmp / "clock372.json")]
    for addr, data in secs:
        (tmp / "clock372.bin").write_bytes(data)
        args += ["--new-section", f"{addr:X}={tmp / 'clock372.bin'}"]
    log(t("processamento liberado: {mhz} MHz, limite de DSP {limit:g}", mhz=ck.MHZ, limit=ck.LIMIT))
    return args


def _tuner_args(fw, flash_free, tmp, log):
    """Builder arguments for the G3's steadier tuner (g3_tuner.py): the branch patch and its new
    section. They go before the other new sections (the last one is padded to the end of the flash)."""
    import g3_tuner as tu
    try:
        alts, secs = tu.plan(fw.mem, flash_free)
    except ValueError:
        raise ValueError(t("sem espaço para o afinador melhorado ({n} B): use um IR a menos ou IRs mais curtos",
                           n=tu.SECTION_COST)) from None
    (tmp / "tuner.json").write_text(json.dumps(alts, indent=1), encoding="utf-8")
    args = ["--changes", str(tmp / "tuner.json")]
    for addr, data in secs:
        (tmp / "tuner.bin").write_bytes(data)
        args += ["--new-section", f"{addr:X}={tmp / 'tuner.bin'}"]
    log(t("afinador melhorado: verde estável (1,7 / 3,5 cents) e relógio no visor"))
    return args


def _rhythm_args(fw, tmp, log):
    """Builder arguments for the G3 without the rhythm's drum sounds (g3_rhythm.py): the 5 sounds
    point at the click, and section 17 keeps only the click."""
    import g3_rhythm as rh
    (tmp / "rhythm.json").write_text(json.dumps(rh.changes(fw.mem), indent=1), encoding="utf-8")
    (tmp / "click.bin").write_bytes(rh.click_section(fw.mem))
    log(t("ritmo sem bateria: o metrônomo toca um clique ({n} B de flash liberados)", n=rh.FREED))
    return ["--changes", str(tmp / "rhythm.json"), "--replace-section", f"{rh.SEC17:X}={tmp / 'click.bin'}"]


def _g3_extra_args(fw, flash_free, tmp, log, boost=False, tuner=False, nam_alts=None, rhythm=False,
                   has_section=True):
    """Arguments of the G3's optional modes (372 MHz, steadier tuner, no rhythm sounds), each
    checked against the flash left by the others. has_section: the image has a new section of
    its own (CabIR / NAM). The room freed by rhythm needs some new section to pad to 0xF3000: that
    one, the tuner's or the 372 MHz hook's (which always gets its own with the room freed)."""
    args = []
    if rhythm and (has_section or tuner or boost):
        import g3_rhythm as rh
        flash_free += rh.FREED
        args += _rhythm_args(fw, tmp, log)
    elif rhythm:
        log(t("ritmo mantido: a imagem não tem seção nova para usar o espaço"))
    if boost:
        b = _boost_args(fw, flash_free, tmp, log, nam_alts=nam_alts)
        if "--new-section" in b:
            import g3_clock372 as ck
            flash_free -= ck.SECTION_COST
        args += b
    if tuner:
        args = _tuner_args(fw, flash_free, tmp, log) + args
    return args


def _run_builder(fw, output, args, log):
    """Runs the pedal's image builder (g3_rebuild_image.py / g5_image.py) with its usual checks."""
    pedal = fw.pedal
    cmd = [sys.executable, str(pedal.builder), str(fw.path), str(output)] + args
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(pedal.builder.parent),
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    for line in (r.stdout + r.stderr).splitlines():
        if line.strip() and not line.startswith((" ", "{", "}", "\"")):
            log(line)
    if r.returncode != 0:
        raise RuntimeError(t("{script} recusou a imagem (veja o registro)", script=pedal.builder.name))


# ---------------------------------------------------------------- NAM (G3 and G5)
NAM_FORMAT = "pedalforge-nam-1"
NAM_FIT_VERSION = 1                    # bump when build_nam.fit_ir changes its result


@dataclass
class NamProject:
    """A NAM image: one A2 Lite capture, the option (full rate / half rate) and its cabinet IRs
    (up to nam_max_irs: 7 on the G3, 14 on the G5)."""
    capture: str = ""
    option: str = "full"                                        # "full" | "eco" (build_nam.OPTIONS)
    irs: list = field(default_factory=list)                     # [path of a .wav]
    names: list = field(default_factory=list)                   # [[3 display lines]], one per IR
    # G5 only: the effect the NAM replaces, the capture's name on its art, and CabIR (the CabIR page's
    # IRs, up to CABIR_WITH_NAM) in another effect of the same image. The app keeps CabIR in the Bomber (its
    # audio code lives there; elsewhere the Bomber would turn "Vazio" too) and, with CabIR, the NAM in Z-Organ
    # or MonoSynth; generate_nam still takes any of the three
    host: int = 9
    label: str = ""
    with_cabir: bool = False
    cabir_host: int = 9

    def __post_init__(self):
        self.sync_names()

    def sync_names(self):
        """One valid 3-line name per IR: kept if given, else suggested from the file name."""
        names = list(self.names or [])[:len(self.irs)]
        names += [None] * (len(self.irs) - len(names))
        self.names = [fit_lines(n) if n and any(str(x).strip() for x in n) else suggested_name(p)
                      for n, p in zip(names, self.irs)]

    def to_json(self):
        return dict(format=NAM_FORMAT, capture=self.capture, option=self.option, irs=list(self.irs),
                    names=[list(n) for n in self.names], host=self.host, label=self.label,
                    with_cabir=self.with_cabir, cabir_host=self.cabir_host)

    @classmethod
    def from_json(cls, d):
        if d.get("format") != NAM_FORMAT:
            raise ValueError(t("arquivo de projeto desconhecido"))
        host = d.get("host", 9) if d.get("host", 9) in (9, 2, 11) else 9
        with_cabir = bool(d.get("with_cabir", False))
        if with_cabir and host == 9:             # saved before CabIR was kept in the Bomber (2.8)
            host = d.get("cabir_host") if d.get("cabir_host") in (2, 11) else 2
        return cls(capture=d.get("capture", ""), option=d.get("option", "full"), irs=list(d.get("irs", [])),
                   names=list(d.get("names", [])), host=host, label=clean_label(d.get("label", "")),
                   with_cabir=with_cabir, cabir_host=9)

    def save(self, path):
        Path(path).write_text(json.dumps(self.to_json(), indent=1, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path):
        return cls.from_json(json.loads(Path(path).read_text(encoding="utf-8")))


CABIR_WITH_NAM = 4                     # CabIR's IRs beside the NAM on the G5 (g5/cabir_model_g5_dual.json)
LABEL_MAX = 11                         # characters of the capture's name on the NAM's art (g3/cabir/make_art.py)
LABEL_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -.+/'")


def clean_label(text):
    """The capture's name as the art can show it: upper case, only LABEL_CHARS, up to LABEL_MAX."""
    text = "".join(c for c in str(text or "").upper() if c in LABEL_CHARS)
    return " ".join(text.split())[:LABEL_MAX].strip(" -.+/")


def suggested_label(path, meta=None):
    """A name for the NAM's art from the capture: its gear model, else the file name."""
    meta = meta or {}
    return clean_label(meta.get("gear_model") or meta.get("name") or Path(path).stem)


def nam_art_fits(fw, label, host):
    """Whether the NAM's art with this name fits in place of the host's art (Bomber has the least room)."""
    _nam_g5()                                                    # puts g5/ on the path
    import g5_image                                              # noqa: E402  (also puts g3/cabir/)
    from make_art import custom_art                              # noqa: E402
    art = custom_art(fw.mem, "NAM", ("IN", "MIX", "LVL"), fw.pedal.zorgan_art, label or None)[0]
    addr = struct.unpack_from("<I", fw.mem.raw(g5_image.HOSTS[host][2], 24), 20)[0]
    return len(art) <= g5_image.art_room(fw.mem, addr)


def nam_cost(option):
    """The NAM's declared DSP cost for an option (182 full, 148 eco)."""
    import build_nam as bn
    return round(bn.ADMISSION - bn.OPTIONS[option]["room"], 2)


def _nam_g5():
    if str(ROOT / "g5") not in sys.path:
        sys.path.insert(0, str(ROOT / "g5"))
    import nam_g5
    return nam_g5


def nam_max_irs(pedal_id):
    """Cabinets a NAM image takes on that pedal."""
    if pedal_id == "g5":
        return _nam_g5().CAB_MAX_IRS
    import build_nam as bn
    return bn.CAB_MAX_IRS


def nam_options(pedal_id):
    """The NAM options on that pedal: the G5 plays the full rate, so only "full"."""
    return ("full",) if pedal_id == "g5" else ("full", "eco")


def nam_ir_fit(path, pool=None, progress=None, cache_dir=None):
    """A cabinet IR fitted for NAM + IR (build_nam.fit_ir), kept on disk by the IR's bytes."""
    import hashlib
    import build_nam as bn
    cached = None
    if cache_dir is not None:
        h = hashlib.sha256(Path(path).read_bytes())
        h.update(f"|nam|{NAM_FIT_VERSION}".encode())
        cached = Path(cache_dir) / f"nam_{h.hexdigest()[:32]}.json"
        try:
            fit = json.loads(cached.read_text(encoding="utf-8"))
            return dict(fit, name=Path(path).name, cached=True)
        except (OSError, ValueError):
            pass
    fit = bn.fit_ir(path, pool=pool, progress=progress)
    if cached is not None:
        try:
            cached.parent.mkdir(parents=True, exist_ok=True)
            tmp = cached.with_suffix(".tmp")
            tmp.write_text(json.dumps(fit), encoding="utf-8")
            tmp.replace(cached)
        except OSError:
            pass
    return fit


def nam_space(n_irs):
    """Bytes of the new section a NAM image takes (the art goes after the weights when it fits)."""
    import build_nam as bn
    tpl = json.loads(bn.template_path("full", bool(n_irs)).read_text(encoding="utf-8"))
    return dict(total=len(tpl["section"]) // 2, limit=bn.SEC_SIZE)


def generate_nam(fw, nam, output, pool=None, cache_dir=None, log=print, cabir_irs=None, boost=False, tuner=False,
                 rhythm=False, disabled=()):
    """Generates <output>/bin_resource_mod.bin with the NAM capture in place of the Bomber (G3 2.10),
    from the shipped template: no compiler. On the G5 the NAM goes in nam.host and, with
    nam.with_cabir, CabIR (cabir_irs: [IR], up to CABIR_WITH_NAM) in nam.cabir_host.
    boost: G3 with the unlocked processing (372 MHz). Returns (path of the .bin, info)."""
    import build_nam as bn
    if fw.pedal.id not in ("g3", "g5"):
        raise ValueError(t("o NAM ainda não existe na {pedal}", pedal=fw.pedal.name))
    output = Path(output).resolve()
    if inside_app(output):
        raise ValueError(t("escolha uma pasta de saida fora da pasta do projeto PedalForge"))
    if nam.option not in nam_options(fw.pedal.id):
        raise ValueError(f"option {nam.option!r}")
    nam.sync_names()
    if len(nam.irs) > nam_max_irs(fw.pedal.id):
        raise ValueError(t("no maximo {n} IRs no NAM", n=nam_max_irs(fw.pedal.id)))
    weights, meta = bn.read_capture(nam.capture)
    log(t("captura: {filename} ({gear})", filename=Path(nam.capture).name,
          gear=" ".join(x for x in (meta.get("gear_make"), meta.get("gear_model")) if x) or "A2 Lite"))
    irs = []
    for k, path in enumerate(nam.irs):
        fit = dict(nam_ir_fit(path, pool=pool, cache_dir=cache_dir), lines=nam.names[k])
        irs.append(fit)
        log(t("IR {k}: {filename}, erro RMS {rms} dB", k=k + 1, filename=Path(path).name, rms=fit["rms"]))
    cost = nam_cost(nam.option)
    if fw.pedal.id == "g5":                  # g5_image.py writes the entry, UI and art from the section
        g5 = _nam_g5()
        tpl = json.loads(g5.template_path("full").read_text(encoding="utf-8"))
        sec, sym, info = g5.assemble(tpl, weights, irs)
        cost = g5.COST
        log(t("secao nova: {n} de {size} B ({free} B livres)", n=len(sec), size=g5.SEC_MAX, free=g5.SEC_MAX - len(sec)))
        tmp = Path(tempfile.mkdtemp(prefix="pedalforge_nam_"))
        (tmp / "section.bin").write_bytes(sec)
        label = clean_label(nam.label)
        (tmp / "nam.json").write_text(json.dumps(dict(section="section.bin", sym=sym, n_irs=len(irs), cost=cost,
                                                       name="NAM", label=label or None)), encoding="utf-8")
        args = ["--nam-built", str(tmp / "nam.json"), "--nam-host", str(nam.host), "--empty-name", empty_names()[0]]
        if nam.with_cabir:
            cab = list(cabir_irs or [])
            if not cab:
                raise ValueError(t("o CabIR junto com o NAM precisa de IRs (página CabIR)"))
            if len(cab) > CABIR_WITH_NAM:
                raise ValueError(t("no maximo {n} IRs no CabIR junto com o NAM", n=CABIR_WITH_NAM))
            if nam.cabir_host == nam.host:
                raise ValueError(t("o NAM e o CabIR precisam ficar no lugar de efeitos diferentes"))
            for k, ir in enumerate(cab):
                ir.validate()
                log(t("CabIR IR {k}: {filename}", k=k, filename=ir.file_name()))
            Project(irs=cab).save(tmp / "cabir_irs.json")
            args += ["--cabir", str(tmp / "cabir_irs.json"), "--cabir-host", str(nam.cabir_host)]
        _run_builder(fw, output, args, log)
        nam.save(output / "nam_project.json")
        return output / "bin_resource_mod.bin", dict(info, cost=cost, option=nam.option,
                                                     irs=[i["name"] for i in irs], meta=meta)
    tpl = json.loads(bn.template_path(nam.option, bool(irs)).read_text(encoding="utf-8"))
    alts, sec, info = bn.assemble(tpl, weights, irs, fw.mem, cost=cost, empty=empty_names())
    log(t("secao nova: {n} de {size} B ({free} B livres)", n=len(sec), size=bn.SEC_SIZE, free=bn.SEC_SIZE - len(sec)))
    tmp = Path(tempfile.mkdtemp(prefix="pedalforge_nam_"))
    (tmp / "nam.json").write_text(json.dumps(alts, indent=1), encoding="utf-8")
    (tmp / "section.bin").write_bytes(sec)
    args = ["--changes", str(tmp / "nam.json"), "--new-section", f"{bn.SEC_LO:X}={tmp / 'section.bin'}"]
    freed = 0
    if disabled:
        dis_args, freed = _disable_args(fw, disabled, tmp, log, disable_taken("g3", nam=True))
        args += dis_args
    if boost or tuner or rhythm:
        args = _g3_extra_args(fw, bn.SEC_SIZE + freed - len(sec), tmp, log, boost=boost, tuner=tuner, nam_alts=alts,
                              rhythm=rhythm) + args
    _run_builder(fw, output, args, log)
    nam.save(output / "nam_project.json")
    return output / "bin_resource_mod.bin", dict(info, cost=cost, option=nam.option, irs=[i["name"] for i in irs],
                                                 meta=meta)


# ---------------------------------------------------------------- Zoom Edit&Share
EDITSHARE_DIR = "Edit&Share"                # inside the output folder


def editshare_files(pedal, project, output, log=print, resources=None):
    """CabIR files for Zoom Edit&Share (IR knob with this bank's names) in <output>/Edit&Share.
    Never stops the .bin: if Edit&Share is missing or something fails, it only logs."""
    import make_cabir_zrc as es
    if pedal.id not in es.MODELS:
        log(t("Edit&Share: ainda não disponível para a {pedal}", pedal=pedal.name))
        return None
    try:
        resources = es.find_resources(resources)
        if not resources:
            log(t("Edit&Share não encontrado: se ele estiver instalado, use 'Instalar no Edit&Share...' "
                  "para localizar a pasta"))
            return None
        out = Path(output) / EDITSHARE_DIR
        es.build(pedal.id, es.names_from_lines([ir.lines for ir in project.irs]), out, resources)
        if es.is_installed(pedal.id, out, resources):
            log(t("Edit&Share: já está com este banco de IRs"))
        else:
            log(t("Edit&Share: arquivos gerados; use 'Instalar no Edit&Share...' para ele mostrar estes IRs"))
        return out
    except Exception as e:                                       # noqa: BLE001
        log(t("Edit&Share: arquivos não gerados ({error})", error=e))
        return None


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    project = Project.load(sys.argv[1])
    fw = Firmware(sys.argv[2])
    print("->", generate(fw, project, sys.argv[3]))


if __name__ == "__main__":
    main()
