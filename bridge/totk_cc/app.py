"""Orchestrateur : console, moteur, Twitch, historique, remboursements, spectateurs bloqués, tableaux de bord."""
import asyncio
import concurrent.futures
import json
import os
import pathlib
import random
import re
import sys
import threading
import time

from . import __version__, history as H
from .catalog import load_catalog
from .engine import Engine
from .emulator import EmulatorLink
from .fakeswitch import FakeSwitch
from .fakeyuzu import FakeYuzu
from .history import History
from .hub import Hub
from .pad import NullPad, PadEngine, PadError, make_backend, make_reader
from .server import Dashboard
from .state import State, user_key
from .switch import SwitchError, SwitchLink
from .twitch import Twitch, TwitchAuth, TwitchError

DEFAULTS = {
    "target": "switch",                       # "switch" (console modifiée) ou "yuzu" (émulateur, stub GDB)
    "emulator": {"gdb_host": "127.0.0.1", "gdb_port": 6543, "pad_backend": "auto", "pad_layout": "position",
                 "passthrough": True, "invalidate_code": True, "halt_mode": "auto"},
    "twitch": {"enabled": True, "client_id": ""},
    "switch": {"host": "192.168.1.50", "port": 6500, "mode": "", "token": ""},
    "dashboard": {"host": "127.0.0.1", "port": 8080},
    "safety": {"max_queue": 10, "max_active": 3, "global_cooldown": 2.0, "require_verified": True,
               "disable_unstable": True, "user_cooldown": 0.0, "max_queue_per_user": 3, "refund_window_seconds": 120},
    "data_dir": "data",
}
STATIC = (pathlib.Path(sys._MEIPASS) / "bridge" / "dashboard") if getattr(sys, "frozen", False) else pathlib.Path(__file__).resolve().parents[1] / "dashboard"
HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.\-]{0,251}[A-Za-z0-9])?$")

# Réglages modifiables depuis l'interface : (section, clé) -> (type, minimum, maximum)
SETTINGS = {
    ("safety", "max_queue"): (int, 1, 50), ("safety", "max_active"): (int, 1, 10),
    ("safety", "global_cooldown"): (float, 0, 60), ("safety", "user_cooldown"): (float, 0, 3600),
    ("safety", "max_queue_per_user"): (int, 1, 20), ("safety", "refund_window_seconds"): (int, 0, 900),
    ("safety", "disable_unstable"): (bool, None, None), ("safety", "require_verified"): (bool, None, None),
    ("switch", "port"): (int, 1, 65535), ("switch", "host"): (str, 1, 253), ("switch", "token"): (str, 0, 64),
    ("switch", "mode"): (str, 0, 10),
    ("emulator", "gdb_host"): (str, 1, 253), ("emulator", "gdb_port"): (int, 1, 65535),
    ("emulator", "pad_backend"): (str, 1, 10), ("emulator", "pad_layout"): (str, 1, 10),
    ("emulator", "passthrough"): (bool, None, None), ("emulator", "invalidate_code"): (bool, None, None),
}


def valid_host(text):
    return bool(HOST_RE.match(text or "")) and " " not in text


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


def save_config(cfg, path):
    """Écrit config.json de façon atomique (le fichier contient le jeton de la console : lisible par vous seul)."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


class App:
    def __init__(self, cfg, simulate=False, demo=False, no_twitch=False, config_path=None):
        self.cfg, self.simulate, self.demo, self.config_path = cfg, simulate, demo, config_path
        self.catalog = load_catalog()
        self.data_dir = pathlib.Path(cfg["data_dir"])
        self.state = State(self.data_dir / "state.json")
        self.history = History(self.data_dir / "history.jsonl")
        self.hub = Hub()
        self.fake = self.fakeyuzu = self.link = self.engine = self.twitch = self.dashboard = self.pad = None
        self.target = "yuzu" if cfg.get("target") == "yuzu" else "switch"
        self.use_twitch = cfg["twitch"]["enabled"] and not simulate and not no_twitch
        self.auth_info = None
        self.switch_status = {"connected": False, "title_id": None, "build_id": None, "game_ok": False, "build_ok": False}
        self.tasks = []
        self.pending = {}                      # id d'entrée -> minuterie de validation Twitch
        self._last_status = None
        self.loop = None
        self._stop = None
        self.started = threading.Event()       # levé quand le pont est prêt (ou a échoué)
        self.start_error = None
        self.latest = {}                       # dernier instantané complet, lu par l'interface graphique

    # -- démarrage / arrêt ---------------------------------------------------------------
    async def run(self):
        try:
            await self._start()
        except Exception as exc:
            self.start_error = exc
            self.started.set()
            raise
        self.started.set()
        try:
            await self._stop.wait()
        finally:
            await self.shutdown()

    async def _start(self):
        self.loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        sw, safety = self.cfg["switch"], self.cfg["safety"]
        emu = self.cfg["emulator"]
        if self.simulate and self.target == "yuzu":
            self.fakeyuzu = FakeYuzu(self.catalog)
            self.pad = PadEngine(NullPad())
            self.link = EmulatorLink(self.catalog, "127.0.0.1", await self.fakeyuzu.start(), pad=self.pad, invalidate_code=emu["invalidate_code"])
            self.hub.log_event("warn", "Mode simulation : faux Yuzu intégré, aucun émulateur réel.")
        elif self.simulate:
            self.fake = FakeSwitch(self.catalog)
            self.link = SwitchLink("127.0.0.1", await self.fake.start(), mode="native")
            self.hub.log_event("warn", "Mode simulation : aucune console réelle, aucun effet dans le jeu.")
        elif self.target == "yuzu":
            pad_error = ""
            try:
                backend = make_backend(emu["pad_backend"], emu["pad_layout"])
                reader = None
                if emu["passthrough"]:
                    try:
                        reader = make_reader(True, emu["pad_layout"], backend)
                    except PadError as exc:
                        self.hub.log_event("warn", f"Manette physique non relayée : {exc}")
                self.pad = PadEngine(backend, reader)
            except PadError as exc:
                pad_error = str(exc)
                self.hub.log_event("warn", f"Manette virtuelle indisponible : {exc}. Les effets « manette » seront refusés.")
            self.link = EmulatorLink(self.catalog, emu["gdb_host"], emu["gdb_port"], pad=self.pad, pad_error=pad_error,
                                     invalidate_code=emu["invalidate_code"], halt_mode=emu.get("halt_mode", "auto"))
        else:
            self.link = SwitchLink(sw["host"], sw["port"], mode=sw.get("mode") or None, token=sw.get("token", ""))
        self.engine = Engine(self.catalog, self.link, self.hub, self.state, max_queue=safety["max_queue"],
                             max_active=safety["max_active"], global_cooldown=safety["global_cooldown"],
                             require_verified=safety["require_verified"] and not self.simulate,
                             disable_unstable=safety["disable_unstable"], user_cooldown=safety["user_cooldown"],
                             max_queue_per_user=safety["max_queue_per_user"])
        self.engine.listener = self._on_engine_event
        if not self.state.cc_enabled:
            self.engine.paused = True
            self.hub.log_event("warn", "Crowd Control est désactivé (réglage conservé de la dernière session)")
        self.engine.start()
        d = self.cfg["dashboard"]
        self.dashboard = Dashboard(d["host"], d["port"], self.hub, STATIC, self.snapshot, self.command)
        port = await self.dashboard.start()
        self.hub.log_event("info", f"Page web : http://127.0.0.1:{port}   (overlay OBS : http://127.0.0.1:{port}/overlay)")
        self.tasks = [asyncio.create_task(self._monitor_switch()), asyncio.create_task(self._push_state())]
        if self.pad:
            self.tasks.append(asyncio.create_task(self.pad.run()))
        if self.use_twitch:
            self.tasks.append(asyncio.create_task(self._run_twitch()))
        if self.demo:
            self.tasks.append(asyncio.create_task(self._demo_viewers()))

    def request_stop(self):
        """Peut être appelé depuis n'importe quel thread."""
        if self.loop and self._stop:
            try:
                self.loop.call_soon_threadsafe(self._stop.set)
            except RuntimeError:                                 # boucle déjà fermée : le pont est déjà arrêté
                pass

    async def shutdown(self):
        for t in self.tasks:
            t.cancel()
        for handle in list(self.pending.values()):
            handle.cancel()
        await self._finalize_all()                               # les actions appliquées sont validées chez Twitch
        try:
            if self.link and self.link.connected:
                self.engine.paused = True
                await self.link.click_cancel()
                fixed = await self.engine.restore_all()
                self.hub.log_event("info", f"Arrêt : {fixed} patch(s) remis à l'état d'origine")
        except SwitchError:
            pass
        if self.link:
            await self.link.close()
        if self.pad:
            self.pad.close()
        if self.dashboard:
            await self.dashboard.stop()
        if self.fake:
            await self.fake.stop()
        if self.fakeyuzu:
            await self.fakeyuzu.stop()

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
                what = "Émulateur" if self.target == "yuzu" else "Console"
                msgs = {"ready": f"{what} prêt : Tears of the Kingdom 1.4.3 détecté",
                        "wrong": f"Jeu ou version non reconnus (titre {status[1] if len(status) > 1 else ''}, build {status[2] if len(status) > 2 else ''})",
                        "down": f"{what} injoignable : {status[1] if len(status) > 1 else ''}"}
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

    # -- échanges de points : historique, blocage, remboursement ------------------------------
    @property
    def refund_window(self):
        return int(self.cfg["safety"].get("refund_window_seconds", 120))

    async def on_redemption(self, ev):
        eid = self.state.rewards.get(ev["reward_id"])
        if not eid:
            return                                              # récompense qui n'est pas la nôtre
        eff = self.engine.effects.get(eid)
        key = user_key(ev.get("login") or ev["user"])
        uid = ev.get("user_id", "")
        entry = self.history.add(user=ev["user"], user_key=key, user_id=uid, effect=eid, name=eff["name"] if eff else eid,
                                 cost=ev.get("cost") or (eff["cost"] if eff else 0), source="twitch",
                                 redemption_id=ev["id"], reward_id=ev["reward_id"])
        if self.state.is_blocked(key, uid):                     # spectateur bloqué : rien n'arrive au jeu, remboursement immédiat
            self.state.remember_id(key, uid)
            self.hub.log_event("warn", f"{ev['user']} est bloqué : « {entry['name']} » remboursé automatiquement")
            await self._refund_now(entry, H.BLOCKED, "spectateur bloqué")
            return
        result = await self.submit_for(entry, ev["user"], "twitch")
        if not result["ok"]:
            await self._refund_now(entry, H.REFUSED, result["reason"])

    async def submit_for(self, entry, viewer, source):
        """Envoie une entrée d'historique au moteur ; le retour du moteur met l'historique et Twitch à jour."""
        eid = entry["id"]

        async def done(status):
            await self._job_done(eid, status)

        meta = {"user_key": entry["user_key"], "entry_id": eid}
        result = await self.engine.submit(entry["effect"], viewer, source, manual=(source != "twitch"), on_done=done, meta=meta)
        if result["ok"]:
            self.history.update(eid, job=result["job"])
        return result

    async def _job_done(self, eid, status):
        entry = self.history.get(eid)
        if entry is None:
            return
        if status == "fulfilled":
            if entry["redemption_id"] and self.twitch and self.refund_window > 0:
                until = time.time() + self.refund_window
                self.history.update(eid, status=H.ACTIVE, refundable_until=until)
                self._schedule_finalize(eid, self.refund_window)
            else:
                self.history.update(eid, status=H.ACTIVE, refundable_until=None)
                if entry["redemption_id"] and self.twitch:
                    await self._finalize(eid)
            return
        if entry["status"] in (H.REFUNDED, H.BLOCKED):           # déjà traité (remboursement manuel)
            return
        if self.engine.paused:
            await self._refund_now(entry, H.REFUNDED, "Crowd Control désactivé")
        else:
            await self._refund_now(entry, H.FAILED, self.engine.last_error or "refusé par le moteur")

    def _on_engine_event(self, kind, job=None, meta=None):
        eid = (meta or {}).get("entry_id")
        entry = self.history.get(eid) if eid else None
        if entry is None:
            return
        if kind == "applied":
            self.history.update(eid, job=job)
        elif kind == "ended" and entry["status"] == H.ACTIVE:
            self.history.update(eid, status=H.ENDED, ended_ts=time.time())
        elif kind == "stopped" and entry["status"] in (H.QUEUED, H.ACTIVE, H.ENDED):
            self.history.update(eid, ended_ts=time.time())

    async def _refund_now(self, entry, status, detail):
        """Annule l'échange chez Twitch (points rendus) et note le motif dans l'historique."""
        self.history.update(entry["id"], status=status, detail=detail, refundable_until=None)
        self._cancel_finalize(entry["id"])
        if entry["redemption_id"] and self.twitch:
            try:
                await self.twitch.set_redemption(entry["redemption_id"], entry["reward_id"], "CANCELED")
            except TwitchError as exc:
                self.history.update(entry["id"], detail=f"{detail} (remboursement Twitch impossible : {exc})")
                self.hub.log_event("error", f"remboursement impossible pour {entry['user']} : {exc}")

    def _schedule_finalize(self, eid, delay):
        self._cancel_finalize(eid)
        self.pending[eid] = self.loop.call_later(delay, lambda: asyncio.ensure_future(self._finalize(eid)))

    def _cancel_finalize(self, eid):
        handle = self.pending.pop(eid, None)
        if handle:
            handle.cancel()

    async def _finalize(self, eid):
        """Fin de la fenêtre de remboursement : l'échange passe à « validé » chez Twitch (plus remboursable)."""
        self.pending.pop(eid, None)
        entry = self.history.get(eid)
        if entry is None or entry["status"] not in (H.ACTIVE, H.ENDED) or not (entry["redemption_id"] and self.twitch):
            return
        try:
            await self.twitch.set_redemption(entry["redemption_id"], entry["reward_id"], "FULFILLED")
            self.history.update(eid, status=H.VALIDATED, refundable_until=None)
        except TwitchError as exc:
            self.history.update(eid, refundable_until=None, detail=f"validation Twitch impossible : {exc}")

    async def _finalize_all(self):
        for e in list(self.history.entries.values()):
            if e["status"] in (H.ACTIVE, H.ENDED) and e["refundable_until"] and e["redemption_id"] and self.twitch:
                try:
                    await asyncio.wait_for(self._finalize(e["id"]), 5)
                except Exception:
                    pass

    def is_refundable(self, e):
        if not (e["redemption_id"] and self.twitch):
            return False
        if e["status"] == H.QUEUED:
            return True
        return e["status"] in (H.ACTIVE, H.ENDED) and bool(e["refundable_until"]) and time.time() < e["refundable_until"]

    async def refund_entry(self, eid):
        """Bouton « Rembourser » : points rendus au spectateur, effet arrêté s'il est encore actif."""
        e = self.history.get(eid)
        if e is None:
            raise ValueError("entrée inconnue")
        if e["status"] in (H.REFUNDED, H.REFUSED, H.BLOCKED, H.FAILED):
            raise ValueError("déjà remboursé ou refusé : rien à rendre")
        if not e["redemption_id"] or not self.twitch:
            raise ValueError("cette action ne vient pas d'un échange de points Twitch")
        if not self.is_refundable(e):
            raise ValueError("Twitch ne permet plus le remboursement : la demande est déjà validée")
        try:
            await self.twitch.set_redemption(e["redemption_id"], e["reward_id"], "CANCELED")
        except TwitchError as exc:
            raise ValueError(f"remboursement refusé par Twitch : {exc}") from exc
        self._cancel_finalize(eid)
        self.history.update(eid, status=H.REFUNDED, detail="remboursé par le streamer", refundable_until=None)
        if e.get("job"):
            await self.engine.stop_job(e["job"])
        self.hub.log_event("info", f"{e['user']} remboursé de « {e['name']} » ({e['cost']} points)")

    async def block_user(self, login, cancel_active=True, note=""):
        key = user_key(login)
        uid = next((e["user_id"] for e in reversed(list(self.history.entries.values())) if e["user_key"] == key and e["user_id"]), "")
        key = self.state.block(login, uid, note)
        self.hub.log_event("warn", f"{key} est bloqué : ses prochains échanges seront remboursés automatiquement")
        if cancel_active:
            await self.engine.cancel_user(key)
            for e in list(self.history.entries.values()):
                if e["user_key"] == key and self.is_refundable(e):
                    try:
                        await self.refund_entry(e["id"])
                    except ValueError as exc:
                        self.hub.log_event("warn", f"remboursement de {key} : {exc}")
        return key

    async def sync_rewards(self):
        tw = self.twitch
        if not tw or not tw.user_id:
            raise TwitchError("Twitch n'est pas connecté")
        existing = {r["id"]: r for r in await tw.list_rewards()}
        by_effect = {eid: rid for rid, eid in self.state.rewards.items()}
        for eid, e in self.engine.effects.items():
            if e["kind"] == "planned":
                continue
            eligible = self.engine.is_enabled(eid) and self.engine.is_verified(eid) and not (self.engine.disable_unstable and e.get("unstable"))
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

    # -- commandes (page web et interface graphique) --------------------------------------------
    async def command(self, msg):
        cmd, eid = msg.get("cmd"), msg.get("effect")
        if eid is not None and eid not in self.engine.effects:
            raise ValueError("effet inconnu")
        if cmd == "trigger":
            entry = self.history.add(user="streamer (test)", user_key="", effect=eid, name=self.engine.effects[eid]["name"],
                                     cost=0, source="dashboard")
            result = await self.submit_for(entry, "streamer (test)", "dashboard")
            if not result["ok"]:
                self.history.update(entry["id"], status=H.REFUSED, detail=result["reason"])
                raise ValueError(result["reason"])
        elif cmd in ("panic", "master"):
            on = bool(msg.get("value")) if cmd == "master" else False
            self.state.set_cc_enabled(on)
            if on:
                self.engine.resume()
                self.hub.log_event("info", "Crowd Control activé")
            else:
                await self.engine.panic("Crowd Control désactivé" if cmd == "master" else "arrêt d'urgence")
            await self._safe_sync()
        elif cmd == "resume":
            self.state.set_cc_enabled(True)
            self.engine.resume()
            self.hub.log_event("info", "Crowd Control activé")
            await self._safe_sync()
        elif cmd == "toggle":
            self.state.set_enabled(eid, bool(msg.get("value")))
            await self._safe_sync()
        elif cmd == "verify":
            self.state.set_verified(eid, bool(msg.get("value")))
            await self._safe_sync()
        elif cmd == "refund":
            await self.refund_entry(int(msg.get("entry")))
        elif cmd == "block_user":
            await self.block_user(str(msg.get("login", "")), bool(msg.get("cancel_active", True)), str(msg.get("note", "")))
        elif cmd == "unblock_user":
            self.state.unblock(str(msg.get("login", "")))
        elif cmd == "set_settings":
            await self.apply_settings(msg.get("values") or {})
        elif cmd == "export_history":
            n = self.history.export_csv(str(msg.get("path")))
            self.hub.log_event("info", f"Historique exporté : {n} lignes")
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
        self.latest = self.snapshot(full=True)
        self.hub.broadcast({"t": "state", "d": self.snapshot()})

    async def apply_settings(self, values):
        """Valide, applique en direct et enregistre dans config.json."""
        clean = {}
        for dotted, raw in values.items():
            section, _, key = dotted.partition(".")
            spec = SETTINGS.get((section, key))
            if spec is None:
                raise ValueError(f"réglage inconnu : {dotted}")
            typ, lo, hi = spec
            if typ is bool:
                val = bool(raw)
            elif typ is str:
                val = str(raw).strip()
                if not (lo <= len(val) <= hi):
                    raise ValueError(f"{dotted} : longueur invalide")
                if dotted == "switch.host" and not valid_host(val):
                    raise ValueError("adresse IP ou nom d'hôte invalide")
                if dotted == "switch.mode" and val not in ("", "native", "botbase"):
                    raise ValueError("mode : native ou botbase")
                if dotted == "emulator.gdb_host" and not valid_host(val):
                    raise ValueError("adresse de l'émulateur invalide")
                if dotted == "emulator.pad_backend" and val not in ("auto", "uinput", "vigem", "none"):
                    raise ValueError("manette virtuelle : auto, uinput, vigem ou none")
                if dotted == "emulator.pad_layout" and val not in ("position", "label"):
                    raise ValueError("disposition des boutons : position ou label")
                if dotted == "switch.token" and (" " in val or '"' in val):
                    raise ValueError("le jeton ne doit contenir ni espace ni guillemet")
            else:
                try:
                    val = typ(raw)
                except (TypeError, ValueError):
                    raise ValueError(f"{dotted} : nombre attendu") from None
                if not (lo <= val <= hi):
                    raise ValueError(f"{dotted} : entre {lo} et {hi}")
            clean[(section, key)] = val
        for (section, key), val in clean.items():
            self.cfg[section][key] = val
        s, e = self.cfg["safety"], self.engine
        e.max_queue, e.max_active, e.global_cooldown = s["max_queue"], s["max_active"], s["global_cooldown"]
        e.user_cooldown, e.max_queue_per_user = s["user_cooldown"], s["max_queue_per_user"]
        e.disable_unstable, e.require_verified = s["disable_unstable"], s["require_verified"] and not self.simulate
        if any(sec == "emulator" and key.startswith("gdb_") for sec, key in clean) and self.target == "yuzu" and not self.simulate:
            self.link.host, self.link.port = self.cfg["emulator"]["gdb_host"], self.cfg["emulator"]["gdb_port"]
            await self.link.close()
            self.hub.log_event("info", f"Émulateur : stub GDB {self.link.host}:{self.link.port}")
        if any(sec == "emulator" and key.startswith(("pad_", "passthrough")) for sec, key in clean):
            self.hub.log_event("info", "Réglages de la manette virtuelle enregistrés : effectifs au prochain lancement")
        if any(sec == "switch" for sec, _ in clean) and self.target == "switch" and not self.simulate:
            sw = self.cfg["switch"]
            self.link.host, self.link.port, self.link.token = sw["host"], sw["port"], sw.get("token", "")
            self.link.mode = sw.get("mode") or ("botbase" if sw["port"] == 6000 else "native")
            self.link.native = self.link.mode == "native"
            await self.link.close()                              # la boucle de surveillance se reconnecte avec les nouveaux réglages
            self.hub.log_event("info", f"Console : nouvelle adresse {sw['host']}:{sw['port']}")
        if self.config_path:
            save_config(self.cfg, self.config_path)
        if any(k in ("disable_unstable", "require_verified") for _, k in clean):
            await self._safe_sync()

    async def _safe_sync(self):
        if self.twitch and self.twitch.user_id:
            try:
                await self.sync_rewards()
            except TwitchError as exc:
                self.hub.log_event("error", f"Twitch : {exc}")

    # -- état ------------------------------------------------------------------------------
    def snapshot(self, full=False):
        rewarded = set(self.state.rewards.values())
        effects = []
        for e in self.catalog["effects"]:
            eid = e["id"]
            enabled, verified = self.engine.is_enabled(eid), self.engine.is_verified(eid)
            effects.append({"id": eid, "name": e["name"], "category": e["category"], "cost": e["cost"], "kind": e["kind"],
                            "risk": e["risk"], "duration": e["duration_seconds"], "cooldown": e["cooldown_seconds"],
                            "description": e["description"], "enabled": enabled, "verified": verified,
                            "reward": eid in rewarded, "planned": e["kind"] == "planned",
                            "unstable": bool(e.get("unstable")), "unstable_reason": e.get("unstable_reason", "")})
        snap = {"server_time": time.time(), "version": __version__, "simulate": self.simulate, "master": self.state.cc_enabled,
                "target": self.target,
                "twitch": {"enabled": self.use_twitch, "connected": bool(self.twitch and self.twitch.connected),
                           "login": self.twitch.login if self.twitch else None, "auth": self.auth_info},
                "switch": self.switch_status, "game": self.catalog["game"], "engine": self.engine.snapshot(),
                "effects": effects, "chat": list(self.hub.chat)[-30:], "log": list(self.hub.log)[-60:]}
        if full:
            hist = self.history.recent(300)
            for h in hist:
                h["refundable"] = self.is_refundable(h)
            sw = self.cfg["switch"]
            snap.update(history=hist, blocked=self.state.blocked_list(), user_stats=self.history.user_stats(),
                        settings={"switch.host": sw["host"], "switch.port": sw["port"], "switch.token": sw.get("token", ""),
                                  "switch.mode": sw.get("mode", ""), **{f"safety.{k}": v for k, v in self.cfg["safety"].items()},
                                  **{f"emulator.{k}": v for k, v in self.cfg["emulator"].items()}},
                        link_version=getattr(self.link, "version", ""), twitch_ready=bool(self.twitch and self.twitch.user_id))
        return snap

    async def _push_state(self):
        tick = 0
        while True:
            await asyncio.sleep(0.5)
            tick += 1
            self.latest = self.snapshot(full=True)
            if self.hub.clients and tick % 2 == 0:
                self.hub.broadcast({"t": "state", "d": self.snapshot()})

    async def _demo_viewers(self):
        names = ["Moblin42", "KorokFan", "ZonaiBot", "HylianChef", "Riju_Main"]
        while True:
            await asyncio.sleep(random.uniform(5, 9))
            ok = [e for e in self.catalog["effects"] if e["kind"] != "planned" and e["risk"] != "high"]
            e, who = random.choice(ok), random.choice(names)
            self.hub.chat_event(who, f"je dépense mes points pour « {e['name']} » !", "#9b8cf0")
            entry = self.history.add(user=who, user_key=user_key(who), effect=e["id"], name=e["name"], cost=e["cost"], source="demo")
            if self.state.is_blocked(user_key(who)):
                self.history.update(entry["id"], status=H.BLOCKED, detail="spectateur bloqué")
                continue
            result = await self.submit_for(entry, who, "demo")
            if not result["ok"]:
                self.history.update(entry["id"], status=H.REFUSED, detail=result["reason"])


class AppRunner:
    """Fait tourner le pont dans un thread à part : le thread principal appartient à l'interface graphique."""

    def __init__(self, app):
        self.app = app
        self.thread = None

    def start(self, timeout=20):
        def target():
            try:
                asyncio.run(self.app.run())
            except BaseException as exc:                         # affichage par le lanceur, jamais d'échec silencieux
                if self.app.start_error is None:
                    self.app.start_error = exc
            finally:
                self.app.started.set()

        self.thread = threading.Thread(target=target, name="totk-cc-bridge", daemon=True)
        self.thread.start()
        if not self.app.started.wait(timeout):
            raise RuntimeError("le pont n'a pas démarré à temps")
        if self.app.start_error:
            raise RuntimeError(f"le pont n'a pas pu démarrer : {self.app.start_error}")

    def call(self, msg):
        """Envoie une commande au pont. Retourne un Future (résultat ou exception ValueError/TwitchError)."""
        if not self.app.loop or not self.thread.is_alive():
            f = concurrent.futures.Future()
            f.set_exception(RuntimeError("le pont est arrêté"))
            return f
        return asyncio.run_coroutine_threadsafe(self.app.command(msg), self.app.loop)

    @property
    def latest(self):
        return self.app.latest

    def stop(self, timeout=10):
        self.app.request_stop()
        if self.thread:
            self.thread.join(timeout)
