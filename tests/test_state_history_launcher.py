import json
import pathlib
import tempfile
import time
import unittest

from _helpers import ROOT  # noqa: F401  (ajoute bridge/ au chemin d'import)
from totk_cc import gui_model as M
from totk_cc import history as H
from totk_cc.history import History
from totk_cc.launcher import ask_switch_ip, ask_yes_no, startup_questions
from totk_cc.state import State, user_key


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.tmp.name) / "s.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_block_unblock_persist(self):
        s = State(self.path)
        self.assertEqual(s.block("@MoblinFan_42", "99", "spam"), "moblinfan_42")
        self.assertTrue(s.is_blocked("MOBLINFAN_42"))
        self.assertTrue(s.is_blocked("autre_pseudo", "99"))                 # même identifiant, pseudo changé
        self.assertFalse(s.is_blocked("quelquun"))
        s2 = State(self.path)                                               # rechargé depuis le disque
        self.assertTrue(s2.is_blocked("moblinfan_42"))
        self.assertEqual(s2.blocked_list()[0]["note"], "spam")
        self.assertTrue(s2.unblock("MoblinFan_42"))
        self.assertFalse(s2.unblock("MoblinFan_42"))
        self.assertFalse(State(self.path).is_blocked("moblinfan_42"))

    def test_invalid_logins_rejected(self):
        s = State(self.path)
        for bad in ("", "a b", "x" * 26, "é", "a;b", "../etc"):
            with self.assertRaises(ValueError):
                s.block(bad)

    def test_remember_id_and_master_switch(self):
        s = State(self.path)
        s.block("viewer")
        s.remember_id("Viewer", "123")
        self.assertTrue(s.is_blocked("renomme", "123"))
        self.assertTrue(s.cc_enabled)
        s.set_cc_enabled(False)
        self.assertFalse(State(self.path).cc_enabled)
        self.assertEqual(user_key("  @ABC "), "abc")


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.tmp.name) / "h.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_update_reload(self):
        h = History(self.path)
        e = h.add(user="Alice", user_key="alice", name="Saut", cost=50, redemption_id="R1")
        h.update(e["id"], status=H.VALIDATED, detail="ok")
        h2 = History(self.path)
        self.assertEqual(h2.get(e["id"])["status"], H.VALIDATED)
        self.assertEqual(h2.add(user="Bob")["id"], e["id"] + 1)             # la numérotation continue après rechargement

    def test_damaged_lines_are_ignored_and_file_compacts(self):
        h = History(self.path)
        e = h.add(user="A", user_key="a", cost=10)
        for i in range(400):
            h.update(e["id"], detail=str(i))
        with open(self.path, "a", encoding="utf-8") as f:
            f.write("{pas du json\n\n")
        h2 = History(self.path)
        self.assertEqual(h2.get(e["id"])["detail"], "399")
        self.assertLessEqual(len(self.path.read_text(encoding="utf-8").splitlines()), 5)   # compacté

    def test_keep_limit_stats_and_csv(self):
        h = History(self.path, keep=5)
        for i in range(8):
            h.add(user="U", user_key="u", cost=10)
        h.add(user="Z", user_key="z", cost=100, status=H.REFUNDED)           # un remboursement ne compte pas
        self.assertEqual(len(History(self.path, keep=5).entries), 5)
        stats = h.user_stats()
        self.assertEqual(stats["u"], {"user": "U", "actions": 8, "points": 80})
        self.assertNotIn("z", stats)
        out = pathlib.Path(self.tmp.name) / "x.csv"
        self.assertEqual(h.export_csv(out), 9)
        self.assertIn("spectateur", out.read_text(encoding="utf-8-sig").splitlines()[0])

    def test_unwritable_disk_does_not_crash(self):
        h = History(pathlib.Path("/proc/nope/h.jsonl"))
        self.assertEqual(h.add(user="A")["id"], 1)


class LauncherTests(unittest.TestCase):
    @staticmethod
    def feeder(*answers):
        it = iter(answers)
        return lambda prompt: next(it)

    def test_ip_prompt_text_and_default(self):
        prompts = []

        def fake(prompt):
            prompts.append(prompt)
            return ""

        self.assertEqual(ask_switch_ip("192.168.1.12", 6500, fake, lambda *a: None), ("192.168.1.12", 6500))
        self.assertEqual(prompts, ["/> local switch's IP : "])

    def test_ip_validation_and_port(self):
        said = []
        r = ask_switch_ip("", 6500, self.feeder("", "a b", "1.2.3.4:99999", "192.168.0.9:6501"), said.append)
        self.assertEqual(r, ("192.168.0.9", 6501))
        self.assertEqual(len(said), 3)                                       # trois refus avant la bonne réponse
        self.assertEqual(ask_switch_ip("", 6500, self.feeder("switch.local"), print), ("switch.local", 6500))

    def test_yes_no(self):
        self.assertTrue(ask_yes_no("q", False, self.feeder("OUI")))
        self.assertFalse(ask_yes_no("q", True, self.feeder("n")))
        self.assertTrue(ask_yes_no("q", True, self.feeder("")))
        self.assertFalse(ask_yes_no("q", False, self.feeder("peut-être", "")))

    def test_eof_uses_defaults_and_questions_are_sequential(self):
        cfg = {"switch": {"host": "10.0.0.2", "port": 6500}, "safety": {"disable_unstable": True}}

        def eof(prompt):
            raise EOFError

        self.assertFalse(startup_questions(cfg, eof, lambda *a: None))
        order = []

        def record(prompt):
            order.append(prompt)
            return "" if len(order) == 1 else "n"

        self.assertTrue(startup_questions(cfg, record, lambda *a: None))
        self.assertEqual(order, ["/> local switch's IP : ", "/> disable unstable commands (recommended) [Y/N] : "])
        self.assertFalse(cfg["safety"]["disable_unstable"])


class GuiModelTests(unittest.TestCase):
    def test_remaining_and_history_rows(self):
        self.assertEqual(M.fmt_remaining(0.2), "0:01")
        self.assertEqual(M.fmt_remaining(125), "2:05")
        now = time.time()
        entries = [
            {"id": 1, "ts": now, "user": "A", "name": "Saut", "cost": 50, "status": "appliqué", "detail": "", "refundable": True, "refundable_until": now + 30},
            {"id": 2, "ts": now, "user": "B", "name": "Gravité", "cost": 500, "status": "refusé", "detail": "commande instable désactivée", "refundable": False, "refundable_until": None},
        ]
        rows = M.history_rows(entries, now)
        self.assertEqual([r[0] for r in rows], ["2", "1"])                  # plus récent d'abord
        self.assertEqual(rows[0][2], "bad")
        self.assertIn("commande instable désactivée", rows[0][1][4])
        self.assertEqual(rows[1][1][5], "remboursable 0:30")
        self.assertEqual([r[0] for r in M.history_rows(entries, now, "gravité")], ["2"])

    def test_every_row_builder_returns_triples_for_sync_tree(self):
        eng = {"active": [{"id": 1, "name": "N", "viewer": "V", "ends": time.time() + 5}], "queue": [{"id": 2, "name": "Q", "viewer": "W"}]}
        for rows in (M.active_rows(eng, time.time()), M.queue_rows(eng),
                     M.blocked_rows([{"login": "x", "note": "", "since": time.time()}]),
                     M.stats_rows({"x": {"user": "X", "actions": 1, "points": 5}})):
            self.assertTrue(rows)
            for row in rows:
                self.assertEqual(len(row), 3)
                self.assertIsInstance(row[0], str)

    def test_effect_rows_and_pills(self):
        eff = [{"id": "a", "name": "Alpha", "category": "combat", "cost": 10, "kind": "patch", "risk": "low", "duration": 60, "enabled": True,
                "verified": False, "reward": False, "planned": False, "unstable": True},
               {"id": "b", "name": "Bêta", "category": "x", "cost": 5, "kind": "planned", "risk": "high", "duration": 0, "enabled": False,
                "verified": False, "reward": False, "planned": True, "unstable": False}]
        rows = M.effect_rows(eff)
        self.assertEqual(rows[0][1][6], "instable")
        self.assertEqual(rows[1][1][6], "non implémenté")
        snap = {"switch": {"connected": True, "game_ok": True, "build_ok": True}, "twitch": {"enabled": True, "connected": False, "auth": {"uri": "u", "code": "C"}},
                "engine": {"ready": True}, "master": False, "game": {"version": "1.4.3"}}
        self.assertEqual(M.status_pills(snap)[0], ("Crowd Control DÉSACTIVÉ", "bad"))
        self.assertIn("C", M.banner(snap))
        self.assertEqual(M.parse_number("1,5"), 1.5)
        self.assertIsNone(M.parse_number("abc"))


if __name__ == "__main__":
    unittest.main()
