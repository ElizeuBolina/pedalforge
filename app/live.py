"""Live connection to the pedal in editor mode. One thread owns the MIDI port: it sends what
the window queues (knob moves are merged so only the latest value of each knob goes out) and
turns what the pedal sends into Qt signals."""
import ctypes
import queue
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .i18n import t
from . import device, patch  # noqa: F401  (device puts loader/ on sys.path)

import zoom_usb                                               # noqa: E402

PATCH_LOAD = 2.0                  # PROTOCOL.md 2.4: a dump 0.6 s after a Program Change still had the old patch
EFFECT_SETTLE = 0.08              # after an effect type change, before its knobs
SEND_GAP = 0.012                  # between messages, so a fast knob turn does not flood the pedal


class SwapError(Exception):
    pass


if sys.platform == "win32":
    class LivePort(zoom_usb.MidiPort):
        """zoom_usb.MidiPort that also receives and sends short messages (Program Change)."""

        def _on_in(self, h, msg, inst, p1, p2):
            if msg == 0x3C4:                                       # MIM_LONGDATA
                self.q.put(p1)
            elif msg == 0x3C3:                                     # MIM_DATA
                st = p1 & 0xFF
                n = 2 if st & 0xF0 in (0xC0, 0xD0) else 1 if st >= 0xF8 else 3
                self.q.put(("short", bytes((p1 >> (8 * i)) & 0xFF for i in range(n))))

        def recv(self, timeout):
            end = time.monotonic() + timeout
            while True:
                try:
                    item = self.q.get(timeout=max(0.0, end - time.monotonic()))
                except queue.Empty:
                    return None
                if isinstance(item, tuple):
                    return item[1]
                for b, h in self.bufs:
                    if ctypes.addressof(h) == item:
                        data = b.raw[:h.dwBytesRecorded]
                        self.winmm.midiInUnprepareHeader(self.hin, ctypes.byref(h), ctypes.sizeof(h))
                        if self.hin:
                            self._add(h)
                        if data:
                            return data

        def short(self, *data):
            zoom_usb._check(self.winmm.midiOutShortMsg(self.hout, sum(b << (8 * i) for i, b in enumerate(data))),
                            "midiOutShortMsg")

else:
    class LivePort(zoom_usb.MidiPort):
        """zoom_usb.MidiPort (python-rtmidi) that also receives short messages (Program Change);
        short() comes from the base class."""

        RECEIVE_SHORT = True


class Live(QObject):
    connected = Signal(object)            # device.Found
    disconnected = Signal(str)            # reason ("" when asked)
    patch_loaded = Signal(int, object)    # patch number (or -1 if unknown), patch.Patch
    param_changed = Signal(int, int, int)  # slot, param, value: changed on the pedal
    program_changed = Signal(int)          # patch selected on the pedal
    stored = Signal(int)
    busy = Signal(str)                     # a long job's progress ("" when it ends)
    patches_swapped = Signal(int, int, str, str)   # a, b, name now in a, name now in b
    patches_moved = Signal(int, int, int, int, list)  # from, to, first, last, names now in first..last
    patch_copied = Signal(int, int, str)            # from, onto, name
    failed = Signal(str)
    patch_named = Signal(int, str)         # read_all: patch n is called name
    read_all_done = Signal(object, bool)   # backup file (Path) or None, cancelled
    written = Signal(int, object)          # write_patches: how many, backup file of the whole memory

    def __init__(self, parent=None):
        super().__init__(parent)
        self.thread = None
        self.stop_flag = False
        self.out = queue.Queue()
        self.knobs = {}                    # (slot, param) -> latest value waiting to go out
        self.lock = threading.Lock()
        self.found = None
        self.program = -1
        self.cancel_read = False
        self.connect_backup = None         # folder: on connecting, a G5's patches are saved there too
        self.auto_backup = None            # the file of that backup, once written

    @property
    def is_connected(self):
        return self.thread is not None and self.thread.is_alive() and self.found is not None

    # ---------------------------------------------------------------- window side
    def connect(self):
        if self.thread is not None and self.thread.is_alive():
            return
        self.stop_flag = False
        self.found = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def disconnect(self, wait=True):
        """Editor mode off and port closed (changes not stored are dropped by the pedal)."""
        self.stop_flag = True
        if wait and self.thread is not None:
            self.thread.join(3)

    def set_param(self, slot, p, value):
        with self.lock:
            self.knobs[(slot, p)] = value

    def send_sequence(self, params):
        """[(slot, param, value)] sent in this order (moving effects between slots)."""
        self.out.put(("sequence", list(params)))

    def send_patch(self, p):
        """Replaces the patch being edited with p (slots, level, name); nothing is stored."""
        self.out.put(("load", p))

    def swap_patches(self, a, b, backup_dir):
        """Patches a and b change places in the pedal's memory (stores twice; backups first)."""
        self.out.put(("swap", (a, b, backup_dir)))

    def move_patch(self, a, to, backup_dir):
        """Patch a goes to number `to`; the ones in between shift by one (backup first)."""
        self.out.put(("move", (a, to, backup_dir)))

    def replace_patch(self, n, p, backup_dir, why):
        """Patch n becomes p (n is backed up first); why goes into the backup's name."""
        self.out.put(("replace", (n, p, backup_dir, why)))

    def copy_patch(self, a, b, backup_dir):
        """Patch b becomes a copy of patch a (b is backed up first)."""
        self.out.put(("copy", (a, b, backup_dir)))

    @property
    def spec(self):
        """The connected pedal's layout (patch.G3 / patch.G5)."""
        return patch.spec_of(getattr(self, "model", None))

    def read_all(self, backup_dir, count=None):
        """Reads every patch (names for the list) and saves them all to one .syx backup."""
        self.cancel_read = False
        self.out.put(("read_all", (backup_dir, count or self.spec.patches)))

    def write_patches(self, items, backup_dir):
        """[(n, Patch)] written straight to memory (08). The whole memory is backed up first."""
        self.out.put(("write", (items, backup_dir)))

    def put_memory(self, n, p):
        """Makes stored patch n equal to p (08, only if it differs). Used after leaving an edited
        patch: the pedal's own AUTO SAVE may have stored the changes, or not."""
        self.out.put(("putmem", (n, p)))

    def select_patch(self, n):
        self.out.put(("program", n))

    def reload(self):
        self.out.put(("dump", None))

    def store(self, n):
        self.out.put(("store", n))

    # ---------------------------------------------------------------- port thread
    def _run(self):
        try:
            port = LivePort(getattr(self, "port_name", "ZOOM"))
        except zoom_usb.FlashError as e:
            self.disconnected.emit(str(e))
            return
        reason = ""
        try:
            found = self._identify(port)
            if found is None:
                reason = t("A pedaleira não respondeu. Feche o Edit&Share e tente de novo.", "The pedal did not answer. Close Edit&Share and try again.")
                return
            if found.update_mode:
                reason = t("A pedaleira está no modo de atualização. Desligue e ligue para usar o editor.", "The pedal is in update mode. Turn it off and on to use the editor.")
                self.found = found
                self.connected.emit(found)
                return
            self.found = found
            self.model = found.model
            port.send(patch.editor_mode(self.model, True))
            self.connected.emit(found)
            self._dump(port)
            self.auto_backup = None
            keep = None                                     # G5 (editor in test): every connection keeps a copy
            if self.spec is patch.G5 and self.connect_backup is not None:
                keep = Path(self.connect_backup) / f"{time.strftime('%Y%m%d-%H%M%S')}_G5_ao_conectar.syx"
            self._read_all(port, keep, self.spec.patches, auto=keep is not None)  # names, and which patch is open
            while not self.stop_flag:
                self._pump(port)
                m = port.recv(0.02)
                while m is not None:
                    self._incoming(port, m)
                    m = port.recv(0)
            with self.lock:                                     # knob moves still waiting go out first
                knobs, self.knobs = self.knobs, {}
            for (slot, p), value in knobs.items():
                self._send_param(port, slot, p, value)
            while True:                                         # then what the window queued on closing
                try:
                    kind, arg = self.out.get_nowait()
                except queue.Empty:
                    break
                if kind == "putmem":
                    self._put_memory(port, *arg)
                elif kind == "load":
                    port.send(arg.to_message(self.model))
                    time.sleep(0.3)
        except Exception as e:                                 # noqa: BLE001 (cable pulled, etc.)
            reason = t(f"A conexão com a pedaleira caiu: {e}", f"The connection to the pedal dropped: {e}")
        finally:
            try:
                if self.found is not None and not self.found.update_mode:
                    port.send(patch.editor_mode(self.found.model, False))
            except Exception:                                   # noqa: BLE001
                pass
            port.close()
            self.found = None
            self.disconnected.emit(reason)

    def _send_param(self, port, slot, p, value, gap=SEND_GAP):
        """One 31 message, unless it is one that freezes the pedal (patch.param_allowed): those are dropped."""
        if not patch.param_allowed(self.model, slot, p):
            return
        port.send(patch.param(self.model, slot, p, value))
        time.sleep(gap)

    def _identify(self, port):
        for _ in range(4):
            port.send(bytes([0xF0, 0x7E, 0x7F, 0x06, 0x01, 0xF7]))
            end = time.monotonic() + 1.0
            while (left := end - time.monotonic()) > 0:
                m = port.recv(left)
                if m and len(m) >= 7 and m[1] == 0x7E and m[3:6] == b"\x06\x02\x52":
                    version = bytes(m[10:14]).decode("ascii", "replace") if len(m) >= 15 else "?"
                    return device.Found(port.name, m[6], version, device.PEDAL_OF_MODEL.get(m[6]))
        return None

    def _pump(self, port):
        with self.lock:
            knobs, self.knobs = self.knobs, {}
        for (slot, p), value in knobs.items():
            self._send_param(port, slot, p, value)
        while True:
            try:
                kind, arg = self.out.get_nowait()
            except queue.Empty:
                return
            if kind == "program":
                self._select(port, arg)
                self._dump(port, wait_change=True)
            elif kind == "sequence":
                for slot, p, value in arg:
                    self._send_param(port, slot, p, value, EFFECT_SETTLE if p == 1 else SEND_GAP)
            elif kind == "load":
                port.send(arg.to_message(self.model))
                time.sleep(0.3)
                self._dump(port)
            elif kind == "swap":
                try:
                    self._swap(port, *arg)
                except SwapError as e:
                    self.failed.emit(str(e))
                finally:
                    self.busy.emit("")
            elif kind in ("move", "copy", "replace"):
                try:
                    {"move": self._move, "copy": self._copy, "replace": self._replace}[kind](port, *arg)
                except SwapError as e:
                    self.failed.emit(str(e))
                finally:
                    self.busy.emit("")
            elif kind == "read_all":
                try:
                    self._read_all(port, *arg)
                finally:
                    self.busy.emit("")
            elif kind == "write":
                try:
                    self._write_patches(port, *arg)
                except SwapError as e:
                    self.failed.emit(str(e))
                finally:
                    self.busy.emit("")
            elif kind == "dump":
                self._dump(port)
            elif kind == "putmem":
                self._put_memory(port, *arg)
            elif kind == "store":
                if self.spec is patch.G5:                  # its 32 is not known: the open patch, written with 08
                    m = self._read(port)
                    if m is None or not self._write_mem(port, arg, patch.Patch.from_dump(m)):
                        self.failed.emit(t(f"A pedaleira recusou a gravação do patch {self.lb(arg)}.", f"The pedal refused to write patch {self.lb(arg)}."))
                        continue
                    got = self._read_mem(port, arg)
                    if got is not None and getattr(self, "memory", None) is not None:
                        self.memory[arg] = got[1]
                else:
                    port.send(patch.store(self.model, arg))
                    time.sleep(0.3)
                    m = self._read(port)
                    if m is not None and getattr(self, "memory", None) is not None:
                        self.memory[arg] = patch.Patch.from_dump(m)
                self.stored.emit(arg)

    def _select(self, port, n):
        for msg in patch.select(self.model, n):
            port.short(*msg)
        self.program = n

    def _read_mem(self, port, n):
        """(message, Patch) of patch n as stored in memory (09), or None."""
        port.send(patch.memory_request(self.model, n))
        end = time.monotonic() + 1.0
        while (left := end - time.monotonic()) > 0:
            m = port.recv(left)
            if m is None:
                break
            got = patch.parse_memory(m, self.model)
            if got is not None and got[0] == n:
                return m, got[1]
            if got is None:
                self._incoming(port, m)
        return None

    def _write_mem(self, port, n, p):
        """Writes p to patch n (08) and waits for the pedal's status; True if it answered 0."""
        port.send(patch.memory_write(self.model, n, p))
        end = time.monotonic() + 2.0
        while (left := end - time.monotonic()) > 0:
            m = port.recv(left)
            if m is None:
                break
            if len(m) == 7 and m[:5] == bytes([0xF0, 0x52, 0x00, self.model, 0x00]):
                return m[5] == 0
            self._incoming(port, m)
        return False

    def lb(self, n):
        return patch.label(n, self.found.pedal if self.found else "g3")

    def _put_memory(self, port, n, p):
        got = self._read_mem(port, n)
        if got is None or not got[1].same_content(p):
            if not self._write_mem(port, n, p):
                self.failed.emit(t(f"A pedaleira recusou a gravação do patch {self.lb(n)}.", f"The pedal refused to write patch {self.lb(n)}."))
                return
            got = self._read_mem(port, n)
        if got is not None and getattr(self, "memory", None) is not None:
            self.memory[n] = got[1]
            self.patch_named.emit(n, got[1].name)

    def _swap(self, port, a, b, backup_dir):
        """a <-> b straight in memory: read both (09), back them up, write each to the other's
        number (08) and read them back. The patch on the pedal does not change."""
        step = lambda text: self.busy.emit(t(f"Trocando os patches {self.lb(a)} e {self.lb(b)}: {text}", f"Swapping patches {self.lb(a)} and {self.lb(b)}: {text}"))   # noqa: E731
        step(t("lendo...", "reading..."))
        ra, rb = self._read_mem(port, a), self._read_mem(port, b)
        if ra is None or rb is None:
            raise SwapError(t("A pedaleira não mandou os patches. Nada foi gravado.", "The pedal did not send the patches. Nothing was written."))
        (ma, pa), (mb, pb) = ra, rb
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for n, m in ((a, ma), (b, mb)):
            (backup_dir / f"{stamp}_patch{self.lb(n)}.syx").write_bytes(m)
        where = (t(f"Cópias de antes da troca: {backup_dir} ({stamp}_patch{self.lb(a)}.syx e "
                 f"{stamp}_patch{self.lb(b)}.syx).", f"Copies from before the swap: {backup_dir} ({stamp}_patch{self.lb(a)}.syx and {stamp}_patch{self.lb(b)}.syx)."))
        step(t("gravando...", "writing..."))
        if not self._write_mem(port, b, pa) or not self._write_mem(port, a, pb):
            raise SwapError(t("A pedaleira recusou a gravação. ", "The pedal refused the write. ") + where)
        step("conferindo...")
        for n, want in ((b, pa), (a, pb)):
            got = self._read_mem(port, n)
            if got is None or not got[1].same_content(want):
                raise SwapError(t(f"O patch {self.lb(n)} não ficou como deveria. ", f"Patch {self.lb(n)} did not end up as it should. ") + where)
        if getattr(self, "memory", None) is not None:
            self.memory[a], self.memory[b] = pb, pa
        self.patches_swapped.emit(a, b, pb.name, pa.name)
        if self.program in (a, b):                       # the open patch moved: follow it
            self._follow(port, pb if self.program == a else pa, b if self.program == a else a)

    def _follow(self, port, now_here, new_n):
        """The open patch got number new_n, and its old number holds now_here. The pedal's AUTO SAVE
        stores the patch being edited on a Program Change, into the OLD number: so that number's new
        contents are loaded first (stored again unchanged), then the patch is selected at its new number."""
        port.send(now_here.to_message(self.model))
        time.sleep(0.3)
        self._select(port, new_n)
        self._dump(port, wait_change=True)

    def _backup(self, backup_dir, name, raws):
        backup_dir.mkdir(parents=True, exist_ok=True)
        path = backup_dir / f"{time.strftime('%Y%m%d-%H%M%S')}_{name}.syx"
        path.write_bytes(b"".join(raws))
        return path

    def _move(self, port, a, to, backup_dir):
        """a -> to straight in memory: the patches from a to `to` are read (09), backed up in one file
        (restorable with "Restaurar backup"), written in their new order (08) and read back."""
        lo, hi = min(a, to), max(a, to)
        say = lambda text: self.busy.emit(t(f"Movendo o patch {self.lb(a)} para {self.lb(to)}: {text}", f"Moving patch {self.lb(a)} to {self.lb(to)}: {text}"))  # noqa: E731
        say(t("lendo...", "reading..."))
        got = {}
        for n in range(lo, hi + 1):
            r = self._read_mem(port, n)
            if r is None:
                raise SwapError(t(f"A pedaleira não mandou o patch {self.lb(n)}. Nada foi gravado.", f"The pedal did not send patch {self.lb(n)}. Nothing was written."))
            got[n] = r
        path = self._backup(backup_dir, f"antes_de_mover_{self.lb(a)}_para_{self.lb(to)}",
                            [got[n][0] for n in range(lo, hi + 1)])
        order = [got[n][1] for n in range(lo, hi + 1)]
        order.insert(to - lo, order.pop(a - lo))
        where = t(f"Backup de antes: {path}", f"Backup from before: {path}")
        for k, n in enumerate(range(lo, hi + 1)):
            say(t(f"gravando {k + 1} de {hi - lo + 1}...", f"writing {k + 1} of {hi - lo + 1}..."))
            if not self._write_mem(port, n, order[k]):
                raise SwapError(t(f"A pedaleira recusou o patch {self.lb(n)}. ", f"The pedal refused patch {self.lb(n)}. ") + where)
        say("conferindo...")
        for k, n in enumerate(range(lo, hi + 1)):
            r = self._read_mem(port, n)
            if r is None or not r[1].same_content(order[k]):
                raise SwapError(t(f"O patch {self.lb(n)} não ficou como deveria. ", f"Patch {self.lb(n)} did not end up as it should. ") + where)
            if getattr(self, "memory", None) is not None:
                self.memory[n] = r[1]
        self.patches_moved.emit(a, to, lo, hi, [p.name for p in order])
        if lo <= self.program <= hi:                     # the open patch got another number: follow it
            old = self.program
            if old == a:
                new = to
            else:
                new = old - 1 if a < old else old + 1
            self._follow(port, order[old - lo], new)

    def _replace(self, port, n, p, backup_dir, why):
        """n becomes p (08) after n is backed up; read back to check. patch_copied(-1, n, name)."""
        self.busy.emit(f"Gravando o patch {self.lb(n)}...")
        rn = self._read_mem(port, n)
        if rn is None:
            raise SwapError(t("A pedaleira não mandou o patch. Nada foi gravado.", "The pedal did not send the patch. Nothing was written."))
        path = self._backup(backup_dir, f"antes_de_{why}_{self.lb(n)}", [rn[0]])
        if not self._write_mem(port, n, p):
            raise SwapError(t(f"A pedaleira recusou a gravação. Backup de antes: {path}", f"The pedal refused the write. Backup from before: {path}"))
        r = self._read_mem(port, n)
        if r is None or not r[1].same_content(p):
            raise SwapError(t(f"O patch {self.lb(n)} não ficou como deveria. Backup de antes: {path}", f"Patch {self.lb(n)} did not end up as it should. Backup from before: {path}"))
        if getattr(self, "memory", None) is not None:
            self.memory[n] = r[1]
        self.patch_copied.emit(-1, n, r[1].name)
        if self.program == n:                            # the open patch was replaced: show the new one
            port.send(r[1].to_message(self.model))
            time.sleep(0.3)
            self._dump(port)

    def _copy(self, port, a, b, backup_dir):
        """b becomes a copy of a (08), after b (and a) are backed up; read back to check."""
        self.busy.emit(t(f"Copiando o patch {self.lb(a)} para {self.lb(b)}...", f"Copying patch {self.lb(a)} to {self.lb(b)}..."))
        ra, rb = self._read_mem(port, a), self._read_mem(port, b)
        if ra is None or rb is None:
            raise SwapError(t("A pedaleira não mandou os patches. Nada foi gravado.", "The pedal did not send the patches. Nothing was written."))
        path = self._backup(backup_dir, f"antes_de_copiar_{self.lb(a)}_para_{self.lb(b)}", [rb[0], ra[0]])
        if not self._write_mem(port, b, ra[1]):
            raise SwapError(t(f"A pedaleira recusou a gravação. Backup de antes: {path}", f"The pedal refused the write. Backup from before: {path}"))
        r = self._read_mem(port, b)
        if r is None or not r[1].same_content(ra[1]):
            raise SwapError(t(f"O patch {self.lb(b)} não ficou como deveria. Backup de antes: {path}", f"Patch {self.lb(b)} did not end up as it should. Backup from before: {path}"))
        if getattr(self, "memory", None) is not None:
            self.memory[b] = r[1]
        self.patch_copied.emit(a, b, r[1].name)
        if self.program == b:                            # the open patch was replaced: show the copy
            port.send(r[1].to_message(self.model))
            time.sleep(0.3)
            self._dump(port)

    def _write_patches(self, port, items, backup_dir):
        self.busy.emit(t("Guardando um backup de todos os patches antes de gravar...", "Keeping a backup of all patches before writing..."))
        raw = []
        for n in range(self.spec.patches):
            got = self._read_mem(port, n)
            if got is None:
                raise SwapError(t(f"A pedaleira não mandou o patch {self.lb(n)}. Nada foi gravado.", f"The pedal did not send patch {self.lb(n)}. Nothing was written."))
            raw.append(got[0])
        backup_dir.mkdir(parents=True, exist_ok=True)
        path = backup_dir / f"{time.strftime('%Y%m%d-%H%M%S')}_todos_100_patches_antes_de_importar.syx"
        path.write_bytes(b"".join(raw))
        for k, (n, p) in enumerate(items):
            self.busy.emit(t(f"Gravando os patches: {k + 1} de {len(items)}...", f"Writing the patches: {k + 1} of {len(items)}..."))
            if not self._write_mem(port, n, p):
                raise SwapError(t(f"A pedaleira recusou o patch {self.lb(n)}. Backup de antes: {path}", f"The pedal refused patch {self.lb(n)}. Backup from before: {path}"))
            got = self._read_mem(port, n)
            if got is None or not got[1].same_content(p):
                raise SwapError(t(f"O patch {self.lb(n)} não ficou como deveria. Backup de antes: {path}", f"Patch {self.lb(n)} did not end up as it should. Backup from before: {path}"))
            if getattr(self, "memory", None) is not None:
                self.memory[n] = got[1]
            self.patch_named.emit(n, got[1].name)
        self.written.emit(len(items), path)
        if self.program in {n for n, _ in items}:              # the open patch changed: show the new one
            self._select(port, self.program)
            self._dump(port, wait_change=True)

    def _read_all(self, port, backup_dir, count, auto=False):
        """Every patch from memory with the 09 request (about 10 ms each; the pedal stays on the
        patch it is on). backup_dir: a folder (file named by the time) or a .syx path; None: only the
        names (done on every connection)."""
        mems, raw = {}, []
        for n in range(count):
            if self.cancel_read or self.stop_flag:
                break
            port.send(patch.memory_request(self.model, n))
            end = time.monotonic() + 1.0
            while (left := end - time.monotonic()) > 0:
                m = port.recv(left)
                if m is None:
                    break
                got = patch.parse_memory(m, self.model)
                if got is not None and got[0] == n:
                    mems[n] = got[1]
                    raw.append(m)
                    self.patch_named.emit(n, got[1].name)
                    break
                if got is None:
                    self._incoming(port, m)
        self.memory = mems
        path = None
        if backup_dir is not None and raw:                     # a folder, or the .syx file chosen
            if backup_dir.suffix.lower() == ".syx":
                path = backup_dir
            else:
                path = backup_dir / f"{time.strftime('%Y%m%d-%H%M%S')}_todos_{len(raw)}_patches.syx"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"".join(raw))
        if auto:                                               # not asked for: no message box
            self.auto_backup, path = path, None
        self.read_all_done.emit(path, len(mems) < count)
        self._guess_program()

    def _guess_program(self):
        """Which patch is open, when the pedal did not say: the stored patch equal to it."""
        cur = getattr(self, "current", None)
        if self.program >= 0 or cur is None or not getattr(self, "memory", None):
            return
        same = [n for n, p in self.memory.items() if p.same_content(cur)]
        if len(same) == 1:
            self.program = same[0]
            self.patch_loaded.emit(self.program, cur)

    def _read(self, port, wait_change=False, expect=None):
        """The current patch's dump message (handling other messages meanwhile), or None.
        wait_change: just after a Program Change. With `expect` (the stored copy of the patch chosen)
        the pedal is asked every 0.1 s until it has loaded it (usually ~0.3 s); without, a fixed wait."""
        if wait_change:
            end = time.monotonic() + PATCH_LOAD
            if expect is not None:
                time.sleep(0.1)
                while time.monotonic() < end:
                    m = self._ask_dump(port, tries=1, timeout=0.4)
                    if m is not None and patch.Patch.from_dump(m).same_content(expect):
                        return m
                    time.sleep(0.06)
            while time.monotonic() < end:
                m = port.recv(0.05)
                if m is not None and not patch.is_dump(m, self.model):
                    self._incoming(port, m)
        return self._ask_dump(port)

    def _ask_dump(self, port, tries=5, timeout=1.0):
        for _ in range(tries):
            port.send(patch.request_dump(self.model))
            end = time.monotonic() + timeout
            while (left := end - time.monotonic()) > 0:
                m = port.recv(left)
                if m is None:
                    break
                if patch.is_dump(m, self.model):
                    return m
                self._incoming(port, m)
        return None

    def _dump(self, port, wait_change=False):
        """Reads the current patch and sends patch_loaded (after a patch change, waits for it to load)."""
        expect = (getattr(self, "memory", None) or {}).get(self.program) if wait_change else None
        m = self._read(port, wait_change, expect)
        if m is not None:
            self.current = patch.Patch.from_dump(m)
            self.patch_loaded.emit(self.program, self.current)

    def _incoming(self, port, m):
        if len(m) == 3 and m[0] & 0xF0 == 0xB0 and m[1] in (0x00, 0x20):    # Bank Select MSB / LSB
            hi, lo = getattr(self, "bank_in", (0, 0))
            self.bank_in = (m[2], lo) if m[1] == 0 else (hi, m[2])
            return
        if len(m) == 2 and m[0] & 0xF0 == 0xC0:                # Program Change: patch chosen on the pedal
            hi, lo = getattr(self, "bank_in", (0, 0))
            n = ((hi << 7) | lo) * self.spec.bank + m[1] if self.spec is patch.G5 else m[1]
            self.program = n
            self.program_changed.emit(n)
            self._dump(port, wait_change=True)
            return
        if patch.is_dump(m, self.model):                       # the pedal sends a dump on its own sometimes
            self.patch_loaded.emit(self.program, patch.Patch.from_dump(m))
            return
        pc = patch.parse_param(m, self.model)
        if pc is not None:
            self.param_changed.emit(*pc)
