import asyncio
import json
import pathlib
import tempfile
import unittest

from _helpers import Hub, ROOT, Rig
from totk_cc import ws as wslib
from totk_cc.server import Dashboard
from totk_cc.twitch import Twitch, TwitchAuth, TwitchError


class FakeHttp:
    """Remplace urllib : enregistre les appels et renvoie des réponses prévues."""

    def __init__(self):
        self.calls, self.token_polls = [], 0

    def __call__(self, method, url, headers=None, form=None, js=None, timeout=15):
        self.calls.append((method, url, form, js))
        if url.endswith("/device"):
            return 200, {"device_code": "dc", "user_code": "ABCD-EFGH", "verification_uri": "https://www.twitch.tv/activate",
                         "expires_in": 600, "interval": 5}
        if url.endswith("/token") and form.get("grant_type") == "refresh_token":
            return 200, {"access_token": "tok2", "refresh_token": "ref2", "expires_in": 14000}
        if url.endswith("/token"):
            self.token_polls += 1
            if self.token_polls < 2:
                return 400, {"message": "authorization_pending"}
            return 200, {"access_token": "tok1", "refresh_token": "ref1", "expires_in": 14000}
        if url.endswith("/validate"):
            return 200, {"user_id": "42", "login": "streamer", "scopes": ["channel:manage:redemptions", "user:read:chat"]}
        if url.endswith("/eventsub/subscriptions"):
            return 202, {}
        if "/custom_rewards/redemptions" in url:
            return 200, {}
        return 404, {}


class TwitchTests(unittest.IsolatedAsyncioTestCase):
    async def test_device_flow_and_token_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            http, announced = FakeHttp(), []
            path = pathlib.Path(tmp) / "t.json"
            auth = TwitchAuth("cid", str(path), lambda c, u: announced.append((c, u)), http=http)
            real_sleep = asyncio.sleep

            async def fast_sleep(_):
                await real_sleep(0)

            asyncio.sleep = fast_sleep
            try:
                self.assertEqual(await auth.token(), "tok1")
            finally:
                asyncio.sleep = real_sleep
            self.assertEqual(announced, [("ABCD-EFGH", "https://www.twitch.tv/activate")])
            self.assertEqual(json.loads(path.read_text())["refresh_token"], "ref1")
            if hasattr(path, "stat"):
                self.assertEqual(path.stat().st_mode & 0o077, 0)                    # fichier privé
            auth.tokens["expires_at"] = 0
            self.assertEqual(await auth.token(), "tok2")                           # renouvellement
            self.assertNotIn("client_secret", json.dumps(http.calls))

    async def test_eventsub_session(self):
        """Faux serveur EventSub : welcome, doublon, notification d'échange, notification de chat, reconnexion."""
        with tempfile.TemporaryDirectory() as tmp:
            hub, http = Hub(), FakeHttp()
            sent_urls = []

            async def serve(reader, writer):
                line, headers = await wslib.read_head(reader)
                sock = await wslib.server_handshake(reader, writer, headers)

                def msg(kind, payload, mid, sub=None):
                    meta = {"message_id": mid, "message_type": kind}
                    if sub:
                        meta["subscription_type"] = sub
                    return json.dumps({"metadata": meta, "payload": payload})

                await sock.send_text(msg("session_welcome", {"session": {"id": "S1", "keepalive_timeout_seconds": 30}}, "m1"))
                await sock.send_text(msg("session_keepalive", {}, "m2"))
                red = {"event": {"id": "R1", "user_name": "Viewer", "reward": {"id": "RW1", "title": "[TOTK] Test"}}}
                await sock.send_text(msg("notification", red, "m3", "channel.channel_points_custom_reward_redemption.add"))
                await sock.send_text(msg("notification", red, "m3", "channel.channel_points_custom_reward_redemption.add"))   # rejeu
                chat = {"event": {"chatter_user_name": "Chatter", "message": {"text": "salut <b>"}, "color": "#fff"}}
                await sock.send_text(msg("notification", chat, "m4", "channel.chat.message"))
                await sock.send_text(msg("session_reconnect", {"session": {"reconnect_url": f"ws://127.0.0.1:{self.port}/second"}}, "m5"))
                try:
                    await sock.recv()
                except wslib.WSClosed:
                    pass

            server = await asyncio.start_server(serve, "127.0.0.1", 0)
            self.port = server.sockets[0].getsockname()[1]
            auth = TwitchAuth("cid", str(pathlib.Path(tmp) / "t.json"), lambda *a: None, http=http)
            auth.tokens = {"access_token": "tok", "refresh_token": "r", "expires_at": 9e12}
            tw = Twitch(auth, "cid", hub, http=http, eventsub_url=f"ws://127.0.0.1:{self.port}/first")
            redemptions = []

            async def on_red(ev):
                redemptions.append(ev)

            tw.on_redemption = on_red
            await tw.start()
            self.assertEqual(tw.login, "streamer")
            task = asyncio.create_task(tw.run())
            await asyncio.sleep(0.6)
            task.cancel()
            server.close()
            self.assertEqual(len(redemptions), 1)                                   # le doublon est ignoré
            self.assertEqual(redemptions[0], {"id": "R1", "user": "Viewer", "login": "", "user_id": "", "reward_id": "RW1",
                                              "title": "[TOTK] Test", "cost": 0})
            self.assertEqual(hub.chat[-1]["user"], "Chatter")
            subs = [c for c in http.calls if c[1].endswith("/eventsub/subscriptions")]
            self.assertEqual([c[3]["type"] for c in subs],
                             ["channel.channel_points_custom_reward_redemption.add", "channel.chat.message"])
            self.assertEqual(subs[0][3]["transport"], {"method": "websocket", "session_id": "S1"})

    async def test_missing_scope_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            http = FakeHttp()
            original = http.__call__

            def limited(method, url, **kw):
                if url.endswith("/validate"):
                    return 200, {"user_id": "1", "login": "x", "scopes": ["user:read:chat"]}
                return original(method, url, **kw)

            auth = TwitchAuth("cid", str(pathlib.Path(tmp) / "t.json"), lambda *a: None, http=limited)
            auth.tokens = {"access_token": "t", "refresh_token": "r", "expires_at": 9e12}
            with self.assertRaises(TwitchError):
                await Twitch(auth, "cid", Hub(), http=limited).start()


class DashboardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.hub, self.commands = Hub(), []

        async def on_command(msg):
            self.commands.append(msg)
            if msg.get("cmd") == "boom":
                raise ValueError("refusé")

        self.dash = Dashboard("127.0.0.1", 0, self.hub, ROOT / "bridge" / "dashboard", lambda: {"hello": "world"}, on_command)
        self.port = await self.dash.start()

    async def asyncTearDown(self):
        await self.dash.stop()

    async def _http(self, path, host=None, extra=""):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(f"GET {path} HTTP/1.1\r\nHost: {host or f'127.0.0.1:{self.port}'}\r\n{extra}\r\n".encode())
        await writer.drain()
        data = await reader.read(100000)
        writer.close()
        return data.decode(errors="replace")

    async def test_pages_and_security_headers(self):
        page = await self._http("/")
        self.assertIn("200 OK", page)
        self.assertIn("frame-ancestors 'none'", page)
        self.assertIn('"hello": "world"', await self._http("/api/state"))
        self.assertIn("404", await self._http("/../../etc/passwd"))

    async def test_rejects_foreign_host_and_origin(self):
        self.assertIn("403", await self._http("/api/state", host="evil.example.com"))
        ws_req = ("Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                  "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nOrigin: http://evil.example.com\r\n")
        self.assertIn("403", await self._http("/ws", extra=ws_req))

    async def test_websocket_roundtrip(self):
        sock = await wslib.connect(f"ws://127.0.0.1:{self.port}/ws")
        first = json.loads(await asyncio.wait_for(sock.recv(), 2))
        self.assertEqual(first, {"t": "state", "d": {"hello": "world"}})
        await sock.send_text(json.dumps({"cmd": "panic"}))
        await sock.send_text(json.dumps({"cmd": "boom"}))
        err = json.loads(await asyncio.wait_for(sock.recv(), 2))
        self.assertEqual(err["t"], "error")
        self.hub.log_event("info", "x")
        self.assertEqual(json.loads(await asyncio.wait_for(sock.recv(), 2))["t"], "log")
        self.assertEqual([c["cmd"] for c in self.commands], ["panic", "boom"])
        await sock.close()


class WebSocketFrameTests(unittest.IsolatedAsyncioTestCase):
    async def test_large_and_unicode_messages(self):
        async def echo(reader, writer):
            _, headers = await wslib.read_head(reader)
            sock = await wslib.server_handshake(reader, writer, headers)
            try:
                while True:
                    await sock.send_text(await sock.recv())
            except wslib.WSClosed:
                pass

        server = await asyncio.start_server(echo, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        sock = await wslib.connect(f"ws://127.0.0.1:{port}/")
        for text in ("é€😀", "x" * 70000):
            await sock.send_text(text)
            self.assertEqual(await asyncio.wait_for(sock.recv(), 3), text)
        await sock.close()
        server.close()


if __name__ == "__main__":
    unittest.main()
