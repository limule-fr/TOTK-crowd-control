"""Pont complet en mode émulateur (faux Yuzu intégré) : cible, effets, manette, réglages, questions du terminal."""
import asyncio
import json
import pathlib
import struct
import tempfile
import time
import unittest

from _helpers import ROOT  # noqa: F401
from totk_cc.app import App, AppRunner, load_config
from totk_cc.catalog import patch_bytes
from totk_cc.fakeyuzu import MAIN, VY_ADDR
from totk_cc.launcher import startup_questions
from totk_cc import pad as P


class AppEmulatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg_path = pathlib.Path(self.tmp.name) / "config.json"
        cfg = load_config(None)
        cfg.update(target="yuzu", data_dir=self.tmp.name)
        cfg["dashboard"]["port"] = 0
        cfg["safety"].update(disable_unstable=False, global_cooldown=0.0)
        self.app = App(cfg, simulate=True, config_path=self.cfg_path)
        self.runner = AppRunner(self.app)
        self.runner.start()
        end = time.time() + 8
        while time.time() < end and not self.app.engine.ready:
            time.sleep(0.05)
        self.assertTrue(self.app.engine.ready, "l'émulateur simulé n'est pas devenu prêt")
        for e in self.app.engine.effects.values():
            e["cooldown_seconds"] = 0
        self.app.engine.effects["infinite_stamina"]["duration_seconds"] = 30

    def tearDown(self):
        self.runner.stop()
        self.tmp.cleanup()

    def cmd(self, **msg):
        return self.runner.call(msg).result(5)

    def wait(self, cond, timeout=4):
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            time.sleep(0.05)
        return False

    def test_target_is_reported_and_game_recognised_through_the_fingerprint(self):
        snap = self.app.snapshot(full=True)
        self.assertEqual(snap["target"], "yuzu")
        self.assertTrue(snap["switch"]["game_ok"] and snap["switch"]["build_ok"])
        self.assertIn("émulateur", self.app.link.version)

    def test_patch_effect_reaches_the_emulated_memory_and_is_restored_on_panic(self):
        p = self.app.engine.effects["infinite_stamina"]["patches"][0]
        off = int(p["offset"], 16)
        self.cmd(cmd="trigger", effect="infinite_stamina")
        self.assertTrue(self.wait(lambda: self.app.fakeyuzu.main_bytes(off) == patch_bytes(p["apply"])))
        self.cmd(cmd="master", value=False)
        self.assertTrue(self.wait(lambda: self.app.fakeyuzu.main_bytes(off) == patch_bytes(p["restore"])))

    def test_buttons_and_gravity(self):
        self.cmd(cmd="trigger", effect="press_x")
        self.assertTrue(self.wait(lambda: any(s[0] & P.X for s in self.app.pad.backend.states)))
        self.app.fakeyuzu._write(VY_ADDR, struct.pack("<f", -12.0))
        self.app.engine.effects["low_gravity"]["duration_seconds"] = 5
        self.cmd(cmd="trigger", effect="low_gravity")
        self.assertTrue(self.wait(lambda: abs(struct.unpack("<f", self.app.fakeyuzu._read(VY_ADDR, 4))[0] + 2.5) < 1e-3))

    def test_emulator_settings_are_validated_and_saved(self):
        self.cmd(cmd="set_settings", values={"emulator.pad_layout": "label", "emulator.passthrough": False, "emulator.gdb_port": 7000})
        saved = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        self.assertEqual((saved["emulator"]["pad_layout"], saved["emulator"]["passthrough"], saved["emulator"]["gdb_port"]), ("label", False, 7000))
        for bad in ({"emulator.pad_layout": "zigzag"}, {"emulator.pad_backend": "usb"}, {"emulator.gdb_port": 0}, {"emulator.gdb_host": "a b"}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.cmd(cmd="set_settings", values=bad)

    def test_diagnostic_reports_everything_without_writing(self):
        import asyncio as aio
        from totk_cc.diagnose import diagnose
        lines = []
        port = self.app.fakeyuzu.port
        before = dict(self.app.fakeyuzu.mem)
        ok = aio.run(diagnose("127.0.0.1", port, "none", "position", False, lines.append))
        text = "\n".join(lines)
        self.assertTrue(ok, text)
        for needle in ("Program Id", "main = 0x", "instructions vérifiées", "ms par lecture", "Z0 -> OK", "NullPad", "tout est prêt"):
            self.assertIn(needle, text)
        self.assertEqual(self.app.fakeyuzu.mem, before)                                      # le diagnostic ne modifie rien

    def test_terminal_questions_ask_for_the_gdb_port_when_targeting_yuzu(self):
        cfg = load_config(None)
        cfg["target"] = "yuzu"
        asked, answers = [], iter(["", "n"])

        def fake(prompt):
            asked.append(prompt)
            return next(answers)

        said = []
        self.assertTrue(startup_questions(cfg, fake, said.append))
        self.assertEqual(asked, ["/> yuzu GDB stub port : ", "/> disable unstable commands (recommended) [Y/N] : "])
        self.assertEqual(cfg["emulator"]["gdb_port"], 6543)
        self.assertFalse(cfg["safety"]["disable_unstable"])
        self.assertTrue(any("Entrée = garder 6543" in s for s in said))
        answers = iter(["99999", "7000", ""])
        asked.clear()
        startup_questions(cfg, fake, said.append)
        self.assertEqual(cfg["emulator"]["gdb_port"], 7000)


if __name__ == "__main__":
    unittest.main()
