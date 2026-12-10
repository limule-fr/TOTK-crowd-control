"""Faux Yuzu pour les tests : un stub GDB minimal avec la mémoire du jeu (octets d'origine du catalogue + chaîne de pointeurs)."""
import asyncio
import struct

from .catalog import patch_bytes, pointer_chain

MAIN = 0x80007000
HEAP = 0x100000000
VY_ADDR = HEAP + 0x500000


def checksum(data):
    return b"%02x" % (sum(data) & 0xFF)


class FakeYuzu:
    def __init__(self, catalog, host="127.0.0.1", port=0, info_format="full", strict_all_stop=False, answers_while_running=True):
        self.catalog, self.host, self.port = catalog, host, port
        self.info_format = info_format          # "full", "no_main" (modules sans « main »), "empty" (aucun jeu)
        self.strict = strict_all_stop            # True : reste muet pendant l'émulation, comme un stub strictement « all-stop »
        self.mem = {}
        self.stopped = True                      # l'émulation attend le débogueur au démarrage
        self.no_ack = False
        self.packets = []
        self.invalidations = 0
        self.breakpoints = {}
        self.interrupts = 0
        self.detached = False
        self._server = None
        self._writers = []
        for e in catalog["effects"]:
            if e["kind"] == "patch":
                for p in e["patches"]:
                    self._write(MAIN + int(p["offset"], 16), patch_bytes(p["restore"]))
        chain = pointer_chain(catalog["pointers"]["link_vy"])
        n = len(chain)
        objs = [0] * n
        for i in range(1, n - 1):
            objs[i] = HEAP + 0x10000 * i
        objs[n - 1] = VY_ADDR - chain[n - 1]
        self._write(MAIN + chain[0], struct.pack("<Q", objs[1] if n > 2 else objs[n - 1]))
        for i in range(1, n - 1):
            self._write(objs[i] + chain[i], struct.pack("<Q", objs[i + 1]))
        self._write(VY_ADDR, struct.pack("<f", 0.0))

    def _write(self, addr, data):
        for i, b in enumerate(data):
            self.mem[addr + i] = b

    def _read(self, addr, n):
        return bytes(self.mem.get(addr + i, 0) for i in range(n))

    def _mapped(self, addr, n):
        return (MAIN <= addr and addr + n <= MAIN + 0x4000000) or (HEAP <= addr and addr + n <= HEAP + 0x2000000)

    def main_bytes(self, off, n=4):
        return self._read(MAIN + off, n)

    async def start(self):
        self._server = await asyncio.start_server(self._client, self.host, self.port)
        self.port = self._server.sockets[0].getsockname()[1]
        return self.port

    async def stop(self):
        for w in self._writers:
            w.close()
        if self._server:
            self._server.close()

    def crash(self):
        """Arrêt imprévu : le stub annonce un signal et l'émulation s'arrête."""
        self.stopped = True
        self._send_all("T0bthread:01;")

    def _send_all(self, payload):
        for w in self._writers:
            w.write(b"$" + payload.encode() + b"#" + checksum(payload.encode()))

    def info_text(self):
        if self.info_format == "empty":
            return ""
        text = ("Process:     0x00000050 (totk)\nProgram Id:  0x0100f2c0115b6000\nLayout:\n"
                "  Alias: 0x0000001000000000 - 0x0000001400000000\n  Heap:  0x0000000100000000 - 0x0000000102000000\n"
                "  Aslr:  0x0000000080000000 - 0x0000008000000000\nModules:\n"
                "  0x0000000080004000 - 0x0000000080006fff rtld\n")
        if self.info_format == "full":
            text += f"  0x{MAIN:012x} - 0x{MAIN + 0x3000000:012x} main\n"
        text += "  0x0000000083100000 - 0x0000000083200000 subsdk0\n"
        return text

    async def _client(self, reader, writer):
        self._writers.append(writer)
        self.stopped = True                                                # un débogueur qui se connecte arrête l'émulation
        self.no_ack = False
        buf = b""
        try:
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    break
                buf += chunk
                while buf:
                    if buf[:1] == b"\x03":
                        buf = buf[1:]
                        self.interrupts += 1
                        self.stopped = True
                        self._reply(writer, "T02thread:01;")
                    elif buf[:1] in (b"+", b"-"):
                        buf = buf[1:]
                    elif buf[:1] == b"$":
                        end = buf.find(b"#")
                        if end < 0 or len(buf) < end + 3:
                            break
                        payload, buf = buf[1:end].decode("latin-1"), buf[end + 3:]
                        if not self.no_ack:
                            writer.write(b"+")
                        self.packets.append(payload)
                        self.handle(writer, payload)
                    else:
                        buf = buf[1:]
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            if writer in self._writers:
                self._writers.remove(writer)
            writer.close()

    def _reply(self, writer, payload):
        data = payload.encode("latin-1")
        writer.write(b"$" + data + b"#" + checksum(data))

    def handle(self, w, p):
        if self.strict and not self.stopped and not p.startswith("c"):
            return                                                       # muet pendant l'émulation
        if p.startswith("qSupported"):
            return self._reply(w, "PacketSize=4000;swbreak+;hwbreak+;QStartNoAckMode+;vContSupported+")
        if p == "QStartNoAckMode":
            self._reply(w, "OK")
            self.no_ack = True
            return
        if p == "?":
            return self._reply(w, "T05thread:01;")
        if p == "c":
            self.stopped = False
            return                                                       # pas de réponse immédiate
        if p == "D":
            self.detached = True
            self.stopped = False
            return self._reply(w, "OK")
        if p.startswith("m"):
            a, n = (int(x, 16) for x in p[1:].split(","))
            return self._reply(w, self._read(a, n).hex() if self._mapped(a, n) else "E01")
        if p.startswith("M"):
            head, hexdata = p[1:].split(":")
            a, n = (int(x, 16) for x in head.split(","))
            if not self._mapped(a, n):
                return self._reply(w, "E01")
            self._write(a, bytes.fromhex(hexdata))
            return self._reply(w, "OK")
        if p.startswith("Z0,"):
            a = int(p[3:].split(",")[0], 16)
            self.breakpoints[a] = self._read(a, 4)                       # l'original mémorisé est la valeur courante
            return self._reply(w, "OK")
        if p.startswith("z0,"):
            a = int(p[3:].split(",")[0], 16)
            if a in self.breakpoints:
                self._write(a, self.breakpoints.pop(a))
                self.invalidations += 1
            return self._reply(w, "OK")
        if p.startswith("qRcmd,"):
            cmd = bytes.fromhex(p[6:]).decode()
            if cmd == "get info":
                text = self.info_text()
                for i in range(0, len(text), 60):
                    self._reply(w, "O" + text[i:i + 60].encode().hex())
                return self._reply(w, "OK")
            return self._reply(w, "E01")
        return self._reply(w, "")
