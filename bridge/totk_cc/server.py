"""Serveur HTTP + WebSocket du tableau de bord (local uniquement par défaut).

Protection : l'en-tête Host doit être local et l'en-tête Origin d'une connexion WebSocket doit
correspondre au Host. Une page web quelconque ouverte dans votre navigateur ne peut donc ni lire
l'état ni envoyer de commande (arrêt d'urgence, effets) à votre pont.
"""
import asyncio
import json
import pathlib

from . import ws as wslib

LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/index.html": ("index.html", "text/html; charset=utf-8"),
         "/overlay": ("overlay.html", "text/html; charset=utf-8"), "/overlay.html": ("overlay.html", "text/html; charset=utf-8"),
         "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/overlay.js": ("overlay.js", "text/javascript; charset=utf-8"),
         "/style.css": ("style.css", "text/css; charset=utf-8")}
SECURITY = ("Cache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nX-Frame-Options: DENY\r\n"
            "Content-Security-Policy: default-src 'self'; connect-src 'self' ws: wss:; img-src 'self' data:; "
            "frame-ancestors 'none'\r\n")


class Dashboard:
    def __init__(self, host, port, hub, static_dir, snapshot, on_command, extra_hosts=()):
        self.host, self.port, self.hub = host, port, hub
        self.static = pathlib.Path(static_dir)
        self.snapshot, self.on_command = snapshot, on_command
        self.allowed = LOCAL_HOSTS | set(extra_hosts)
        self._server = None

    async def start(self):
        self._server = await asyncio.start_server(self._handle, self.host, self.port)
        self.port = self._server.sockets[0].getsockname()[1]
        return self.port

    async def stop(self):
        if self._server:
            self._server.close()
        for ws in list(self.hub.clients):
            await ws.close()

    @staticmethod
    async def _reply(writer, status, body, ctype="text/plain; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode()
        writer.write((f"HTTP/1.1 {status}\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n{SECURITY}"
                      "Connection: close\r\n\r\n").encode() + body)
        await writer.drain()

    async def _handle(self, reader, writer):
        keep = False
        try:
            line, headers = await asyncio.wait_for(wslib.read_head(reader), 10)
            method, target, _ = line.split(" ", 2)
            path = target.split("?")[0]
            host = headers.get("host", "")
            if host.rsplit(":", 1)[0] not in self.allowed and host not in self.allowed:
                return await self._reply(writer, "403 Forbidden", "hôte non autorisé")
            if path == "/ws" and headers.get("upgrade", "").lower() == "websocket":
                origin = headers.get("origin")
                if origin and origin.split("://", 1)[-1] != host:
                    return await self._reply(writer, "403 Forbidden", "origine non autorisée")
                keep = True
                sock = await wslib.server_handshake(reader, writer, headers)
                return await self._serve_ws(sock)
            if method != "GET":
                return await self._reply(writer, "405 Method Not Allowed", "GET uniquement")
            if path == "/api/state":
                return await self._reply(writer, "200 OK", json.dumps(self.snapshot(), ensure_ascii=False),
                                         "application/json; charset=utf-8")
            if path in FILES:
                name, ctype = FILES[path]
                try:
                    return await self._reply(writer, "200 OK", (self.static / name).read_bytes(), ctype)
                except OSError:
                    return await self._reply(writer, "500 Internal Server Error", "fichier du tableau de bord manquant")
            await self._reply(writer, "404 Not Found", "introuvable")
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError, ValueError, OSError):
            pass
        finally:
            if not keep:
                writer.close()

    async def _serve_ws(self, sock):
        self.hub.clients.add(sock)
        try:
            await sock.send_text(json.dumps({"t": "state", "d": self.snapshot()}, ensure_ascii=False))
            while True:
                try:
                    msg = json.loads(await sock.recv())
                except ValueError:
                    continue
                if isinstance(msg, dict):
                    try:
                        await self.on_command(msg)
                    except Exception as exc:                       # une commande invalide ne coupe pas la page
                        await sock.send_text(json.dumps({"t": "error", "d": str(exc)}, ensure_ascii=False))
        except wslib.WSClosed:
            pass
        finally:
            self.hub.clients.discard(sock)
            await sock.close()
