"""Moteur d'effets : file d'attente, cooldowns, groupes d'exclusion, durées, retour à l'état d'origine."""
import asyncio
import collections
import itertools
import math
import struct
import time

from .catalog import build_sequence, f32_bytes, patch_bytes, pointer_chain
from .switch import SwitchError


def apply_filter(value, f):
    value *= f.get("scale_pos", 1.0) if value > 0 else f.get("scale_neg", 1.0)
    return max(f.get("min", -math.inf), min(f.get("max", math.inf), value))


class Job:
    _ids = itertools.count(1)

    def __init__(self, effect, viewer, source, manual=False, on_done=None, meta=None):
        self.id = next(Job._ids)
        self.effect, self.viewer, self.source, self.manual = effect, viewer, source, manual
        self.on_done = on_done              # coroutine(status) : "fulfilled" ou "canceled"
        self.meta = meta or {}              # user_key, entry_id... (utilisé par l'application)
        self.queued_at = time.time()


class Engine:
    def __init__(self, catalog, link, hub, state, *, max_queue=10, max_active=3, min_gap=0.4,
                 global_cooldown=2.0, require_verified=True, disable_unstable=False, user_cooldown=0.0,
                 max_queue_per_user=3):
        self.catalog, self.link, self.hub, self.state = catalog, link, hub, state
        self.disable_unstable, self.user_cooldown, self.max_queue_per_user = disable_unstable, user_cooldown, max_queue_per_user
        self.listener = None                # fonction(kind, **info) : "applied", "ended", "stopped"
        self.user_last = {}                 # clé du spectateur -> dernier effet accepté
        self.effects = {e["id"]: e for e in catalog["effects"]}
        self.pointers = catalog["pointers"]
        self.max_queue, self.max_active, self.min_gap = max_queue, max_active, min_gap
        self.global_cooldown, self.require_verified = global_cooldown, require_verified
        self.queue = collections.deque()
        self.active = {}                    # job.id -> dict
        self.cooldowns = {}                 # effect id -> timestamp de fin
        self.next_global = 0.0
        self.paused = False
        self.ready = False                  # mis à jour par l'application (titre + build vérifiés)
        self.last_error = ""
        self._wake = asyncio.Event()
        self._worker = None
        self._filter_task = None
        self._addr_cache = {}
        self.calibration = {"on": False, "value": None, "addr": None}
        self._calib_task = None

    # -- règles d'acceptation -------------------------------------------------------------
    def is_enabled(self, eid):
        e = self.effects[eid]
        return self.state.enabled(eid, e["enabled"])

    def is_verified(self, eid):
        return self.state.is_verified(eid)

    def _emit(self, kind, **info):
        if self.listener:
            try:
                self.listener(kind, **info)
            except Exception as exc:                          # l'observateur ne doit jamais gêner le jeu
                self.hub.log_event("error", f"observateur d'événements : {exc}")

    def check(self, eid, manual, user_key=None):
        e = self.effects.get(eid)
        if e is None:
            return "effet inconnu"
        if e["kind"] == "planned":
            return "effet planifié, non implémenté"
        if self.disable_unstable and e.get("unstable"):
            return "commande instable désactivée"
        if self.paused:
            return "récompenses en pause"
        if not self.ready:
            return "console non prête (jeu ou version incorrecte)"
        if not manual:
            if not self.is_enabled(eid):
                return "effet désactivé"
            if self.require_verified and not self.is_verified(eid):
                return "effet non validé par le streamer"
        now = time.time()
        if self.cooldowns.get(eid, 0) > now:
            return f"recharge en cours ({int(self.cooldowns[eid] - now) + 1} s)"
        if now < self.next_global:
            return "trop de demandes à la suite"
        if len(self.queue) >= self.max_queue:
            return "file d'attente pleine"
        if user_key and not manual:
            if self.user_cooldown > 0 and now - self.user_last.get(user_key, 0) < self.user_cooldown:
                return f"ce spectateur doit attendre {int(self.user_cooldown - (now - self.user_last[user_key])) + 1} s"
            if sum(1 for j in self.queue if j.meta.get("user_key") == user_key) >= self.max_queue_per_user:
                return "trop de demandes en attente pour ce spectateur"
        return None

    async def submit(self, eid, viewer, source, manual=False, on_done=None, meta=None):
        user_key = (meta or {}).get("user_key")
        reason = self.check(eid, manual, user_key)
        if reason:
            self.hub.log_event("warn", f"{eid} refusé pour {viewer} : {reason}")
            return {"ok": False, "reason": reason}
        e = self.effects[eid]
        job = Job(e, viewer, source, manual, on_done, meta)
        if user_key:
            self.user_last[user_key] = time.time()
        self.cooldowns[eid] = time.time() + max(e["cooldown_seconds"], e["duration_seconds"])
        self.next_global = time.time() + self.global_cooldown
        self.queue.append(job)
        self.hub.log_event("info", f"{e['name']} mis en file par {viewer}")
        self._wake.set()
        return {"ok": True, "job": job.id}

    # -- exécution -----------------------------------------------------------------------
    def start(self):
        self._worker = asyncio.create_task(self._run_worker())

    async def _run_worker(self):
        while True:
            await self._wake.wait()
            self._wake.clear()
            while not self.paused:
                job = self._next_runnable()
                if job is None:
                    break
                self.queue.remove(job)
                await self._execute(job)
                await asyncio.sleep(self.min_gap)

    def _next_runnable(self):
        groups = {a["effect"].get("group") for a in self.active.values() if a["effect"].get("group")}
        timed = sum(1 for a in self.active.values() if a["ends"])
        for job in self.queue:
            g = job.effect.get("group")
            if g and g in groups:
                continue
            if job.effect["duration_seconds"] > 0 and timed >= self.max_active:
                continue
            return job
        return None

    async def _finish(self, job, status, message=None):
        if message:
            self.hub.log_event("error" if status == "canceled" else "info", message)
        if job.on_done:
            try:
                await job.on_done(status)
            except Exception as exc:                        # un échec Twitch ne doit pas bloquer le jeu
                self.hub.log_event("error", f"mise à jour Twitch impossible : {exc}")

    async def _execute(self, job):
        e = job.effect
        try:
            kind = e["kind"]
            runner = {"patch": self._do_patch, "buttons": self._do_sequence, "stick": self._do_sequence,
                      "memory_filter": self._do_filter, "memory_write": self._do_write}[kind]
            ends, run_ms = await runner(job)
        except (SwitchError, RuntimeError) as exc:
            self.last_error = str(exc)
            self.cooldowns.pop(e["id"], None)
            await self._finish(job, "canceled", f"{e['name']} annulé : {exc}")
            return
        now = time.time()
        rec = {"job": job.id, "effect": e, "viewer": job.viewer, "started": now, "meta": job.meta,
               "ends": ends, "short_until": now + run_ms / 1000 if run_ms else None}
        self.active[job.id] = rec
        if e["kind"] == "memory_filter" and not getattr(self.link, "native", False):
            self._ensure_filter_loop()
        asyncio.create_task(self._expire(rec))
        self._emit("applied", job=job.id, meta=job.meta)
        await self._finish(job, "fulfilled", f"{e['name']} appliqué ({job.viewer})")

    async def _expire(self, rec):
        e = rec["effect"]
        end = rec["ends"] or rec["short_until"]
        await asyncio.sleep(max(0.0, (end or time.time()) - time.time()))
        if rec["job"] not in self.active:
            return
        try:
            if e["kind"] == "patch":
                await self._revert_patch(e)
            elif e["kind"] == "memory_filter" and getattr(self.link, "native", False):
                await self.link.filter_stop(rec["job"])
        except SwitchError as exc:
            self.hub.log_event("error", f"retour à l'état d'origine impossible pour {e['id']} : {exc}")
        self.active.pop(rec["job"], None)
        self.hub.log_event("info", f"{e['name']} terminé")
        self._emit("ended", job=rec["job"], meta=rec["meta"])
        self._wake.set()

    # -- patchs de code ------------------------------------------------------------------
    async def _do_patch(self, job):
        e = job.effect
        for p in e["patches"]:
            off = int(p["offset"], 16)
            current = await self.link.peek_main(off, 4)
            if current not in (patch_bytes(p["restore"]), patch_bytes(p["apply"])):
                raise RuntimeError(f"octets inattendus à main+{off:#x} ({current.hex().upper()}) : mauvaise version "
                                   "du jeu ou autre cheat actif ?")
        ttl = int((e["duration_seconds"] + 3) * 1000)          # filet de sécurité côté console (mode natif)
        applied = []
        try:
            for p in e["patches"]:
                await self.link.poke_main(int(p["offset"], 16), patch_bytes(p["apply"]), ttl)
                applied.append(p)
        except SwitchError:
            for p in reversed(applied):                          # écriture partielle : on défait ce qui a été fait
                try:
                    await self.link.poke_main(int(p["offset"], 16), patch_bytes(p["restore"]))
                except SwitchError:
                    pass
            raise
        return time.time() + e["duration_seconds"], 0

    async def _revert_patch(self, e):
        for p in reversed(e["patches"]):                         # le branchement d'abord, la cave de code ensuite
            await self.link.poke_main(int(p["offset"], 16), patch_bytes(p["restore"]))

    # -- boutons et sticks ---------------------------------------------------------------
    async def _do_sequence(self, job):
        seq, run_ms = build_sequence(job.effect)
        await self.link.click_seq(seq)
        return None, run_ms

    # -- mémoire (pointeurs) ---------------------------------------------------------------
    async def _resolve(self, pid, max_age=2.0):
        cached = self._addr_cache.get(pid)
        if cached and time.time() - cached[1] < max_age:
            return cached[0]
        addr = await self.link.pointer_all(pointer_chain(self.pointers[pid]))
        self._addr_cache[pid] = (addr, time.time())
        return addr

    async def _read_f32(self, pid):
        addr = await self._resolve(pid)
        return addr, struct.unpack("<f", await self.link.peek_abs(addr, 4))[0]

    async def _do_write(self, job):
        e = job.effect
        for _ in range(e["repeat"]):
            addr, v = await self._read_f32(e["pointer"])
            if not math.isfinite(v) or abs(v) > 200:
                raise RuntimeError("valeur du pointeur incohérente (jeu en chargement ?)")
            await self.link.poke_abs(addr, f32_bytes(e["value"]))
            await asyncio.sleep(e["interval_ms"] / 1000)
        return None, e["repeat"] * e["interval_ms"]

    async def _do_filter(self, job):
        e = job.effect
        if getattr(self.link, "native", False):
            f = e["filter"]                                   # la console applique le filtre elle-même, à son rythme
            await self.link.filter_start(job.id, e["duration_seconds"] * 1000 + 1500, e.get("tick_hz", 15),
                                         pointer_chain(self.pointers[e["pointer"]]), f.get("min", -1e9), f.get("max", 1e9),
                                         f.get("scale_pos", 1.0), f.get("scale_neg", 1.0))
            return time.time() + e["duration_seconds"], 0
        await self._read_f32(e["pointer"])                    # échoue tout de suite si la chaîne est invalide
        return time.time() + e["duration_seconds"], 0

    def _ensure_filter_loop(self):
        if self._filter_task is None or self._filter_task.done():
            self._filter_task = asyncio.create_task(self._filters_loop())

    async def _filters_loop(self):
        errors, idle = 0, 0
        while True:
            filters = [a for a in self.active.values() if a["effect"]["kind"] == "memory_filter"]
            if not filters:
                idle += 1
                if idle > 10:
                    return
                await asyncio.sleep(0.1)
                continue
            idle = 0
            for a in filters:
                e = a["effect"]
                try:
                    addr, v = await self._read_f32(e["pointer"])
                    if math.isfinite(v) and abs(v) <= 200:
                        new = apply_filter(v, e["filter"])
                        if abs(new - v) > 1e-3:
                            await self.link.poke_abs(addr, f32_bytes(new))
                    errors = 0
                except SwitchError as exc:
                    errors += 1
                    self._addr_cache.clear()
                    if errors >= 5:
                        self.hub.log_event("error", f"{e['name']} interrompu : {exc}")
                        self.active.pop(a["job"], None)
                        errors = 0
            await asyncio.sleep(1 / max(a["effect"].get("tick_hz", 15) for a in filters))

    # -- calibration ---------------------------------------------------------------------
    def calibrate(self, on):
        self.calibration["on"] = on
        if on and (self._calib_task is None or self._calib_task.done()):
            self._calib_task = asyncio.create_task(self._calib_loop())

    async def _calib_loop(self):
        while self.calibration["on"]:
            try:
                addr, v = await self._read_f32("link_vy")
                self.calibration.update(value=round(v, 4), addr=f"{addr:#x}", error=None)
            except SwitchError as exc:
                self.calibration.update(value=None, error=str(exc))
                self._addr_cache.clear()
            await asyncio.sleep(0.2)

    # -- annulation ciblée : remboursement manuel, spectateur bloqué ------------------------------
    async def stop_job(self, job_id):
        """Arrête un effet précis, qu'il soit en file ou actif, et remet le jeu en ordre. Retourne True si trouvé."""
        for job in list(self.queue):
            if job.id == job_id:
                self.queue.remove(job)
                self.cooldowns.pop(job.effect["id"], None)
                self._emit("stopped", job=job_id, meta=job.meta)
                return True
        rec = self.active.pop(job_id, None)
        if rec is None:
            return False
        e = rec["effect"]
        try:
            if e["kind"] == "patch":
                await self._revert_patch(e)
            elif e["kind"] == "memory_filter" and getattr(self.link, "native", False):
                await self.link.filter_stop(job_id)
        except SwitchError as exc:
            self.hub.log_event("error", f"arrêt de {e['id']} impossible : {exc}")
        self.cooldowns.pop(e["id"], None)
        self.hub.log_event("info", f"{e['name']} arrêté")
        self._emit("stopped", job=job_id, meta=rec["meta"])
        self._wake.set()
        return True

    async def cancel_user(self, user_key):
        """Annule tout ce qu'un spectateur a en file ou en cours. Retourne la liste des identifiants arrêtés."""
        ids = [j.id for j in self.queue if j.meta.get("user_key") == user_key]
        ids += [jid for jid, a in self.active.items() if a["meta"].get("user_key") == user_key]
        for jid in ids:
            await self.stop_job(jid)
        return ids

    # -- arrêt d'urgence et restauration ---------------------------------------------------
    async def restore_all(self):
        """Remet à l'état d'origine tous les offsets du catalogue qui portent encore un patch appliqué."""
        fixed = 0
        for e in self.effects.values():
            if e["kind"] != "patch":
                continue
            for p in reversed(e["patches"]):
                off = int(p["offset"], 16)
                current = await self.link.peek_main(off, 4)
                if current == patch_bytes(p["apply"]) and current != patch_bytes(p["restore"]):
                    await self.link.poke_main(off, patch_bytes(p["restore"]))
                    fixed += 1
        return fixed

    async def panic(self, reason="arrêt d'urgence"):
        self.paused = True
        canceled = list(self.queue)
        self.queue.clear()
        for job in canceled:
            self.cooldowns.pop(job.effect["id"], None)
            self._emit("stopped", job=job.id, meta=job.meta)
            await self._finish(job, "canceled")
        for jid, rec in list(self.active.items()):
            self._emit("stopped", job=jid, meta=rec["meta"])
        self.active.clear()
        self.calibration["on"] = False
        try:
            if self.link.connected:
                await self.link.click_cancel()
                await self.link.stick_neutral()
                if getattr(self.link, "native", False):
                    await self.link.filter_stop_all()
                fixed = await self.restore_all()
                self.hub.log_event("warn", f"{reason} : {len(canceled)} demande(s) remboursée(s), {fixed} patch(s) annulé(s)")
        except SwitchError as exc:
            self.hub.log_event("error", f"{reason} : la console n'a pas répondu ({exc})")

    def resume(self):
        self.paused = False
        self._wake.set()

    # -- état pour le tableau de bord --------------------------------------------------------
    def snapshot(self):
        now = time.time()
        return {
            "paused": self.paused, "ready": self.ready, "disable_unstable": self.disable_unstable,
            "queue": [{"id": j.id, "effect": j.effect["id"], "name": j.effect["name"], "viewer": j.viewer}
                      for j in self.queue],
            "active": [{"id": a["job"], "effect": a["effect"]["id"], "name": a["effect"]["name"],
                        "viewer": a["viewer"], "started": a["started"],
                        "ends": a["ends"] or a["short_until"]} for a in self.active.values()],
            "cooldowns": {k: round(v - now, 1) for k, v in self.cooldowns.items() if v > now},
            "calibration": self.calibration,
        }
