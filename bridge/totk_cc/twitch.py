"""Twitch : autorisation Device Code Grant (client public, sans secret), Helix et EventSub WebSocket."""
import asyncio
import collections
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from . import ws as wslib

ID_URL = "https://id.twitch.tv/oauth2"
API_URL = "https://api.twitch.tv/helix"
EVENTSUB_URL = "wss://eventsub.wss.twitch.tv/ws?keepalive_timeout_seconds=30"
SCOPES = ["channel:manage:redemptions", "user:read:chat"]


class TwitchError(Exception):
    pass


def http_json(method, url, headers=None, form=None, js=None, timeout=15):
    headers = dict(headers or {})
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif js is not None:
        data = json.dumps(js).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status, body = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        status, body = exc.code, exc.read()
    try:
        return status, (json.loads(body) if body else {})
    except ValueError:
        return status, {}


class TwitchAuth:
    def __init__(self, client_id, token_path, announce, http=http_json, scopes=SCOPES):
        self.client_id, self.path, self.announce, self.http, self.scopes = client_id, token_path, announce, http, scopes
        self.tokens = None
        try:
            with open(self.path, encoding="utf-8") as f:
                self.tokens = json.load(f)
        except (OSError, ValueError):
            pass

    def _save(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)   # lisible par vous seul
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.tokens, f)

    def _store(self, body):
        self.tokens = {"access_token": body["access_token"], "refresh_token": body.get("refresh_token"),
                       "expires_at": time.time() + int(body.get("expires_in", 3600))}
        self._save()

    async def token(self):
        if not self.tokens:
            await self.device_flow()
        elif self.tokens["expires_at"] - 120 < time.time():
            await self.refresh()
        return self.tokens["access_token"]

    async def device_flow(self):
        status, body = await asyncio.to_thread(self.http, "POST", f"{ID_URL}/device",
                                               form={"client_id": self.client_id, "scopes": " ".join(self.scopes)})
        if status != 200:
            raise TwitchError(f"autorisation refusée ({status}) : {body.get('message', '')}. "
                              "L'application Twitch doit être de type « Public ».")
        self.announce(body["user_code"], body["verification_uri"])
        deadline = time.time() + int(body.get("expires_in", 600))
        interval = max(2, int(body.get("interval", 5)))
        while time.time() < deadline:
            await asyncio.sleep(interval)
            status, resp = await asyncio.to_thread(self.http, "POST", f"{ID_URL}/token", form={
                "client_id": self.client_id, "scopes": " ".join(self.scopes), "device_code": body["device_code"],
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
            if status == 200:
                self._store(resp)
                return
            if "pending" not in str(resp.get("message", "")).lower():
                raise TwitchError(f"autorisation échouée : {resp.get('message', status)}")
        raise TwitchError("code d'autorisation expiré")

    async def refresh(self):
        if not self.tokens or not self.tokens.get("refresh_token"):
            self.tokens = None
            return await self.device_flow()
        status, resp = await asyncio.to_thread(self.http, "POST", f"{ID_URL}/token", form={
            "client_id": self.client_id, "grant_type": "refresh_token", "refresh_token": self.tokens["refresh_token"]})
        if status != 200:                    # jeton révoqué : on repart de zéro
            self.tokens = None
            return await self.device_flow()
        self._store(resp)


class Twitch:
    def __init__(self, auth, client_id, hub, http=http_json, eventsub_url=EVENTSUB_URL):
        self.auth, self.client_id, self.hub, self.http, self.eventsub_url = auth, client_id, hub, http, eventsub_url
        self.user_id = self.login = None
        self.connected = False
        self.on_redemption = self.on_chat = None
        self._seen = collections.deque(maxlen=500)

    async def start(self):
        token = await self.auth.token()
        status, body = await asyncio.to_thread(self.http, "GET", f"{ID_URL}/validate",
                                               headers={"Authorization": f"OAuth {token}"})
        if status != 200:
            raise TwitchError("jeton Twitch invalide")
        missing = set(self.auth.scopes) - set(body.get("scopes", []))
        if missing:
            raise TwitchError(f"permissions manquantes : {', '.join(sorted(missing))}")
        self.user_id, self.login = body["user_id"], body["login"]
        self.hub.log_event("info", f"Twitch : connecté en tant que {self.login}")

    async def api(self, method, path, params=None, js=None, retry=True):
        url = API_URL + path + (("?" + urllib.parse.urlencode(params)) if params else "")
        headers = {"Client-Id": self.client_id, "Authorization": f"Bearer {await self.auth.token()}"}
        status, body = await asyncio.to_thread(self.http, method, url, headers=headers, js=js)
        if status == 401 and retry:
            await self.auth.refresh()
            return await self.api(method, path, params, js, retry=False)
        return status, body

    # -- récompenses -------------------------------------------------------------------
    async def list_rewards(self):
        status, body = await self.api("GET", "/channel_points/custom_rewards",
                                      {"broadcaster_id": self.user_id, "only_manageable_rewards": "true"})
        if status != 200:
            raise TwitchError(f"liste des récompenses impossible ({status})")
        return body.get("data", [])

    async def create_reward(self, title, cost, prompt, cooldown_seconds, enabled=True):
        status, body = await self.api("POST", "/channel_points/custom_rewards", {"broadcaster_id": self.user_id}, js={
            "title": title[:45], "cost": cost, "prompt": prompt[:200], "is_enabled": enabled,
            "should_redemptions_skip_request_queue": False,      # nécessaire pour pouvoir rembourser
            "is_global_cooldown_enabled": cooldown_seconds >= 1,
            "global_cooldown_seconds": max(1, int(cooldown_seconds))})
        if status != 200:
            raise TwitchError(f"création de « {title} » impossible : {body.get('message', status)}")
        return body["data"][0]

    async def set_reward_enabled(self, reward_id, enabled):
        status, body = await self.api("PATCH", "/channel_points/custom_rewards",
                                      {"broadcaster_id": self.user_id, "id": reward_id}, js={"is_enabled": enabled})
        if status != 200:
            raise TwitchError(f"mise à jour de la récompense impossible : {body.get('message', status)}")

    async def set_redemption(self, redemption_id, reward_id, status_name):
        status, body = await self.api("PATCH", "/channel_points/custom_rewards/redemptions", {
            "id": redemption_id, "broadcaster_id": self.user_id, "reward_id": reward_id}, js={"status": status_name})
        if status != 200:
            raise TwitchError(f"statut de la demande non modifié : {body.get('message', status)}")

    # -- EventSub ----------------------------------------------------------------------
    async def run(self):
        url, reconnecting, backoff = self.eventsub_url, False, 1
        while True:
            try:
                sock = await wslib.connect(url)
                backoff = 1
                url, reconnecting = await self._session(sock, reconnecting)
            except (wslib.WSClosed, OSError, ConnectionError, asyncio.TimeoutError) as exc:
                self.connected = False
                self.hub.log_event("warn", f"EventSub déconnecté ({exc or type(exc).__name__}), nouvel essai dans {backoff} s")
                url, reconnecting = self.eventsub_url, False
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def _session(self, sock, reconnecting):
        keepalive = 40.0
        try:
            while True:
                raw = await asyncio.wait_for(sock.recv(), keepalive + 10)
                msg = json.loads(raw)
                meta, payload = msg["metadata"], msg.get("payload", {})
                if meta["message_id"] in self._seen:                   # anti-rejeu
                    continue
                self._seen.append(meta["message_id"])
                kind = meta["message_type"]
                if kind == "session_welcome":
                    session = payload["session"]
                    keepalive = float(session.get("keepalive_timeout_seconds") or 30)
                    if not reconnecting:
                        await self._subscribe(session["id"])
                    self.connected = True
                    self.hub.log_event("info", "Twitch : événements en direct actifs")
                elif kind == "notification":
                    await self._dispatch(meta["subscription_type"], payload["event"])
                elif kind == "session_reconnect":
                    await sock.close()
                    return payload["session"]["reconnect_url"], True
                elif kind == "revocation":
                    self.hub.log_event("warn", f"Abonnement Twitch révoqué : {payload.get('subscription', {}).get('type')}")
        finally:
            self.connected = False
            await sock.close()

    async def _subscribe(self, session_id):
        transport = {"method": "websocket", "session_id": session_id}
        wanted = [("channel.channel_points_custom_reward_redemption.add", {"broadcaster_user_id": self.user_id}),
                  ("channel.chat.message", {"broadcaster_user_id": self.user_id, "user_id": self.user_id})]
        for kind, condition in wanted:
            status, body = await self.api("POST", "/eventsub/subscriptions",
                                          js={"type": kind, "version": "1", "condition": condition, "transport": transport})
            if status not in (200, 202):
                self.hub.log_event("error", f"abonnement {kind} refusé : {body.get('message', status)}")

    async def _dispatch(self, kind, event):
        if kind == "channel.channel_points_custom_reward_redemption.add" and self.on_redemption:
            await self.on_redemption({"id": event["id"], "user": event.get("user_name") or event.get("user_login", "?"),
                                      "login": event.get("user_login", ""), "user_id": event.get("user_id", ""),
                                      "reward_id": event["reward"]["id"], "title": event["reward"]["title"],
                                      "cost": event["reward"].get("cost", 0)})
        elif kind == "channel.chat.message":
            self.hub.chat_event(event.get("chatter_user_name", "?"), event.get("message", {}).get("text", ""),
                                event.get("color"))
