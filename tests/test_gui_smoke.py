"""Test de l'interface avec un FAUX tkinter : vérifie la logique et le branchement avec le pont, pas l'apparence.

Aucun écran n'est ouvert. Le rendu réel (positions, couleurs, polices) n'est donc PAS vérifié par ce test.
"""
import importlib
import pathlib
import sys
import tempfile
import time
import unittest
from unittest import mock

from _helpers import ROOT  # noqa: F401
from test_app_flows import FakeTwitch


class FakeVar:                                   # comme tkinter.StringVar : "" par défaut
    default = ""

    def __init__(self, value=None):
        self.value = self.default if value is None else value

    def get(self):
        return self.value

    def set(self, v):
        self.value = v


class FakeBool(FakeVar):                         # comme tkinter.BooleanVar : False par défaut
    default = False


class FakeTree:
    def __init__(self, *a, **k):
        self.rows, self.order, self.selected = {}, [], ()

    def get_children(self, item=""):
        return tuple(self.order)

    def insert(self, parent, index, iid=None, values=(), tags=()):
        self.rows[iid] = {"values": values, "tags": tags}
        self.order.append(iid)

    def delete(self, iid):
        self.rows.pop(iid, None)
        self.order.remove(iid)

    def item(self, iid, values=None, tags=None):
        if values is not None:
            self.rows[iid]["values"] = values
        if tags is not None:
            self.rows[iid]["tags"] = tags

    def set_children(self, item, *new):
        self.order = list(new)

    def selection(self):
        return self.selected

    def __getattr__(self, name):                 # heading, column, bind, pack, tag_configure, configure...
        return mock.MagicMock()


def load_gui():
    tk, ttk, mb, fd = (mock.MagicMock() for _ in range(4))
    ttk.Treeview = FakeTree
    for lib in (tk, ttk):                        # un objet distinct par widget (un MagicMock partagé fausserait les vérifications)
        for name in ("Button", "Label"):
            setattr(lib, name, mock.Mock(side_effect=lambda *a, **k: mock.MagicMock()))
    tk.StringVar, tk.BooleanVar = FakeVar, FakeBool
    tk.TclError = type("TclError", (Exception,), {})
    tk.ttk, tk.messagebox, tk.filedialog = ttk, mb, fd
    sys.modules.update({"tkinter": tk, "tkinter.ttk": ttk, "tkinter.messagebox": mb, "tkinter.filedialog": fd})
    sys.modules.pop("totk_cc.gui", None)
    return importlib.import_module("totk_cc.gui"), mb, fd


class GuiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gui, cls.mb, cls.fd = load_gui()

    @classmethod
    def tearDownClass(cls):
        for m in ("tkinter", "tkinter.ttk", "tkinter.messagebox", "tkinter.filedialog", "totk_cc.gui"):
            sys.modules.pop(m, None)

    def setUp(self):
        from totk_cc.app import App, AppRunner, load_config
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg_path = pathlib.Path(self.tmp.name) / "config.json"
        cfg = load_config(None)
        cfg["data_dir"] = self.tmp.name
        cfg["dashboard"]["port"] = 0
        cfg["safety"].update(disable_unstable=False, global_cooldown=0.0, refund_window_seconds=60)
        self.app = App(cfg, simulate=True, config_path=self.cfg_path)
        self.runner = AppRunner(self.app)
        self.runner.start()
        self.tw = FakeTwitch(self.app.state.rewards)
        self.app.twitch = self.tw
        self.app.state.rewards.update({"RW_STAMINA": "infinite_stamina"})
        self.app.state.set_verified("infinite_stamina", True)
        self.app.engine.effects["infinite_stamina"]["duration_seconds"] = 30
        self.mb.reset_mock()
        end = time.time() + 8
        while time.time() < end and not (self.app.engine.ready and self.app.latest):
            time.sleep(0.05)
        self.root = mock.MagicMock()
        self.win = self.gui.MainWindow(self.root, self.runner)

    def tearDown(self):
        self.runner.stop()
        self.tmp.cleanup()

    def pump(self, seconds=0.6):
        end = time.time() + seconds
        while time.time() < end:
            self.win.tick()
            time.sleep(0.1)

    def redeem(self, user="Alice", login="alice", rid="R1"):
        import asyncio
        ev = {"id": rid, "user": user, "login": login, "user_id": "9", "reward_id": "RW_STAMINA", "title": "t", "cost": 300}
        asyncio.run_coroutine_threadsafe(self.app.on_redemption(ev), self.app.loop).result(5)

    def test_window_fills_all_tables_from_a_real_snapshot(self):
        self.redeem()
        self.pump(1.0)
        self.assertEqual(len(self.win.rewards_tree.rows), 83)
        self.assertEqual(len(self.win.hist_tree.rows), 1)
        row = next(iter(self.win.hist_tree.rows.values()))["values"]
        self.assertEqual((row[1], row[2], row[3]), ("Alice", "Endurance infinie", 300))
        self.assertIn("remboursable", row[5])
        self.assertEqual(len(self.win.active_tree.rows), 1)
        self.assertGreaterEqual(len(self.win.pills), 3)
        self.assertEqual(self.win.settings_vars["switch.port"].get(), str(self.app.cfg["switch"]["port"]))
        self.assertFalse(self.win.unstable_var.get())                     # setUp : commandes instables autorisées

    def test_master_button_toggles_the_bridge(self):
        self.pump(0.8)
        self.win.toggle_master()
        self.pump(0.8)
        self.assertFalse(self.app.state.cc_enabled)
        self.assertFalse(self.win.snap["master"])
        self.win.toggle_master()
        self.pump(0.8)
        self.assertTrue(self.app.state.cc_enabled)

    def test_refund_button_end_to_end(self):
        self.redeem(rid="R7")
        self.pump(1.0)
        iid = next(iter(self.win.hist_tree.rows))
        self.win.hist_tree.selected = (iid,)
        self.win.update_history_buttons()
        self.win.refund_button.configure.assert_called_with(state="normal")
        self.mb.askyesno.return_value = True
        self.win.refund_selected()
        self.pump(1.0)
        self.assertIn(("R7", "CANCELED"), self.tw.calls)
        self.assertEqual(self.app.history.get(int(iid))["status"], "remboursé")
        self.win.update_history_buttons()
        self.win.refund_button.configure.assert_called_with(state="disabled")

    def test_refund_without_selection_and_cancelled_confirmation_do_nothing(self):
        self.redeem(rid="R8")
        self.pump(0.8)
        self.win.refund_selected()                                   # rien de sélectionné
        self.mb.showinfo.assert_called()
        self.win.hist_tree.selected = (next(iter(self.win.hist_tree.rows)),)
        self.mb.askyesno.return_value = False
        self.win.refund_selected()
        self.pump(0.5)
        self.assertEqual(self.tw.calls, [])

    def test_block_from_history_and_typed_and_unblock(self):
        self.redeem(user="Troll", login="troll", rid="R9")
        self.pump(0.8)
        self.win.hist_tree.selected = (next(iter(self.win.hist_tree.rows)),)
        self.mb.askyesno.return_value = True
        self.win.block_from_history()
        self.pump(1.0)
        self.assertTrue(self.app.state.is_blocked("troll"))
        self.assertIn("troll", self.win.blocked_tree.rows)
        self.win.block_login.set("@AutreTroll")
        self.win.block_typed()
        self.pump(0.8)
        self.assertTrue(self.app.state.is_blocked("autretroll"))
        self.win.blocked_tree.selected = ("troll",)
        self.win.unblock_selected()
        self.pump(0.8)
        self.assertFalse(self.app.state.is_blocked("troll"))

    def test_reward_toggles_and_test_button(self):
        self.pump(0.8)
        self.win.rewards_tree.selected = ("press_b",)
        self.win.toggle_selected("toggle")
        self.pump(0.8)
        self.assertFalse(self.app.engine.is_enabled("press_b"))
        self.win.rewards_tree.selected = ("press_a",)
        self.win.test_selected()
        self.pump(1.0)
        self.assertTrue(any(c.startswith("clickSeq A") for c in self.app.fake.commands))
        ev = mock.MagicMock(y=5, x=5)
        self.win.rewards_tree.identify_row = lambda y: "press_b"
        self.win.rewards_tree.identify_column = lambda x: "#2"
        self.win.on_reward_double_click(ev)
        self.pump(0.8)
        self.assertTrue(self.app.engine.is_verified("press_b"))

    def test_settings_roundtrip_and_validation(self):
        self.pump(0.8)
        self.win.settings_vars["safety.max_queue"].set("7")
        self.win.settings_vars["switch.token"].set("secret")
        self.win.unstable_var.set(True)
        self.win.apply_settings()
        self.pump(0.8)
        self.assertEqual((self.app.engine.max_queue, self.app.engine.disable_unstable), (7, True))
        self.assertIn("secret", self.cfg_path.read_text(encoding="utf-8"))
        self.mb.reset_mock()
        self.win.settings_vars["safety.max_queue"].set("beaucoup")
        self.win.apply_settings()
        self.mb.showerror.assert_called()
        self.assertEqual(self.app.engine.max_queue, 7)

    def test_errors_from_the_bridge_are_shown_to_the_user(self):
        self.pump(0.5)
        self.win.send({"cmd": "refund", "entry": 424242})
        self.pump(0.8)
        self.mb.showwarning.assert_called()
        self.assertIn("entrée inconnue", self.mb.showwarning.call_args[0][1])

    def test_export_and_closing(self):
        self.redeem(rid="R10")
        self.pump(0.8)
        out = pathlib.Path(self.tmp.name) / "h.csv"
        self.fd.asksaveasfilename.return_value = str(out)
        self.win.export_history()
        self.pump(0.8)
        self.assertIn("Endurance infinie", out.read_text(encoding="utf-8-sig"))
        self.win.on_close()
        self.root.destroy.assert_called()
        self.assertFalse(self.runner.thread.is_alive())


if __name__ == "__main__":
    unittest.main()
