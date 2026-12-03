"""Diffusion des événements vers le tableau de bord et journal en mémoire."""
import asyncio
import collections
import json
import time

from .ws import WSClosed


class Hub:
    def __init__(self, log_size=200, chat_size=60):
        self.clients = set()
        self.log = collections.deque(maxlen=log_size)
        self.chat = collections.deque(maxlen=chat_size)

    def log_event(self, level, message, **extra):
        entry = {"ts": time.time(), "level": level, "msg": message, **extra}
        self.log.append(entry)
        print(f"[{level}] {message}", flush=True)
        self.broadcast({"t": "log", "d": entry})

    def chat_event(self, user, text, color=None):
        entry = {"ts": time.time(), "user": user[:40], "text": text[:300], "color": color}
        self.chat.append(entry)
        self.broadcast({"t": "chat", "d": entry})

    def broadcast(self, obj):
        if not self.clients:
            return
        text = json.dumps(obj, ensure_ascii=False)
        for ws in list(self.clients):
            asyncio.ensure_future(self._send(ws, text))

    async def _send(self, ws, text):
        try:
            await asyncio.wait_for(ws.send_text(text), 3)
        except (WSClosed, asyncio.TimeoutError, OSError):
            self.clients.discard(ws)
