"""Orchestrateur : console, moteur, Twitch, tableau de bord."""
import asyncio
import json
import pathlib
import random
import sys
import time

from . import __version__
from .catalog import ROOT, load_catalog
from .engine import Engine
from .fakeswitch import FakeSwitch
from .hub import Hub
from .server import Dashboard
from .state import State
from .switch import SwitchError, SwitchLink
from .twitch import Twitch, TwitchAuth, TwitchError

DEFAULTS = {
    "twitch": {"enabled": True, "client_id": ""},
    "switch": {"host": "192.168.1.50", "port": 6500, "mode": "", "token": ""},
    "dashboard": {"host": "127.0.0.1", "port": 8080},
    "safety": {"max_queue": 10, "max_active": 3, "global_cooldown": 2.0, "require_verified": True},
    "data_dir": "data",
}
STATIC = (pathlib.Path(sys._MEIPASS) / "bridge" / "dashboard") if getattr(sys, "frozen", False) else pathlib.Path(__file__).resolve().parents[1] / "dashboard"


def load_config(path=None):
    cfg = json.loads(json.dumps(DEFAULTS))
    if path and pathlib.Path(path).exists():
        user = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
        for key, value in user.items():
            if isinstance(value, dict) and isinstance(cfg.get(key), dict):
                cfg[key].update(value)
            else:
                cfg[key] = value
    return cfg


class App:
    def __init__(self, cfg, simulate=False, demo=False, no_twitch=False):
        self.cfg, self.simulate, self.demo = cfg, simulate, demo
        self.catalog = load_catalog()
        self.data_dir = pathlib.Path(cfg["data_dir"])
        self.state = State(self.data_dir / "state.json")
        self.hub = Hub()
        self.fake = None
        self.link = None
        self.engine = None
        self.twitch = None
        self.use_twitch = cfg["twitch"]["enabled"] and not simulate and not no_twitch
        self.auth_info = None
        self.switch_status = {"connected": False, "title_id": None, "build_id": None, "game_ok": False, "build_ok": False}
        self.dashboard = None
        self.tasks = []
        self._last_status = None

    # -- démarrage / arrêt ---------------------------------------------------------------
    async def run(self):
        sw, safety = self.cfg["switch"], self.cfg["safety"]
        if self.simulate:
            self.fake = FakeSwitch(self.catalog)
            self.link = SwitchLink("127.0.0.1", await self.fake.start(), mode="native")
            self.hub.log_event("warn", "Mode simulation : aucune console réelle, aucun effet dans le jeu.")
        else:
            self.link = SwitchLink(sw["host"], sw["port"], mode=sw.get("mode") or None, token=sw.get("token", ""))
        self.engine = Engine(self.catalog, self.link, self.hub, self.state, max_queue=safety["max_queue"],
                             max_active=safety["max_active"], global_cooldown=safety["global_cooldown"],
                             require_verified=safety["require_verified"] and not self.simulate)
        self.engine.start()
        d = self.cfg["dashboard"]
        self.dashboard = Dashboard(d["host"], d["port"], self.hub, STATIC, self.snapshot, self.command)
        port = await self.dashboard.start()
        self.hub.log_event("info", f"Tableau de bord : http://127.0.0.1:{port}   (overlay OBS : http://127.0.0.1:{port}/overlay)")
        self.tasks = [asyncio.create_task(self._monitor_switch()), asyncio.create_task(self._push_state())]
        if self.use_twitch:
            self.tasks.append(asyncio.create_task(self._run_twitch()))
        if self.demo:
            self.tasks.append(asyncio.create_task(self._demo_viewers()))
        try:
            await asyncio.Event().wait()
        finally:
            await self.shutdown()

    async def shutdown(self):
        for t in self.tasks:
            t.cancel()
        try:
            if self.link and self.link.connected:
                self.engine.paused = True
                await self.link.click_cancel()
                fixed = await self.engine.restore_all()
                self.hub.log_event("info", f"Arrêt : {fixed} patch(s) remis à l'état d'origine")
        except SwitchError:
            pass
        if self.dashboard:
            await self.dashboard.stop()
        if self.fake:
            await self.fake.stop()

    # -- console ---------------------------------------------------------------------------
    async def _monitor_switch(self):
        game = self.catalog["game"]
        while True:
            try:
                if not self.link.connected:
                    await self.link.connect()
                title = await self.link.get_title_id()
                build = (await self.link.get_build_id()).upper()
                game_ok = title == game["title_id"]
                build_ok = build.startswith(game["build_id_prefix"]) or game["build_id_prefix"].startswith(build)
                self.switch_status = {"connected": True, "title_id": title, "build_id": build,
                                      "game_ok": game_ok, "build_ok": build_ok and len(build) >= 8}
                ready = game_ok and self.switch_status["build_ok"]
                if ready and not self.engine.ready:
                    try:
                        fixed = await self.engine.restore_all()
                        if fixed:
                            self.hub.log_event("warn", f"{fixed} patch(s) d'une session précédente remis à l'état d'origine")
                    except SwitchError:
                        pass
                self.engine.ready = ready
                status = ("ready",) if ready else ("wrong", title, build)
            except SwitchError as exc:
                self.switch_status = dict(self.switch_status, connected=False, game_ok=False, build_ok=False)
                self.engine.ready = False
                status = ("down", str(exc))
            if status != self._last_status:
                self._last_status = status
                msgs = {"ready": "Console prête : Tears of the Kingdom 1.4.3 détecté",
                        "wrong": f"Jeu ou version non reconnus (titre {status[1] if len(status) > 1 else ''}, build {status[2] if len(status) > 2 else ''})",
                        "down": f"Console injoignable : {status[1] if len(status) > 1 else ''}"}
                self.hub.log_event("info" if status[0] == "ready" else "warn", msgs[status[0]])
            await asyncio.sleep(2)

    # -- Twitch ----------------------------------------------------------------------------
    def _announce(self, code, uri):
        self.auth_info = {"code": code, "uri": uri}
        self.hub.log_event("warn", f"Autorisation Twitch : ouvrez {uri} et saisissez le code {code}")

    async def _run_twitch(self):
        cid = self.cfg["twitch"]["client_id"]
        if not cid:
            self.hub.log_event("error", "Twitch : client_id absent de config.json")
            return
        auth = TwitchAuth(cid, self.data_dir / "twitch_token.json", self._announce)
        self.twitch = Twitch(auth, cid, self.hub)
        self.twitch.on_redemption = self.on_redemption
        try:
            await self.twitch.start()
            self.auth_info = None
            await self.sync_rewards()
            await self.twitch.run()
        except TwitchError as exc:
            self.hub.log_event("error", f"Twitch : {exc}")

    async def on_redemption(self, ev):
        eid = self.state.rewards.get(ev["reward_id"])
        if not eid:
            return                                              # récompense qui n'est pas la nôtre

        async def done(status):
            await self.twitch.set_redemption(ev["id"], ev["reward_id"], "FULFILLED" if status == "fulfilled" else "CANCELED")

        result = await self.engine.submit(eid, ev["user"], "twitch", on_done=done)
        if not result["ok"]:
            await done("canceled")                              # refus : points remboursés

    async def sync_rewards(self):
        tw = self.twitch
        if not tw or not tw.user_id:
            raise TwitchError("Twitch n'est pas connecté")
        existing = {r["id"]: r for r in await tw.list_rewards()}
        by_effect = {eid: rid for rid, eid in self.state.rewards.items()}
        for eid, e in self.engine.effects.items():
            if e["kind"] == "planned":
                continue
            eligible = self.engine.is_enabled(eid) and self.engine.is_verified(eid)
            rid = by_effect.get(eid)
            if rid and rid not in existing:
                self.state.rewards.pop(rid, None)
                rid = None
            if not rid and eligible:
                r = await tw.create_reward("[TOTK] " + e["name"], e["cost"], e["description"],
                                           max(e["cooldown_seconds"], e["duration_seconds"]), enabled=not self.engine.paused)
                self.state.rewards[r["id"]] = eid
                self.hub.log_event("info", f"Récompense créée : {e['name']} ({e['cost']} points)")
            elif rid:
                want = eligible and not self.engine.paused
                if existing[rid]["is_enabled"] != want:
                    await tw.set_reward_enabled(rid, want)
        self.state.save()

    # -- commandes du tableau de bord ----------------------------------------------------------
    async def command(self, msg):
        cmd, eid = msg.get("cmd"), msg.get("effect")
        if eid is not None and eid not in self.engine.effects:
            raise ValueError("effet inconnu")
        if cmd == "trigger":
            result = await self.engine.submit(eid, "streamer (test)", "dashboard", manual=True)
            if not result["ok"]:
                raise ValueError(result["reason"])
        elif cmd == "panic":
            await self.engine.panic()
            await self._safe_sync()
        elif cmd == "resume":
            self.engine.resume()
            self.hub.log_event("info", "Récompenses réactivées")
            await self._safe_sync()
        elif cmd == "toggle":
            self.state.set_enabled(eid, bool(msg.get("value")))
            await self._safe_sync()
        elif cmd == "verify":
            self.state.set_verified(eid, bool(msg.get("value")))
            await self._safe_sync()
        elif cmd == "restore_all":
            fixed = await self.engine.restore_all()
            self.hub.log_event("info", f"{fixed} patch(s) remis à l'état d'origine")
        elif cmd == "sync_rewards":
            await self.sync_rewards()
            self.hub.log_event("info", "Récompenses Twitch synchronisées")
        elif cmd == "calibrate":
            self.engine.calibrate(bool(msg.get("value")))
        else:
            raise ValueError("commande inconnue")
        self.hub.broadcast({"t": "state", "d": self.snapshot()})

    async def _safe_sync(self):
        if self.twitch and self.twitch.user_id:
            try:
                await self.sync_rewards()
            except TwitchError as exc:
                self.hub.log_event("error", f"Twitch : {exc}")

    # -- état ------------------------------------------------------------------------------
    def snapshot(self):
        rewarded = set(self.state.rewards.values())
        effects = [{"id": e["id"], "name": e["name"], "category": e["category"], "cost": e["cost"], "kind": e["kind"],
                    "risk": e["risk"], "duration": e["duration_seconds"], "cooldown": e["cooldown_seconds"],
                    "description": e["description"], "enabled": self.engine.is_enabled(e["id"]),
                    "verified": self.engine.is_verified(e["id"]), "reward": e["id"] in rewarded,
                    "planned": e["kind"] == "planned"} for e in self.catalog["effects"]]
        return {"server_time": time.time(), "version": __version__, "simulate": self.simulate,
                "twitch": {"enabled": self.use_twitch, "connected": bool(self.twitch and self.twitch.connected),
                           "login": self.twitch.login if self.twitch else None, "auth": self.auth_info},
                "switch": self.switch_status, "game": self.catalog["game"], "engine": self.engine.snapshot(),
                "effects": effects, "chat": list(self.hub.chat)[-30:], "log": list(self.hub.log)[-60:]}

    async def _push_state(self):
        while True:
            await asyncio.sleep(1)
            if self.hub.clients:
                self.hub.broadcast({"t": "state", "d": self.snapshot()})

    async def _demo_viewers(self):
        names = ["Moblin42", "KorokFan", "ZonaiBot", "HylianChef", "Riju_Main"]
        while True:
            await asyncio.sleep(random.uniform(5, 9))
            ok = [e for e in self.catalog["effects"] if e["kind"] != "planned" and e["risk"] != "high"]
            e, who = random.choice(ok), random.choice(names)
            self.hub.chat_event(who, f"je dépense mes points pour « {e['name']} » !", "#9b8cf0")
            await self.engine.submit(e["id"], who, "demo", manual=True)
