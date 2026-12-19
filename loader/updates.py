"""updates.py - newer PedalForge releases on GitHub: check, download and install.

check: asks GitHub's public API for the latest published release of REPO (no login,
no data about the user; drafts and pre-releases are not "latest"). newer() never
raises: without internet, with no release yet or with an unexpected answer it
returns None.

install (only in the release .exe, see can_self_update()):
  1. download(): downloads the release's .zip and .sha256, checks the SHA-256 and
     extracts the .zip into a new temporary folder (the "staging" folder); checks that
     it holds a complete program (Loader Zoom.exe + _internal) of the expected version.
  2. start_apply(): starts apply_update.py with the NEW program, from the staging
     folder, and the loader closes. apply_update.py waits for it to close, keeps the
     current folder as "<folder>.old", copies the new version in its place and opens
     it (or puts the old one back and opens it, if the copy fails).
  3. cleanup_after_update(): the new loader, when it opens, deletes the ".old" folder
     and the staging folder.

The command line of step 2 is the contract between two versions (the old one starts
the new one's apply_update.py): keep it compatible.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from version import REPO, VERSION

API = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGE = f"https://github.com/{REPO}/releases/latest"
UA = {"User-Agent": "PedalForge-Loader"}
APP_FOLDER = "Loader Zoom"                 # folder inside the release .zip (2.x keeps the name: 1.x
EXE_NAME = "Loader Zoom.exe"               # loaders update only to a .zip with Loader Zoom\Loader Zoom.exe;
                                           # 2.x also has PedalForge.exe there, the one opened)
UPDATED_ENV = "PEDALFORGE_UPDATED_FROM"    # set by apply_update.py for the new loader


def parse(v):
    """'v1.2.3' / '1.2.3' -> (1, 2, 3); None if it is not a version."""
    m = re.match(r"v?(\d+)\.(\d+)\.(\d+)$", (v or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def latest(timeout=5):
    req = urllib.request.Request(API, headers=dict(UA, Accept="application/vnd.github+json"))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.load(r)
    version = d["tag_name"].lstrip("v")
    assets = {a["name"]: a["browser_download_url"] for a in d.get("assets", [])}
    zname = f"PedalForge-{version}-win64.zip"
    return dict(version=version, url=d.get("html_url") or PAGE, notes=d.get("body") or "",
                zip_url=assets.get(zname), sha_url=assets.get(zname + ".sha256"))


def newer(current=VERSION, timeout=5):
    """The latest release if it is newer than `current`, else None."""
    try:
        info = latest(timeout)
    except Exception:                                            # noqa: BLE001
        return None
    a, b = parse(info["version"]), parse(current)
    return info if a and b and a > b else None


def packaged():
    """True when running from the release .exe (PyInstaller), False from the source code."""
    return bool(getattr(sys, "frozen", False))


def app_dir():
    """The program's folder (the one with Loader Zoom.exe and _internal), in the .exe."""
    return Path(sys.executable).resolve().parent


def writable(folder):
    try:
        probe = Path(folder) / f".pedalforge_write_test_{os.getpid()}"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def can_self_update(info):
    """None if the loader can update itself to `info`, else the reason why not (it then only
    opens the release page)."""
    if sys.platform != "win32":
        return "platform"                   # the release .zip holds the Windows program
    if not packaged():
        return "source"                     # from the source code: git pull / download
    if not info.get("zip_url") or not info.get("sha_url"):
        return "no files"                   # a release without the .zip / .sha256
    folder = app_dir()
    if folder.name != APP_FOLDER and not (folder / EXE_NAME).is_file():
        return "layout"
    if not writable(folder.parent) or not writable(folder):
        return "read-only"                  # e.g. C:\Program Files
    return None


def _get(url, dest, log=print, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done, step = 0, 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if total and done * 10 // total > step:
                step = done * 10 // total
                log(f"{step * 10}%")
    return dest


def download(info, log=print):
    """Downloads, checks and extracts the release. Returns the staging folder: it holds
    '<APP_FOLDER>/<EXE_NAME>'. Raises on any problem (nothing is changed then)."""
    staging = Path(tempfile.mkdtemp(prefix=f"pedalforge_{info['version']}_"))
    try:
        sha_file = _get(info["sha_url"], staging / "release.sha256", log=lambda _: None)
        m = re.match(r"\s*([0-9a-fA-F]{64})\b", sha_file.read_text(encoding="ascii", errors="replace"))
        if not m:
            raise ValueError("the .sha256 file has no SHA-256")
        expected = m.group(1).lower()
        zpath = _get(info["zip_url"], staging / "release.zip", log=log)
        got = hashlib.sha256(zpath.read_bytes()).hexdigest()
        if got != expected:
            raise ValueError(f"the download does not match its SHA-256 ({got[:12]}... != {expected[:12]}...)")
        with zipfile.ZipFile(zpath) as z:
            for n in z.namelist():                              # no absolute paths or ..
                if n.startswith(("/", "\\")) or ".." in Path(n).parts or ":" in n:
                    raise ValueError(f"unexpected path in the .zip: {n}")
            z.extractall(staging / "new")
        zpath.unlink()
        new = staging / "new" / APP_FOLDER
        has_python = any((new / "_internal").glob("python3*.dll"))
        if not (new / EXE_NAME).is_file() or not has_python:
            raise ValueError("the .zip does not hold a complete program")
        ver = (new / "_internal" / "app" / "loader" / "version.py").read_text(encoding="utf-8")
        if f'VERSION = "{info["version"]}"' not in ver:
            raise ValueError("the .zip is not the expected version")
        return staging
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def start_apply(staging, target=None):
    """Starts the new version's apply_update.py (from the staging folder); the caller must
    then close the loader. target: the folder to replace (default: this program's)."""
    target = Path(target) if target else app_dir()
    new = Path(staging) / "new" / APP_FOLDER
    script = new / "_internal" / "app" / "loader" / "apply_update.py"
    if not script.is_file():
        raise FileNotFoundError(script)
    cmd = [str(new / EXE_NAME), str(script), "--pid", str(os.getpid()), "--target", str(target),
           "--staging", str(staging), "--from", VERSION]
    subprocess.Popen(cmd, cwd=str(Path(staging)), close_fds=True,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                     | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))


INSTALLER_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{8AA3E014-1025-4D08-ADCA-5767DA3089FD}_is1"


def sync_installed_version(version=VERSION, key=INSTALLER_KEY):
    """Installed with the setup (release/installer.iss, per user): after the app updated itself, Windows'
    list of installed apps still shows the version the setup put there. Writes the running version and
    returns True when it changed; never raises (no installer, no Windows: nothing to do)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            if winreg.QueryValueEx(k, "DisplayVersion")[0] == version:
                return False
            winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, version)
            winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, f"PedalForge {version}")
            return True
    except (ImportError, OSError):
        return False


def cleanup_after_update():
    """In the new loader, after an update: deletes '<folder>.old' and the staging folder.
    Returns the version it was updated from, or None if this start is not after an update."""
    old_version = os.environ.pop(UPDATED_ENV, None)
    staging = os.environ.pop("PEDALFORGE_UPDATE_STAGING", None)
    if not packaged():
        return None
    sync_installed_version()
    folder = app_dir()
    # "<folder>.old" is also removed on later starts, if a cleanup was cut short
    trash = [d for d in [folder.with_name(folder.name + ".old")] if d.exists()]
    if old_version and staging and Path(staging).name.startswith("pedalforge_"):
        trash.append(Path(staging))
    if not trash:
        return old_version

    def run():                       # apply_update.py (in the staging folder) may still be closing
        import time
        for _ in range(60):
            for d in trash:
                shutil.rmtree(d, ignore_errors=True)
            if not any(d.exists() for d in trash):
                return
            time.sleep(1)
    import threading
    threading.Thread(target=run, daemon=True).start()
    return old_version


if __name__ == "__main__":
    print("this version:", VERSION)
    print("newer release:", newer() or "none")
