"""Faux console pour tester sans Switch : même protocole TCP que le sysmodule natif et que sys-botbase.

Mode natif (après `hello`) : accusés « OK » / « ERR », pokeMain avec ttl, restoreAll, filtres embarqués.
Mode sys-botbase (sans `hello`) : aucune réponse aux commandes d'action.
"""
import asyncio
import math
import struct
import time

from .catalog import patch_bytes

MAIN_BASE = 0x8004000000
VY_ADDR = 0x8800123400


class FakeSwitch:
    def __init__(self, catalog, title_id=None, build_id=None, host="127.0.0.1", port=0):
        self.catalog = catalog
        self.title_id = title_id or catalog["game"]["title_id"]
        self.build_id = build_id or catalog["game"]["build_id_prefix"]
        self.host, self.port = host, port
        self.mem = {}                      # adresse absolue -> octet
        self.commands = []                 # historique des commandes reçues
        self.vy = 0.0
        self.simulate_physics = True
        self.ack = False
        self.journal = {}                  # décalage -> (octets d'origine, échéance ou None)
        self.filters = {}                  # id -> dict
        self._server = self._phys = self._house = None
        for e in catalog["effects"]:       # mémoire de code initialisée avec les octets d'origine
            if e["kind"] == "patch":
                for p in e["patches"]:
                    self._write(MAIN_BASE + int(p["offset"], 16), patch_bytes(p["restore"]))
        self._write(VY_ADDR, struct.pack("<f", 0.0))

    def _write(self, addr, data):
        for i, b in enumerate(data):
            self.mem[addr + i] = b

    def _read(self, addr, n):
        return bytes(self.mem.get(addr + i, 0) for i in range(n))

    def main_bytes(self, offset, n=4):
        return self._read(MAIN_BASE + offset, n)

    async def start(self):
        self._server = await asyncio.start_server(self._client, self.host, self.port)
        self.port = self._server.sockets[0].getsockname()[1]
        self._house = asyncio.create_task(self._housekeeping())
        if self.simulate_physics:
            self._phys = asyncio.create_task(self._physics())
        return self.port

    async def stop(self):
        for t in (self._phys, self._house):
            if t:
                t.cancel()
        if self._server:
            self._server.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), 1)
            except asyncio.TimeoutError:
                pass

    async def _physics(self):
        """Link saute toutes les 3 s : vy monte, puis retombe sous l'effet d'une gravité simple."""
        dt, ticks = 1 / 30, 0
        while True:
            await asyncio.sleep(dt)
            ticks += 1
            vy = struct.unpack("<f", self._read(VY_ADDR, 4))[0]
            if ticks % 90 == 0:
                vy = 6.0
            elif vy != 0.0 or ticks % 90 < 60:
                vy = max(vy - 9.8 * dt * 2, -25.0)
                if ticks % 90 > 60 and vy < 0:
                    vy = 0.0 if ticks % 90 > 75 else vy
            self._write(VY_ADDR, struct.pack("<f", vy))

    async def _housekeeping(self):
        """Ce que fait le sysmodule seul : expiration des patchs (ttl) et filtres embarqués."""
        while True:
            await asyncio.sleep(0.05)
            now = time.monotonic()
            for off in [o for o, (_, dl) in self.journal.items() if dl and now >= dl]:
                self._write(MAIN_BASE + off, self.journal.pop(off)[0])
            for fid in list(self.filters):
                f = self.filters[fid]
                if now >= f["deadline"]:
                    del self.filters[fid]
                elif now >= f["next"]:
                    f["next"] = now + 1 / f["hz"]
                    v = struct.unpack("<f", self._read(VY_ADDR, 4))[0]
                    if math.isfinite(v) and abs(v) <= 200:
                        nv = max(f["min"], min(f["max"], v * (f["spos"] if v > 0 else f["sneg"])))
                        if abs(nv - v) > 1e-3:
                            self._write(VY_ADDR, struct.pack("<f", nv))

    async def _client(self, reader, writer):
        self.ack = False
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                reply = self.handle(line.decode().strip())
                if reply is not None:
                    writer.write((reply + "\n").encode())
                    await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            writer.close()

    def handle(self, line):
        self.commands.append(line)
        parts = line.split()
        if not parts:
            return None
        cmd, args = parts[0], parts[1:]

        def ok(payload=""):
            return (("OK " + payload) if payload else "OK") if self.ack else None

        if cmd == "hello":
            self.ack = True
            return "totk-cc fake proto=2"
        if cmd == "getTitleID":
            return self.title_id
        if cmd == "getBuildID":
            return self.build_id
        if cmd == "getMainNsoBase":
            return f"{MAIN_BASE:X}"
        if cmd == "getVersion":
            return "totk-cc fake"
        if cmd == "getStatus":
            return f"attached=1 pid=1 title={self.title_id} build={self.build_id} journal={len(self.journal)} filters={len(self.filters)}"
        if cmd == "peekMain":
            return self._read(MAIN_BASE + int(args[0], 16), int(args[1])).hex().upper()
        if cmd == "peekAbsolute":
            return self._read(int(args[0], 16), int(args[1])).hex().upper()
        if cmd == "pointerAll":
            return f"{VY_ADDR:X}"
        if cmd == "pokeMain":
            off, data = int(args[0], 16), bytes.fromhex(args[1][2:])
            ttl = int(args[2]) / 1000 if len(args) > 2 else None
            orig = self.journal[off][0] if off in self.journal else self._read(MAIN_BASE + off, len(data))
            self._write(MAIN_BASE + off, data)
            if data == orig:
                self.journal.pop(off, None)
            else:
                old = self.journal.get(off)
                self.journal[off] = (orig, time.monotonic() + ttl if ttl else (old[1] if old else None))
            return ok()
        if cmd == "pokeAbsolute":
            self._write(int(args[0], 16), bytes.fromhex(args[1][2:]))
            return ok()
        if cmd == "restoreAll":
            n = len(self.journal)
            for off, (orig, _) in list(self.journal.items())[::-1]:
                self._write(MAIN_BASE + off, orig)
            self.journal.clear()
            return ok(str(n))
        if cmd == "filterStart":
            fid, ttl, hz = int(args[0]), int(args[1]) / 1000, int(args[2])
            self.filters[fid] = {"hz": hz, "min": float(args[3]), "max": float(args[4]), "spos": float(args[5]),
                                 "sneg": float(args[6]), "deadline": time.monotonic() + ttl, "next": 0.0}
            return ok()
        if cmd == "filterStop":
            self.filters.pop(int(args[0]), None)
            return ok()
        if cmd == "filterStopAll":
            self.filters.clear()
            return ok()
        if cmd == "fail":                  # pour tester la remontée des erreurs de la console
            return "ERR refusé par le faux"
        return ok()                        # click, press, setStick, clickSeq, configure... : accusé en mode natif
