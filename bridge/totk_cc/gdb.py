"""Client minimal du protocole GDB distant (RSP) : lecture/écriture mémoire, commandes « monitor », reprise/arrêt.

Utilisé pour parler au stub GDB intégré aux émulateurs Switch (réglage « Enable GDB Stub », port 6543 par défaut dans Yuzu).
"""
import asyncio

from .switch import SwitchError


class GdbError(SwitchError):
    pass


def checksum(data):
    return b"%02x" % (sum(data) & 0xFF)


def rle_decode(text):
    """Décompression « x*n » du protocole (rare, mais autorisée par la spécification)."""
    out, i = [], 0
    while i < len(text):
        c = text[i]
        if c == "*" and out and i + 1 < len(text):
            out.append(out[-1] * (ord(text[i + 1]) - 29))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def is_stop(pkt):
    return len(pkt) >= 3 and pkt[0] in "TSWX" or pkt in ("W00", "X00")


class GdbClient:
    def __init__(self, host, port, timeout=3.0):
        self.host, self.port, self.timeout = host, port, timeout
        self.reader = self.writer = None
        self.no_ack = False
        self.running = False
        self.last_stop = ""
        self.unsolicited_stops = 0
        self._lock = asyncio.Lock()

    @property
    def connected(self):
        return self.writer is not None and not self.writer.is_closing()

    async def connect(self):
        await self.close(detach=False)
        try:
            self.reader, self.writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), self.timeout)
        except (OSError, asyncio.TimeoutError) as exc:
            self.reader = self.writer = None
            raise GdbError(f"stub GDB injoignable sur {self.host}:{self.port} (réglage « Enable GDB Stub » activé ?)") from exc
        self.no_ack, self.running, self.unsolicited_stops = False, False, 0
        features = await self.request("qSupported:multiprocess+;swbreak+;hwbreak+;vContSupported+")
        if "QStartNoAckMode+" in features:
            if await self.request("QStartNoAckMode") == "OK":
                self.no_ack = True
        self.last_stop = await self.request("?", expect_stop=True)          # l'émulation est arrêtée à la connexion

    async def close(self, detach=True):
        if self.writer is not None:
            try:
                if detach and not self.writer.is_closing():
                    self.writer.write(b"$D#44")                              # « detach » : l'émulation reprend d'elle-même
                    await asyncio.wait_for(self.writer.drain(), 0.5)
                self.writer.close()
            except Exception:
                pass
        self.reader = self.writer = None
        self.running = False

    # -- paquets -------------------------------------------------------------------------
    async def _send(self, payload):
        data = payload.encode("latin-1")
        self.writer.write(b"$" + data + b"#" + checksum(data))
        await asyncio.wait_for(self.writer.drain(), self.timeout)

    async def _read_packet(self, timeout):
        while True:
            ch = await asyncio.wait_for(self.reader.readexactly(1), timeout)
            if ch != b"$":
                continue                                                      # accusés « + » et « - » ignorés
            body = await asyncio.wait_for(self.reader.readuntil(b"#"), timeout)
            cs = await asyncio.wait_for(self.reader.readexactly(2), timeout)
            data = body[:-1]
            if checksum(data) != cs.lower():
                if not self.no_ack:
                    self.writer.write(b"-")
                continue
            if not self.no_ack:
                self.writer.write(b"+")
            return rle_decode(data.decode("latin-1"))

    async def _reply(self, timeout, expect_stop):
        while True:
            pkt = await self._read_packet(timeout)
            if is_stop(pkt):
                self.running = False
                self.last_stop = pkt
                if expect_stop:
                    return pkt
                self.unsolicited_stops += 1                                   # arrêt imprévu : traité par la couche supérieure
                continue
            return pkt

    async def request(self, payload, timeout=None, expect_stop=False):
        if not self.connected:
            raise GdbError("stub GDB non connecté")
        async with self._lock:
            try:
                await self._send(payload)
                return await self._reply(timeout or self.timeout, expect_stop)
            except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError, OSError, asyncio.LimitOverrunError) as exc:
                if isinstance(exc, asyncio.TimeoutError):
                    raise GdbError(f"pas de réponse du stub GDB à « {payload[:12]} »") from exc
                await self.close(detach=False)
                raise GdbError("connexion au stub GDB perdue") from exc

    # -- exécution ---------------------------------------------------------------------------
    async def resume(self):
        if not self.connected:
            raise GdbError("stub GDB non connecté")
        async with self._lock:
            await self._send("c")
            self.running = True

    async def interrupt(self):
        """Arrête l'émulation (octet 0x03) et attend le paquet d'arrêt."""
        async with self._lock:
            self.writer.write(b"\x03")
            try:
                await self._reply(self.timeout, expect_stop=True)
            except asyncio.TimeoutError as exc:
                raise GdbError("l'émulateur ne répond pas à l'interruption") from exc

    # -- mémoire et commandes ------------------------------------------------------------------
    async def read_memory(self, addr, size, timeout=None):
        out = b""
        while size > 0:
            n = min(size, 0x400)
            reply = await self.request(f"m{addr:x},{n:x}", timeout)
            if reply.startswith("E") or len(reply) != 2 * n:
                raise GdbError(f"lecture refusée à {addr:#x} ({reply[:6] or 'vide'})")
            try:
                out += bytes.fromhex(reply)
            except ValueError as exc:
                raise GdbError("réponse mémoire invalide") from exc
            addr, size = addr + n, size - n
        return out

    async def write_memory(self, addr, data, timeout=None):
        reply = await self.request(f"M{addr:x},{len(data):x}:{data.hex()}", timeout)
        if reply != "OK":
            raise GdbError(f"écriture refusée à {addr:#x} ({reply[:6] or 'vide'})")

    async def monitor(self, command, timeout=None):
        """Équivalent de « monitor <commande> » : retourne le texte affiché par le stub."""
        timeout = timeout or self.timeout
        if not self.connected:
            raise GdbError("stub GDB non connecté")
        async with self._lock:
            try:
                await self._send("qRcmd," + command.encode().hex())
                text = ""
                while True:
                    pkt = await self._reply(timeout, expect_stop=False)
                    if pkt == "OK":
                        return text
                    if pkt.startswith("E") and len(pkt) <= 3:
                        raise GdbError(f"commande « {command} » refusée par le stub")
                    if pkt.startswith("O"):
                        try:
                            text += bytes.fromhex(pkt[1:]).decode("utf-8", "replace")
                        except ValueError:
                            pass
                        continue
                    try:                                                          # réponse directe en hexadécimal
                        return bytes.fromhex(pkt).decode("utf-8", "replace")
                    except ValueError:
                        return text
            except asyncio.TimeoutError as exc:
                raise GdbError(f"pas de réponse du stub GDB à « monitor {command} »") from exc
            except (asyncio.IncompleteReadError, ConnectionError, OSError, asyncio.LimitOverrunError) as exc:
                await self.close(detach=False)
                raise GdbError("connexion au stub GDB perdue") from exc
