"""Liaison avec un émulateur Switch (Yuzu et forks) par son stub GDB : même interface que SwitchLink pour le moteur d'effets.

Ce qui est vérifié à chaque connexion (jamais d'écriture à l'aveugle) :
  * le programme chargé (Program Id de « monitor get info ») ;
  * l'adresse du module « main » ;
  * une empreinte : une dizaine d'instructions du catalogue relues à leur offset (octets d'origine ou déjà patchés).
    Elle remplace le « build id » de la console et refuse toute autre version du jeu que la 1.4.3.
"""
import asyncio
import re
import time

from .catalog import patch_bytes, pointer_chain
from .gdb import GdbClient, GdbError
from .pad import PadError
from .switch import SwitchError

HEX = r"(0x[0-9a-fA-F]+)"
ZERO_ID = "0" * 16


class NoMainModule(SwitchError):
    pass


def parse_info(text):
    """Analyse tolérante de « monitor get info » (le format exact varie d'un fork à l'autre)."""
    info = {"program_id": None, "modules": [], "aslr": None}
    m = re.search(r"Program\s*Id\s*:?\s*(?:0x)?([0-9a-fA-F]{8,16})", text, re.I)
    if m:
        info["program_id"] = int(m.group(1), 16)
    in_modules = False
    for line in text.splitlines():
        if re.match(r"\s*Modules?\b", line, re.I):
            in_modules = True
            continue
        a = re.match(rf"\s*Aslr\s*:?\s*{HEX}\s*-\s*{HEX}", line, re.I)
        if a:
            info["aslr"] = (int(a.group(1), 16), int(a.group(2), 16))
            continue
        m = re.match(rf"\s*{HEX}\s*-\s*{HEX}\s+(.+?)\s*$", line)
        if m and in_modules:
            name = re.split(r"[\\/]", m.group(3))[-1]
            info["modules"].append((int(m.group(1), 16), int(m.group(2), 16), name))
    return info


class EmulatorLink:
    native = False
    mode = "emulator"
    token = ""

    def __init__(self, catalog, host="127.0.0.1", port=6543, pad=None, timeout=3.0, invalidate_code=True, halt_mode="auto",
                 live_timeout=1.0, pad_error="", clock=time.monotonic):
        self.catalog, self.host, self.port, self.timeout = catalog, host, port, timeout
        self.pad, self.pad_error, self.clock = pad, pad_error, clock
        self.invalidate_code, self.halt_mode, self.live_timeout = invalidate_code, halt_mode, live_timeout
        self.halt = halt_mode == "always"
        self.version = ""
        self.gdb = None
        self._reset()
        self._fingerprint = self._make_fingerprint(catalog)
        self._halt_lock = asyncio.Lock()
        self._resumes = []

    def _reset(self):
        self._info, self._info_at, self._base, self._base_checked, self._live_proven = None, 0.0, None, None, False

    @staticmethod
    def _make_fingerprint(catalog, count=12):
        seen, entries = set(), []
        for e in catalog["effects"]:
            if e["kind"] == "patch":
                for p in e["patches"]:
                    off = int(p["offset"], 16)
                    if p["restore"] != "00000000" and off not in seen:          # les caves de code (zéros) ne prouvent rien
                        seen.add(off)
                        entries.append((off, {patch_bytes(p["restore"]), patch_bytes(p["apply"])}))
        step = max(1, len(entries) // count)
        return entries[::step][:count]

    # -- connexion ---------------------------------------------------------------------------
    @property
    def connected(self):
        return self.gdb is not None and self.gdb.connected

    async def connect(self):
        await self.close()
        self.gdb = GdbClient(self.host, self.port, self.timeout)
        self._reset()
        await self.gdb.connect()
        await self.gdb.resume()
        self.version = f"émulateur via stub GDB {self.host}:{self.port}"

    async def close(self):
        if self.gdb is not None:
            await self.gdb.close()
        self.gdb = None

    async def _reconnect(self):
        await self.connect()

    async def _ensure_running(self):
        g = self.gdb
        if g is None or not g.connected:
            raise SwitchError("émulateur non connecté")
        if not g.running:                                                       # arrêt imprévu : exception dans le jeu, point d'arrêt...
            now = self.clock()
            self._resumes = [t for t in self._resumes if now - t < 10]
            if len(self._resumes) >= 3:
                raise GdbError("l'émulation s'arrête en boucle (le jeu a levé une exception ?)")
            self._resumes.append(now)
            await g.resume()

    async def _call(self, fn):
        """Exécute une opération sur le stub : en direct si possible, sinon en arrêtant brièvement l'émulation."""
        await self._ensure_running()
        if self.halt:
            async with self._halt_lock:
                if self.gdb.running:
                    await self.gdb.interrupt()
                try:
                    return await fn(None)
                finally:
                    try:
                        await self.gdb.resume()
                    except SwitchError:
                        pass
        try:
            result = await fn(None if self._live_proven else self.live_timeout)
            self._live_proven = True
            return result
        except GdbError as exc:
            if self._live_proven or self.halt_mode == "never" or "pas de réponse" not in str(exc):
                raise
        self.halt = True                                                        # le stub ne répond pas pendant l'émulation
        await self._reconnect()
        return await self._call(fn)

    async def _read(self, addr, n):
        return await self._call(lambda t: self.gdb.read_memory(addr, n, timeout=t))

    async def _write(self, addr, data):
        return await self._call(lambda t: self.gdb.write_memory(addr, data, timeout=t))

    # -- informations sur le jeu -----------------------------------------------------------------
    async def _info_now(self, max_age=2.0):
        if self._info is not None and self.clock() - self._info_at < max_age:
            return self._info
        text = await self._call(lambda t: self.gdb.monitor("get info", timeout=t))
        self._info, self._info_at = parse_info(text), self.clock()
        return self._info

    async def get_title_id(self):
        pid = (await self._info_now())["program_id"]
        return f"{pid:016X}" if pid else ZERO_ID

    async def _fingerprint_ok(self, base):
        hits = 0
        for off, words in self._fingerprint:
            try:
                if await self._read(base + off, 4) in words:
                    hits += 1
            except GdbError as exc:
                if "refusée" not in str(exc):
                    raise
        return hits >= max(3, int(len(self._fingerprint) * 0.8))

    async def get_main_base(self):
        info = await self._info_now()
        candidates = [b for b, _, name in info["modules"] if name.lower() == "main"]
        if self._base and self._base_checked == self._base and (not candidates or candidates[0] == self._base):
            return self._base
        if candidates:
            if await self._fingerprint_ok(candidates[0]):
                self._base = self._base_checked = candidates[0]
                return self._base
        elif info["program_id"]:                                                # format de « get info » inconnu : recherche par empreinte
            start = min((b for b, _, _ in info["modules"]), default=(info["aslr"][0] if info["aslr"] else 0x80000000))
            first_off, first_words = self._fingerprint[0]
            for k in range(0, 0x800):
                base = start + k * 0x1000
                try:
                    if await self._read(base + first_off, 4) in first_words and await self._fingerprint_ok(base):
                        self._base = self._base_checked = base
                        return base
                except GdbError as exc:
                    if "refusée" not in str(exc):
                        raise
        self._base = None
        raise NoMainModule("module principal introuvable ou version du jeu différente de la 1.4.3")

    async def get_build_id(self):
        """Empreinte du code reconnue = build id attendu ; sinon zéros (jeu ou version non reconnus)."""
        try:
            await self.get_main_base()
            return self.catalog["game"]["build_id_prefix"]
        except NoMainModule:
            return ZERO_ID

    async def get_version(self):
        return self.version

    async def get_status(self):
        info = await self._info_now()
        return {"attached": "1" if info["program_id"] else "0", "base": f"{self._base or 0:x}"}

    # -- mémoire ---------------------------------------------------------------------------------
    async def peek_main(self, offset, size):
        return await self._read(await self.get_main_base() + offset, size)

    async def poke_main(self, offset, data, ttl_ms=None):
        addr = await self.get_main_base() + offset
        await self._write(addr, data)
        if self.invalidate_code:
            await self._invalidate(addr, len(data))
        if await self._read(addr, len(data)) != data:
            raise SwitchError("l'émulateur n'a pas pris l'écriture en compte")

    async def _invalidate(self, addr, size):
        """Fait vider le cache du recompilateur dynamique : un point d'arrêt posé puis retiré force l'invalidation de la plage."""
        for a in range(addr & ~3, addr + size, 4):
            for packet in (f"Z0,{a:x},4", f"z0,{a:x},4"):
                try:
                    await self._call(lambda t, p=packet: self.gdb.request(p, timeout=t))
                except GdbError:
                    return                                                      # stub sans points d'arrêt : on se contente de l'écriture

    async def pointer_all(self, chain):
        base = await self.get_main_base()
        v = int.from_bytes(await self._read(base + chain[0], 8), "little")
        for off in chain[1:-1]:
            if not 0x10000 <= v < (1 << 40):
                raise SwitchError("pointeur invalide dans la chaîne")
            v = int.from_bytes(await self._read(v + off, 8), "little")
        if not 0x10000 <= v < (1 << 40):
            raise SwitchError("pointeur final invalide")
        return v + chain[-1]

    async def peek_abs(self, addr, size):
        return await self._read(addr, size)

    async def poke_abs(self, addr, data):
        base = self._base
        if base and base <= addr < base + 0x10000000:
            raise SwitchError("le code passe par poke_main (annulable)")
        await self._write(addr, data)

    # -- manette virtuelle -------------------------------------------------------------------------
    def _pad(self):
        if self.pad is None:
            raise PadError(self.pad_error or "manette virtuelle non configurée")
        return self.pad

    async def click_seq(self, sequence):
        self._pad().click_seq(sequence)

    async def click_cancel(self):
        if self.pad is not None:
            self.pad.click_cancel()

    async def stick_neutral(self):
        if self.pad is not None:
            self.pad.click_cancel()

    async def release(self, button):
        self._pad().release(button)

    async def restore_all(self):
        raise SwitchError("restoreAll n'existe qu'avec le sysmodule natif")

    async def filter_start(self, *a, **k):
        raise SwitchError("les filtres embarqués n'existent qu'avec le sysmodule natif")

    async def filter_stop(self, *a, **k):
        raise SwitchError("les filtres embarqués n'existent qu'avec le sysmodule natif")

    async def filter_stop_all(self, *a, **k):
        raise SwitchError("les filtres embarqués n'existent qu'avec le sysmodule natif")
