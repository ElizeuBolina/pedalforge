#!/usr/bin/env python3
"""
pedal_pkg.py - a pedal as one file (.pfpedal) for PedalForge's library: an effect's C source in the G3's
p24 contract (as g3/sim/pedal_sim.py runs it and the TI compiler builds it), with its screen, a demo and
its credits. Packing it needs the source; importing it only reads it (nothing in it runs on import).

The file is a zip:
    pedal.json     the manifest (MANIFEST_KEYS below)
    src/...        the C sources and headers (the effect's entry in "sources", headers in "includes")
    screen.png     the effect's screen as the pedal shows it (optional)
    demo.wav       the effect on a test signal, rendered by the simulator (optional)
    NOTICE.txt     credits and licence of what is inside (optional)

pedal.json:
    format 1; id (letters, digits, . _ -); name; title (the screen's, up to 66 px); subtitle; category;
    pedal "g3"; firmware "2.10"; entry (the p24 routine); sources [paths under src/]; defines ["NAME=value"];
    knobs [{name, max, default}] (up to 8, raw values as the pedal stores them); sizes {code, const, data}
    (bytes, from the TI build, or null); credits; license;
    info (optional): what the effect is, for the Efeitos page and the editor's tips:
        {"name": full name, "type": amp|drv|dyn|flt|mod|dly|rev|cab, "desc": description,
         "params": {KNOB NAME: what it does}}; each text a string or {"pt": ..., "en": ...}.

The standard ("spec": "pfpedal-1.1", what a curated pedal must have; standard_problems() lists what is missing):
    pedal.json   every key above, plus spec, version (1.2.3), author, created (YYYY-MM-DD); sizes measured
                 (not null); demo; info complete: name, type, desc in pt and en, every knob in pt and en
    src/         every C source and every header they #include "..."
    screen.png, demo.wav, NOTICE.txt (credits and licence) and README.md (made from pedal.json by pack)

Usage:
    python pedal_pkg.py pack FOLDER OUT.pfpedal [--demo] [--screen] [--sizes]   (FOLDER has pedal.json and src/;
        a screen.png / demo.wav already in FOLDER is kept when not rendered again)
    python pedal_pkg.py show FILE.pfpedal
    python pedal_pkg.py check FILE.pfpedal          (what it lacks for the standard; exit 1 if anything)
"""
import argparse
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

FORMAT = 1
SPEC = "pfpedal-1.1"
SUFFIX = ".pfpedal"
MAX_FILE = 8 << 20                 # the whole file
MAX_MEMBER = 4 << 20               # any member, unpacked
MAX_MEMBERS = 200
MAX_KNOBS = 8
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SOURCE_SUFFIXES = (".c", ".h", ".inc")
HERE = Path(__file__).resolve().parent
G3 = HERE.parent / "g3"


class PedalError(ValueError):
    pass


# ---------------------------------------------------------------- reading
def _check_member(name):
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or "\\" in name or ":" in name:
        raise PedalError(f"unsafe path in the file: {name}")
    return p


def validate(m, names):
    """Checks a manifest against the members' names. Returns the manifest, normalised."""
    if not isinstance(m, dict) or m.get("format") != FORMAT:
        raise PedalError("not a PedalForge pedal (format 1)")
    for key in ("id", "name", "title", "entry", "pedal", "sources"):
        if key not in m:
            raise PedalError(f"pedal.json without '{key}'")
    if not ID_RE.match(str(m["id"])):
        raise PedalError(f"invalid id: {m['id']!r}")
    if m["pedal"] != "g3":
        raise PedalError(f"pedal for '{m['pedal']}': this library takes G3 pedals")
    if not re.match(r"^[A-Za-z_]\w*$", str(m["entry"])):
        raise PedalError(f"invalid entry: {m['entry']!r}")
    srcs = m["sources"]
    if not isinstance(srcs, list) or not srcs:
        raise PedalError("pedal.json: 'sources' must list the C files")
    for s in srcs:
        if f"src/{s}" not in names or not str(s).endswith(".c"):
            raise PedalError(f"source not in the file: {s}")
    knobs = m.get("knobs", [])
    if not isinstance(knobs, list) or len(knobs) > MAX_KNOBS:
        raise PedalError(f"up to {MAX_KNOBS} knobs")
    out = []
    for k in knobs:
        name = str(k.get("name", "")).strip()[:12]
        mx = int(k.get("max", 100))
        df = int(k.get("default", 0))
        if not name or not 1 <= mx <= 255 or not 0 <= df <= mx:
            raise PedalError(f"invalid knob: {k}")
        out.append(dict(name=name, max=mx, default=df))
    m = dict(m, knobs=out)
    if "info" in m:
        m["info"] = _info(m["info"], {k["name"] for k in out})
    for d in m.get("defines", []):
        if not re.match(r"^[A-Za-z_]\w*(=[\w.+\-x]*)?$", str(d)):
            raise PedalError(f"invalid define: {d!r}")
    return m


INFO_TYPES = ("amp", "drv", "dyn", "flt", "mod", "dly", "rev", "cab")


def _text(v, limit=2000):
    if isinstance(v, str):
        return v[:limit]
    if isinstance(v, dict):
        out = {k: str(v[k])[:limit] for k in ("pt", "en") if isinstance(v.get(k), str)}
        if out:
            return out
    raise PedalError(f"info: invalid text {v!r}")


def _info(info, knob_names):
    """The manifest's "info", checked: only known keys, texts, the knobs it describes must exist."""
    if not isinstance(info, dict):
        raise PedalError("pedal.json: 'info' must be an object")
    out = {}
    for k in ("name", "desc"):
        if k in info:
            out[k] = _text(info[k], 200 if k == "name" else 2000)
    if "type" in info:
        if info["type"] not in INFO_TYPES:
            raise PedalError(f"info: type must be one of {', '.join(INFO_TYPES)}")
        out["type"] = info["type"]
    params = info.get("params") or {}
    if not isinstance(params, dict):
        raise PedalError("info: 'params' must be an object")
    for k, v in params.items():
        if k not in knob_names:
            raise PedalError(f"info: knob '{k}' is not in 'knobs'")
        out.setdefault("params", {})[k] = _text(v, 500)
    return out


def missing_info(m):
    """What a pedal's "info" lacks for PedalForge to import it (its texts cannot be edited in the app):
    [] when complete, else e.g. ["desc", "knob RATE"]."""
    info = m.get("info") or {}
    out = [k for k in ("name", "type", "desc") if not info.get(k)]
    params = info.get("params") or {}
    out += [f"knob {k['name']}" for k in m.get("knobs", []) if not params.get(k["name"])]
    return out


def _both(v):
    return isinstance(v, dict) and bool(v.get("pt")) and bool(v.get("en"))


def standard_problems(m, files):
    """What a pedal lacks for the standard (SPEC): [] when it follows it."""
    out = []
    if m.get("spec") != SPEC:
        out.append(f'spec "{SPEC}"')
    for k in ("subtitle", "category", "firmware", "credits", "license", "author"):
        if not m.get(k):
            out.append(k)
    if not re.match(r"^\d+\.\d+\.\d+$", str(m.get("version", ""))):
        out.append("version (1.2.3)")
    if not re.match(r"^\d{4}-\d\d-\d\d$", str(m.get("created", ""))):
        out.append("created (YYYY-MM-DD)")
    if "defines" not in m:
        out.append("defines (may be [])")
    sz = m.get("sizes")
    if not isinstance(sz, dict) or any(not isinstance(sz.get(k), int) for k in ("code", "const", "data")):
        out.append("sizes measured with the TI compiler (pack --sizes)")
    if not isinstance(m.get("demo"), dict):
        out.append("demo (pack --demo)")
    out += [f"info {x}" for x in missing_info(m)]
    info = m.get("info") or {}
    if info.get("desc") and not _both(info["desc"]):
        out.append("info desc in pt and en")
    out += [f"info knob {k} in pt and en" for k, v in (info.get("params") or {}).items() if not _both(v)]
    for f in ("screen.png", "demo.wav", "NOTICE.txt", "README.md"):
        if f not in files:
            out.append(f)
    for name, data in files.items():
        if name.startswith("src/") and name.endswith(SOURCE_SUFFIXES):
            for inc in re.findall(rb'#\s*include\s+"([^"]+)"', data):
                if f"src/{inc.decode()}" not in files:
                    out.append(f"src/{inc.decode()} (included by {name})")
    return out


def _t(v, lang):
    return v.get(lang) or "" if isinstance(v, dict) else (v or "")


def readme(m):
    """README.md of a pedal, made from its pedal.json: every field, for people reading the file."""
    info = m.get("info") or {}
    sz = m.get("sizes") or {}
    lines = [f"# {_t(info.get('name'), 'pt') or m['name']}", "",
             f"`{m['id']}` · versão {m.get('version', '?')} · {m.get('author', '?')} · {m.get('created', '?')}", "",
             _t(info.get("desc"), "pt"), "", "## Na pedaleira", "",
             f"- Tela: **{m['title']}** / {m.get('subtitle', '')} · categoria {m.get('category', '')} · tipo "
             f"`{info.get('type', '?')}`",
             f"- Pedaleira {m['pedal'].upper()}, firmware {m.get('firmware', '?')}; rotina `{m['entry']}`",
             f"- Tamanho (TI): código {sz.get('code', '?')} B, constantes {sz.get('const', '?')} B, dados "
             f"{sz.get('data', '?')} B", "", "| Knob | Máx | Padrão | O que faz |", "|---|---|---|---|"]
    for k in m.get("knobs", []):
        lines.append(f"| {k['name']} | {k['max']} | {k['default']} | "
                     f"{_t((info.get('params') or {}).get(k['name']), 'pt')} |")
    lines += ["", "## Código", ""] + [f"- `src/{s}`" for s in m["sources"]]
    if m.get("defines"):
        lines.append("- defines: " + ", ".join(f"`{d}`" for d in m["defines"]))
    lines += ["", "## Créditos e licença", "", str(m.get("credits", "")), "", str(m.get("license", "")), "",
              "---", "", "## English", "", f"**{_t(info.get('name'), 'en') or m['name']}**", "",
              _t(info.get("desc"), "en"), ""]
    for k in m.get("knobs", []):
        lines.append(f"- **{k['name']}**: {_t((info.get('params') or {}).get(k['name']), 'en')}")
    return "\n".join(lines) + "\n"


def read(path):
    """(manifest, {member: bytes}) of a .pfpedal, checked. Raises PedalError."""
    path = Path(path)
    if path.stat().st_size > MAX_FILE:
        raise PedalError("file too large for a pedal")
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise PedalError("not a .pfpedal file (zip)") from None
    with z:
        infos = z.infolist()
        if len(infos) > MAX_MEMBERS:
            raise PedalError("too many files inside")
        files = {}
        for info in infos:
            if info.is_dir():
                continue
            _check_member(info.filename)
            if info.file_size > MAX_MEMBER:
                raise PedalError(f"{info.filename}: too large")
            files[info.filename] = z.read(info)
    if "pedal.json" not in files:
        raise PedalError("pedal.json missing")
    try:
        m = json.loads(files["pedal.json"].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise PedalError(f"pedal.json: {e}") from None
    return validate(m, set(files)), files


# ---------------------------------------------------------------- packing
def _sizes(src_dir, m):
    """(code, const, data) bytes of the TI build, or None without the TI compiler."""
    ti = Path(r"C:\ti\ti-cgt-c6000_8.3.12")
    cl, ofd = ti / "bin" / "cl6x.exe", ti / "bin" / "ofd6x.exe"
    if not cl.exists():
        return None
    out = Path(tempfile.mkdtemp(prefix="pfpedal_ti_"))
    try:
        sizes = dict(code=0, const=0, data=0)
        for s in m["sources"]:
            r = subprocess.run([str(cl), "-mv6740", "--abi=eabi", "-o3", "--opt_for_speed=4", "--mem_model:data=far",
                                "--c99", "-I", str(ti / "include"), "-I", str(src_dir),
                                *[f"-D{d}" for d in m.get("defines", [])], f"--obj_directory={out}", "-c",
                                str(src_dir / s)], capture_output=True, text=True)
            if r.returncode:
                raise PedalError(f"TI build of {s} failed:\n{r.stdout[-1500:]}{r.stderr[-1500:]}")
            obj = out / (Path(s).stem + ".obj")
            for line in subprocess.run([str(ofd), str(obj)], capture_output=True, text=True).stdout.splitlines():
                f = line.split()
                if len(f) >= 6 and f[0].isdigit() and f[1].startswith(".") and f[4].startswith("0x"):
                    size = int(f[4], 16)
                    kind = "code" if f[1].startswith(".text") else "const" if f[1].startswith(".const") else \
                        "data" if f[1].startswith((".far", ".bss", ".neardata", ".fardata")) else None
                    if kind:
                        sizes[kind] += size
            und = [x.split()[-1] for x in subprocess.run([str(ti / "bin" / "nm6x.exe"), "-u", str(obj)],
                                                         capture_output=True, text=True).stdout.splitlines()
                   if " U " in x]
            if und:
                raise PedalError(f"{s} calls what the G3 does not have: {', '.join(und)}")
        return sizes
    finally:
        shutil.rmtree(out, ignore_errors=True)


def pack(folder, out, demo=False, screen=False, sizes=False, updater=None):
    """Packs FOLDER (pedal.json + src/ + optional NOTICE.txt) into OUT.pfpedal. demo/screen render with
    g3/sim/pedal_sim.py (Zig; the updater for the screen), sizes with the TI compiler."""
    folder = Path(folder)
    m = json.loads((folder / "pedal.json").read_text(encoding="utf-8"))
    src = folder / "src"
    members = {f"src/{p.relative_to(src).as_posix()}": p.read_bytes()
               for p in sorted(src.rglob("*")) if p.is_file() and p.suffix in SOURCE_SUFFIXES}
    m.setdefault("format", FORMAT)
    m = validate(m, set(members) | {"pedal.json"})
    work = Path(tempfile.mkdtemp(prefix="pfpedal_"))
    try:
        if sizes:
            m["sizes"] = _sizes(src, m)
        sys.path.insert(0, str(G3 / "sim"))
        import pedal_sim as ps
        if screen:
            labels = tuple(([k["name"].upper() for k in m["knobs"]] + ["", "", ""])[:3])
            ps.screen(m["title"], labels, work / "screen.png", updater, m.get("subtitle"))
            members["screen.png"] = (work / "screen.png").read_bytes()
        if demo:
            import numpy as np
            import soundfile as sf
            exe = ps.build(src / m["sources"][0], m["entry"], m.get("defines", []),
                           [src / s for s in m["sources"][1:]], [src], out_dir=work)
            x = ps.read_input(None, 0.0)
            y, st = ps.run(exe, x, {k: kn["default"] for k, kn in enumerate(m["knobs"])}, [], work)
            if st["not_finite"]:
                raise PedalError("the demo gave NaN/inf: the effect is not ready")
            peak = float(np.max(np.abs(y))) or 1.0
            m["demo"] = dict(peak=round(peak, 4), clipped=st["clipped"])
            buf = io.BytesIO()
            sf.write(buf, np.concatenate([x, y]), ps.FS, format="WAV", subtype="PCM_16")   # dry, then the effect
            members["demo.wav"] = buf.getvalue()
        for keep in ("screen.png", "demo.wav"):
            if keep not in members and (folder / keep).exists():
                members[keep] = (folder / keep).read_bytes()
        if (folder / "NOTICE.txt").exists():
            members["NOTICE.txt"] = (folder / "NOTICE.txt").read_bytes()
        members["README.md"] = readme(m).encode("utf-8")
        members["pedal.json"] = json.dumps(m, indent=1, ensure_ascii=False).encode("utf-8")
        out = Path(out)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for name in sorted(members):
                z.writestr(name, members[name])
        read(out)                                                      # what we wrote reads back
        return out, m
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------- library
def library_dir(base):
    d = Path(base) / "biblioteca"
    d.mkdir(parents=True, exist_ok=True)
    return d


def install(path, base):
    """Copies a checked .pfpedal into the library as <id>.pfpedal. Returns (manifest, dest, replaced)."""
    m, _ = read(path)
    dest = library_dir(base) / f"{m['id']}{SUFFIX}"
    replaced = dest.exists()
    if Path(path).resolve() != dest.resolve():
        shutil.copyfile(path, dest)
    return m, dest, replaced


def listing(base):
    """[(manifest, path)] of the library's pedals; broken files are left out."""
    out = []
    for p in sorted(library_dir(base).glob(f"*{SUFFIX}")):
        try:
            out.append((read(p)[0], p))
        except (PedalError, OSError):
            continue
    return out


def main():
    ap = argparse.ArgumentParser(description="PedalForge pedal files (.pfpedal)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack")
    p.add_argument("folder")
    p.add_argument("out")
    p.add_argument("--demo", action="store_true")
    p.add_argument("--screen", action="store_true")
    p.add_argument("--sizes", action="store_true")
    p.add_argument("--updater")
    s = sub.add_parser("show")
    s.add_argument("file")
    c = sub.add_parser("check")
    c.add_argument("file")
    a = ap.parse_args()
    if a.cmd == "check":
        m, files = read(a.file)
        probs = standard_problems(m, files)
        print(f"{a.file}: " + ("segue o padrão " + SPEC if not probs else "falta: " + "; ".join(probs)))
        sys.exit(1 if probs else 0)
    if a.cmd == "pack":
        out, m = pack(a.folder, a.out, a.demo, a.screen, a.sizes, a.updater)
        print(f"{out}: {m['name']} ({out.stat().st_size} B), sizes {m.get('sizes')}")
    else:
        m, files = read(a.file)
        print(json.dumps(m, indent=1, ensure_ascii=False))
        print("files:", ", ".join(sorted(files)))


if __name__ == "__main__":
    main()
