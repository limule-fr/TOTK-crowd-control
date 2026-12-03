"""Client et serveur WebSocket minimaux (RFC 6455, texte uniquement), bibliothèque standard."""
import asyncio
import base64
import hashlib
import os
import ssl
import struct
from urllib.parse import urlsplit

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MESSAGE = 1 << 20


class WSClosed(Exception):
    pass


def _mask(data, key):
    if not data:
        return data
    n = len(data)
    k = (key * (n // 4 + 1))[:n]
    return (int.from_bytes(data, "big") ^ int.from_bytes(k, "big")).to_bytes(n, "big")


def accept_key(key):
    return base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()


async def read_head(reader, limit=16384):
    """Lit une requête/réponse HTTP jusqu'à la ligne vide. Retourne (première ligne, en-têtes en minuscules)."""
    raw = await reader.readuntil(b"\r\n\r\n")
    if len(raw) > limit:
        raise ValueError("en-têtes trop longs")
    lines = raw.decode("latin-1").split("\r\n")
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return lines[0], headers


class WebSocket:
    def __init__(self, reader, writer, is_client):
        self.reader, self.writer, self.is_client = reader, writer, is_client
        self.closed = False
        self._lock = asyncio.Lock()

    async def _send(self, opcode, payload=b""):
        if self.closed:
            raise WSClosed()
        n = len(payload)
        mask_bit = 0x80 if self.is_client else 0
        if n < 126:
            head = struct.pack("!BB", 0x80 | opcode, mask_bit | n)
        elif n < 65536:
            head = struct.pack("!BBH", 0x80 | opcode, mask_bit | 126, n)
        else:
            head = struct.pack("!BBQ", 0x80 | opcode, mask_bit | 127, n)
        if self.is_client:
            key = os.urandom(4)
            head += key
            payload = _mask(payload, key)
        async with self._lock:
            try:
                self.writer.write(head + payload)
                await self.writer.drain()
            except (ConnectionError, OSError) as exc:
                self.closed = True
                raise WSClosed() from exc

    async def send_text(self, text):
        await self._send(0x1, text.encode("utf-8"))

    async def recv(self):
        """Retourne le prochain message texte. Gère ping/pong/fermeture. Lève WSClosed."""
        buf = b""
        try:
            while True:
                b0, b1 = await self.reader.readexactly(2)
                fin, opcode = b0 & 0x80, b0 & 0x0F
                n = b1 & 0x7F
                if n == 126:
                    n = struct.unpack("!H", await self.reader.readexactly(2))[0]
                elif n == 127:
                    n = struct.unpack("!Q", await self.reader.readexactly(8))[0]
                if n > MAX_MESSAGE:
                    await self.close(1009)
                    raise WSClosed()
                key = await self.reader.readexactly(4) if b1 & 0x80 else None
                data = await self.reader.readexactly(n)
                if key:
                    data = _mask(data, key)
                if opcode == 0x8:
                    await self.close()
                    raise WSClosed()
                if opcode == 0x9:
                    await self._send(0xA, data)
                    continue
                if opcode == 0xA:
                    continue
                buf += data
                if len(buf) > MAX_MESSAGE:
                    await self.close(1009)
                    raise WSClosed()
                if fin:
                    return buf.decode("utf-8", errors="replace")
        except (asyncio.IncompleteReadError, ConnectionError, OSError) as exc:
            self.closed = True
            raise WSClosed() from exc

    async def close(self, code=1000):
        if not self.closed:
            try:
                await self._send(0x8, struct.pack("!H", code))
            except WSClosed:
                pass
        self.closed = True
        try:
            self.writer.close()
        except Exception:
            pass


async def connect(url, timeout=10):
    u = urlsplit(url)
    tls = u.scheme == "wss"
    port = u.port or (443 if tls else 80)
    ctx = ssl.create_default_context() if tls else None
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(u.hostname, port, ssl=ctx, server_hostname=u.hostname if tls else None), timeout)
    path = (u.path or "/") + (("?" + u.query) if u.query else "")
    key = base64.b64encode(os.urandom(16)).decode()
    req = (f"GET {path} HTTP/1.1\r\nHost: {u.netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
    writer.write(req.encode())
    await writer.drain()
    status, headers = await asyncio.wait_for(read_head(reader), timeout)
    if " 101 " not in status or headers.get("sec-websocket-accept") != accept_key(key):
        writer.close()
        raise ConnectionError(f"handshake WebSocket refusé : {status}")
    return WebSocket(reader, writer, True)


async def server_handshake(reader, writer, headers):
    key = headers.get("sec-websocket-key")
    if not key:
        raise ValueError("clé WebSocket absente")
    writer.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  f"Sec-WebSocket-Accept: {accept_key(key)}\r\n\r\n").encode())
    await writer.drain()
    return WebSocket(reader, writer, False)
