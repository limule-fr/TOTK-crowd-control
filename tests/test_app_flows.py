"""Parcours complets du pont : échange de points -> effet -> historique -> remboursement / blocage / interrupteur général."""
import asyncio
import json
import pathlib
import tempfile
import time
import unittest

from _helpers import ROOT  # noqa: F401
from totk_cc import history as H
from totk_cc.app import App, AppRunner, load_config
from totk_cc.catalog import patch_bytes
from totk_cc.history import History
from totk_cc.state import State
from totk_cc.twitch import TwitchError


class FakeTwitch:
    user_id, login, connected = "1", "streamer", True

    def __init__(self, rewards):
        self.calls, self.fail, self.rewards, self.visibility = [], False, rewards, {}

    async def set_redemption(self, rid, reward_id, status):
        if self.fail:
            raise TwitchError("Twitch indisponible")
        self.calls.append((rid, status))

    async def list_rewards(self):                                              # les récompenses existent déjà chez Twitch
        return [{"id": rid, "is_enabled": self.visibility.get(rid, True)} for rid in self.rewards]

    async def set_reward_enabled(self, rid, enabled):
        self.visibility[rid] = enabled

    async def create_reward(self, title, cost, prompt, cooldown, enabled=True):
        rid = "NEW_" + title
        self.rewards[rid] = "?"
        self.visibility[rid] = enabled
        return {"id": rid}


class AppFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg_path = pathlib.Path(self.tmp.name) / "config.json"
        self.cfg = load_config(None)
        self.cfg["data_dir"] = self.tmp.name
        self.cfg["dashboard"]["port"] = 0
        self.cfg["safety"].update(disable_unstable=False, global_cooldown=0.0, refund_window_seconds=2)
        self.start()

    def start(self):
        self.app = App(self.cfg, simulate=True, config_path=self.cfg_path)
        self.runner = AppRunner(self.app)
        self.runner.start()
        self.tw = FakeTwitch(self.app.state.rewards)
        self.app.twitch = self.tw
        self.app.state.rewards.update({"RW_STAMINA": "infinite_stamina", "RW_A": "press_a", "RW_GRAV": "low_gravity", "RW_STEALTH": "stealth_mode"})
        for eid in ("infinite_stamina", "stealth_mode", "press_a", "low_gravity"):
            self.app.state.set_verified(eid, True)
        for eid in ("infinite_stamina", "stealth_mode"):
            self.app.engine.effects[eid]["duration_seconds"] = 30
        for e in self.app.engine.effects.values():
            e["cooldown_seconds"] = 0
        self.wait_ready()

    def wait_ready(self):
        deadline = time.time() + 8
        while time.time() < deadline and not (self.app.engine.ready and self.app.link.connected):
            time.sleep(0.05)
        self.assertTrue(self.app.engine.ready, "la console simulée n'est pas devenue prête")

    def tearDown(self):
        self.runner.stop()
        self.tmp.cleanup()

    # -- utilitaires ------------------------------------------------------------------------
    def redeem(self, user="Alice", reward="RW_A", rid="R1", uid="42", login=None):
        ev = {"id": rid, "user": user, "login": login or user.lower(), "user_id": uid, "reward_id": reward, "title": "t", "cost": 100}
        asyncio.run_coroutine_threadsafe(self.app.on_redemption(ev), self.app.loop).result(5)

    def cmd(self, **msg):
        return self.runner.call(msg).result(5)

    def wait(self, cond, timeout=4):
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            time.sleep(0.05)
        return False

    def entry(self, rid):
        return next(e for e in self.app.history.entries.values() if e["redemption_id"] == rid)

    def stamina_bytes(self):
        p = self.app.engine.effects["infinite_stamina"]["patches"][0]
        return self.app.fake.main_bytes(int(p["offset"], 16)), patch_bytes(p["apply"]), patch_bytes(p["restore"])

    # -- tests ------------------------------------------------------------------------------
    def test_redemption_is_applied_logged_then_validated_after_the_window(self):
        self.redeem()
        self.assertTrue(self.wait(lambda: self.entry("R1")["status"] in (H.ACTIVE, H.ENDED)))
        e = self.entry("R1")
        self.assertEqual((e["user"], e["name"], e["cost"]), ("Alice", "Appuie sur A", 100))
        self.assertTrue(self.app.is_refundable(e))
        self.assertEqual(self.tw.calls, [])                                   # pas encore validé chez Twitch : remboursable
        self.assertTrue(self.wait(lambda: self.entry("R1")["status"] == H.VALIDATED, 5))
        self.assertEqual(self.tw.calls, [("R1", "FULFILLED")])
        self.assertFalse(self.app.is_refundable(self.entry("R1")))
        with self.assertRaises(ValueError) as ctx:
            self.cmd(cmd="refund", entry=e["id"])
        self.assertIn("déjà validée", str(ctx.exception))

    def test_manual_refund_cancels_redemption_and_stops_active_effect(self):
        self.cfg["safety"]["refund_window_seconds"] = 60
        self.app.cfg["safety"]["refund_window_seconds"] = 60
        self.redeem(reward="RW_STAMINA", rid="R2")
        self.assertTrue(self.wait(lambda: self.stamina_bytes()[0] == self.stamina_bytes()[1]))
        e = self.entry("R2")
        self.cmd(cmd="refund", entry=e["id"])
        self.assertEqual(self.tw.calls, [("R2", "CANCELED")])
        self.assertEqual(self.entry("R2")["status"], H.REFUNDED)
        self.assertTrue(self.wait(lambda: self.stamina_bytes()[0] == self.stamina_bytes()[2]))   # effet arrêté, jeu remis en ordre
        self.assertEqual(self.app.engine.snapshot()["active"], [])
        with self.assertRaises(ValueError):
            self.cmd(cmd="refund", entry=e["id"])                              # on ne rembourse pas deux fois
        self.assertEqual(len(self.tw.calls), 1)

    def test_refund_failure_leaves_everything_untouched(self):
        self.cfg["safety"]["refund_window_seconds"] = 60
        self.redeem(reward="RW_STAMINA", rid="R3")
        self.assertTrue(self.wait(lambda: self.stamina_bytes()[0] == self.stamina_bytes()[1]))
        self.tw.fail = True
        with self.assertRaises(ValueError) as ctx:
            self.cmd(cmd="refund", entry=self.entry("R3")["id"])
        self.assertIn("Twitch", str(ctx.exception))
        self.assertEqual(self.entry("R3")["status"], H.ACTIVE)
        self.assertEqual(self.stamina_bytes()[0], self.stamina_bytes()[1])     # l'effet continue : le streamer décide

    def test_blocked_user_gets_automatic_refund_and_nothing_happens_in_game(self):
        self.cmd(cmd="block_user", login="@Troll_99")
        self.redeem(user="Troll_99", reward="RW_STAMINA", rid="R4", uid="777", login="troll_99")
        e = self.entry("R4")
        self.assertEqual((e["status"], e["detail"]), (H.BLOCKED, "spectateur bloqué"))
        self.assertEqual(self.tw.calls, [("R4", "CANCELED")])
        self.assertEqual(self.stamina_bytes()[0], self.stamina_bytes()[2])
        self.assertFalse(any(c.startswith("pokeMain") for c in self.app.fake.commands))
        self.redeem(user="Alice", reward="RW_A", rid="R5")                     # les autres spectateurs ne sont pas touchés
        self.assertTrue(self.wait(lambda: self.entry("R5")["status"] in (H.ACTIVE, H.ENDED)))
        self.assertTrue(self.app.state.is_blocked("autre", "777"))             # l'identifiant a été mémorisé
        self.cmd(cmd="unblock_user", login="troll_99")
        self.redeem(user="Troll_99", reward="RW_A", rid="R6", uid="777", login="troll_99")
        self.assertTrue(self.wait(lambda: self.entry("R6")["status"] in (H.ACTIVE, H.ENDED)))

    def test_blocking_cancels_and_refunds_what_the_user_already_has_running(self):
        self.cfg["safety"]["refund_window_seconds"] = 60
        self.redeem(user="Bob", reward="RW_STAMINA", rid="R7", uid="5", login="bob")
        self.assertTrue(self.wait(lambda: self.stamina_bytes()[0] == self.stamina_bytes()[1]))
        self.cmd(cmd="block_user", login="bob", cancel_active=True)
        self.assertTrue(self.wait(lambda: self.stamina_bytes()[0] == self.stamina_bytes()[2]))
        self.assertEqual(self.entry("R7")["status"], H.REFUNDED)
        self.assertIn(("R7", "CANCELED"), self.tw.calls)

    def test_master_switch_refunds_and_persists(self):
        self.cmd(cmd="master", value=False)
        self.assertTrue(self.app.engine.paused)
        self.assertFalse(State(pathlib.Path(self.tmp.name) / "state.json").cc_enabled)
        self.redeem(rid="R8")
        e = self.entry("R8")
        self.assertEqual(e["status"], H.REFUSED)
        self.assertEqual(self.tw.calls, [("R8", "CANCELED")])
        self.assertEqual(set(self.tw.visibility.values()), {False})            # récompenses masquées chez Twitch
        self.cmd(cmd="master", value=True)
        self.assertTrue(self.tw.visibility["RW_A"])                              # et de nouveau visibles
        self.redeem(rid="R9")
        self.assertTrue(self.wait(lambda: self.entry("R9")["status"] in (H.ACTIVE, H.ENDED)))
        self.assertTrue(State(pathlib.Path(self.tmp.name) / "state.json").cc_enabled)

    def test_switching_off_refunds_queued_requests_and_restores_the_game(self):
        self.cfg["safety"]["refund_window_seconds"] = 60
        self.redeem(reward="RW_STAMINA", rid="R10")
        self.assertTrue(self.wait(lambda: self.stamina_bytes()[0] == self.stamina_bytes()[1]))
        self.cmd(cmd="master", value=False)
        self.assertTrue(self.wait(lambda: self.stamina_bytes()[0] == self.stamina_bytes()[2]))
        self.assertEqual(self.app.engine.snapshot()["active"], [])

    def test_unstable_effects_are_refused_and_refunded_when_disabled(self):
        self.cmd(cmd="set_settings", values={"safety.disable_unstable": True})
        self.redeem(reward="RW_GRAV", rid="R11")
        e = self.entry("R11")
        self.assertEqual(e["status"], H.REFUSED)
        self.assertIn("instable", e["detail"])
        self.assertEqual(self.tw.calls, [("R11", "CANCELED")])
        self.cmd(cmd="set_settings", values={"safety.disable_unstable": False})
        self.redeem(reward="RW_GRAV", rid="R12")
        self.assertNotEqual(self.entry("R12")["status"], H.REFUSED)

    def test_per_user_cooldown_refunds_the_second_request(self):
        self.cmd(cmd="set_settings", values={"safety.user_cooldown": 30})
        self.redeem(rid="R13", reward="RW_A")
        self.redeem(rid="R14", reward="RW_STEALTH")
        self.assertEqual(self.entry("R14")["status"], H.REFUSED)
        self.assertIn("doit attendre", self.entry("R14")["detail"])
        self.assertIn(("R14", "CANCELED"), self.tw.calls)

    def test_settings_are_validated_applied_and_saved(self):
        self.cmd(cmd="set_settings", values={"safety.max_queue": 4, "safety.refund_window_seconds": 30, "switch.token": "abc"})
        self.assertEqual(self.app.engine.max_queue, 4)
        saved = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        self.assertEqual((saved["safety"]["max_queue"], saved["switch"]["token"]), (4, "abc"))
        for bad in ({"switch.host": "a b"}, {"switch.host": "x;rm"}, {"switch.port": 70000}, {"safety.max_queue": "beaucoup"},
                    {"switch.mode": "zzz"}, {"inconnu.x": 1}, {"switch.token": "a b"}, {"safety.user_cooldown": -1}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.cmd(cmd="set_settings", values=bad)
        self.assertEqual(self.app.engine.max_queue, 4)                         # un réglage invalide ne change rien

    def test_snapshot_is_json_and_has_everything_the_gui_needs(self):
        self.redeem(rid="R15")
        self.assertTrue(self.wait(lambda: self.entry("R15")["status"] in (H.ACTIVE, H.ENDED)))
        snap = self.app.snapshot(full=True)
        json.dumps(snap)
        for key in ("master", "history", "blocked", "user_stats", "settings", "effects", "engine"):
            self.assertIn(key, snap)
        self.assertNotIn("history", self.app.snapshot())                       # la page web reste légère
        self.assertTrue(any(e["unstable"] for e in snap["effects"]))
        self.assertEqual(self.runner.latest.get("version"), snap["version"]) if self.runner.latest else None

    def test_history_survives_a_restart_and_exports(self):
        self.redeem(rid="R16")
        self.runner.stop()
        h = History(pathlib.Path(self.tmp.name) / "history.jsonl")
        self.assertTrue(any(e["redemption_id"] == "R16" for e in h.entries.values()))
        self.start()                                                           # un second démarrage dans le même dossier
        out = pathlib.Path(self.tmp.name) / "h.csv"
        self.cmd(cmd="export_history", path=str(out))
        self.assertIn("Appuie sur A", out.read_text(encoding="utf-8-sig"))

    def test_foreign_rewards_and_bad_commands_are_ignored(self):
        self.redeem(reward="RW_INCONNUE", rid="R17")
        self.assertFalse(any(e["redemption_id"] == "R17" for e in self.app.history.entries.values()))
        for bad in ({"cmd": "nimporte"}, {"cmd": "toggle", "effect": "inconnu"}, {"cmd": "refund", "entry": 99999}, {"cmd": "block_user", "login": "a b"}):
            with self.assertRaises(ValueError):
                self.cmd(**bad)

    def test_pending_redemptions_are_validated_on_clean_exit(self):
        self.cfg["safety"]["refund_window_seconds"] = 600
        self.redeem(rid="R18")
        self.assertTrue(self.wait(lambda: self.entry("R18")["status"] in (H.ACTIVE, H.ENDED)))
        self.runner.stop()
        self.assertIn(("R18", "FULFILLED"), self.tw.calls)


if __name__ == "__main__":
    unittest.main()
