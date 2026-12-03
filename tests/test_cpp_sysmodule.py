"""Test croisé : le VRAI noyau C++ du sysmodule (compilé pour PC, mémoire simulée) piloté par le VRAI client Python.

Vérifie que les deux côtés parlent bien le même protocole. Ignoré si g++ est absent.
"""
import asyncio
import copy
import pathlib
import shutil
import socket
import subprocess
import tempfile
import unittest

from _helpers import ROOT, Hub, State, load_catalog
from totk_cc.catalog import patch_bytes, pointer_chain
from totk_cc.engine import Engine
from totk_cc.switch import SwitchError, SwitchLink

HOST = ROOT / "switch" / "sysmodule" / "host"
VY = 0x8800500000


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipUnless(shutil.which("g++"), "g++ absent")
class CppSysmoduleTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.binary = pathlib.Path(cls.tmp.name) / "host_main"
        subprocess.run(["g++", "-std=c++17", "-O1", str(HOST / "host_main.cpp"), "-o", str(cls.binary)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    async def asyncSetUp(self):
        self.catalog = copy.deepcopy(load_catalog())
        for e in self.catalog["effects"]:
            if e["duration_seconds"] > 0:
                e["duration_seconds"] = 0.5
            e["cooldown_seconds"] = 0.1
        self.port = free_port()
        self.proc = subprocess.Popen([str(self.binary), str(self.port)], stdout=subprocess.PIPE, text=True)
        self.assertTrue(self.proc.stdout.readline().startswith("READY"))
        self.link = SwitchLink("127.0.0.1", self.port, mode="native")
        await self.link.connect()
        for e in self.catalog["effects"]:                       # mémoire du jeu = octets d'origine
            if e["kind"] == "patch":
                for p in e["patches"]:
                    await self.ctl(f"!setmem {int(p['offset'], 16):X} {patch_bytes(p['restore']).hex()}")
        chain = ",".join(f"0x{c:X}" for c in pointer_chain(self.catalog["pointers"]["link_vy"]))
        await self.ctl(f"!chain {chain} {VY:X}")
        await self.ctl(f"!setf32 {VY:X} 0")
        self.tmpdir = tempfile.TemporaryDirectory()
        self.engine = Engine(self.catalog, self.link, Hub(), State(pathlib.Path(self.tmpdir.name) / "s.json"),
                             min_gap=0.01, global_cooldown=0.0, require_verified=False)
        self.engine.ready = True
        self.engine.start()

    async def asyncTearDown(self):
        await self.link.close()
        self.proc.kill()
        self.proc.wait()
        self.tmpdir.cleanup()

    async def ctl(self, line):
        return await self.link._exchange(line, True)

    async def main(self, off, n=4):
        return bytes.fromhex(await self.ctl(f"!getmem {off:X} {n}"))

    async def test_handshake_and_state(self):
        self.assertEqual(self.link.version, "totk-cc 0.2.2 proto=2")
        self.assertEqual(await self.link.get_title_id(), self.catalog["game"]["title_id"])
        self.assertTrue((await self.link.get_build_id()).startswith(self.catalog["game"]["build_id_prefix"]))
        self.assertEqual((await self.link.get_status())["attached"], "1")

    async def test_every_patch_effect_applies_and_reverts_on_the_real_core(self):
        for e in [x for x in self.catalog["effects"] if x["kind"] == "patch"]:
            e["duration_seconds"] = 0.25
            res = await self.engine.submit(e["id"], "t", "test", manual=True)
            self.assertTrue(res["ok"], f"{e['id']} : {res}")
            await asyncio.sleep(0.12)
            for p in e["patches"]:
                self.assertEqual(await self.main(int(p["offset"], 16)), patch_bytes(p["apply"]), f"{e['id']} {p['offset']}")
            await asyncio.sleep(0.5)
            for p in e["patches"]:
                self.assertEqual(await self.main(int(p["offset"], 16)), patch_bytes(p["restore"]), f"{e['id']} {p['offset']}")
            self.assertEqual(await self.ctl("journal"), "0", e["id"])

    async def test_console_restores_alone_when_ttl_expires(self):
        e = self.catalog["effects"][0]
        p = next(x for x in self.catalog["effects"] if x["id"] == "infinite_stamina")["patches"][0]
        await self.link.poke_main(int(p["offset"], 16), patch_bytes(p["apply"]), ttl_ms=300)
        self.assertEqual(await self.main(int(p["offset"], 16)), patch_bytes(p["apply"]))
        await asyncio.sleep(0.7)
        self.assertEqual(await self.main(int(p["offset"], 16)), patch_bytes(p["restore"]))

    async def test_gravity_filter_runs_in_the_sysmodule(self):
        await self.ctl(f"!setf32 {VY:X} -12")
        await self.engine.submit("low_gravity", "t", "test", manual=True)
        await asyncio.sleep(0.3)
        self.assertEqual(await self.ctl(f"!getf32 {VY:X}"), "-2.5000")
        self.assertNotEqual(await self.ctl("filterStatus"), "-")
        await asyncio.sleep(1.0)
        self.assertEqual(await self.ctl("filterStatus"), "-")
        await self.ctl(f"!setf32 {VY:X} -12")
        await asyncio.sleep(0.2)
        self.assertEqual(await self.ctl(f"!getf32 {VY:X}"), "-12.0000")

    async def test_launch_up_through_pointer_chain(self):
        await self.engine.submit("launch_up", "t", "test", manual=True)
        await asyncio.sleep(1.0)
        self.assertEqual(await self.ctl(f"!getf32 {VY:X}"), "10.0000")

    async def test_buttons_and_sticks_reach_the_virtual_pad(self):
        await self.engine.submit("press_a", "t", "test", manual=True)
        await self.engine.submit("walk_forward", "t", "test", manual=True)
        await asyncio.sleep(0.4)
        log = await self.ctl("!padlog")
        self.assertIn("B=1 ", log)                                # A pressé
        self.assertIn("L=0,32767", log)                           # stick avant
        await asyncio.sleep(2.5)
        self.assertTrue((await self.ctl("!padlog")).split(";")[-2].startswith("B=0 L=0,0"))   # tout est revenu à zéro

    async def test_panic_cleans_everything(self):
        self.engine.effects["infinite_stamina"]["duration_seconds"] = 30
        await self.engine.submit("infinite_stamina", "t", "test", manual=True)
        await self.ctl(f"!setf32 {VY:X} -12")
        await self.engine.submit("low_gravity", "t", "test", manual=True)
        await self.engine.submit("hold_zl", "t", "test", manual=True)
        await asyncio.sleep(0.3)
        await self.engine.panic()
        self.assertEqual(await self.ctl("journal"), "0")
        self.assertEqual(await self.ctl("filterStatus"), "-")
        self.assertTrue((await self.ctl("!padlog")).split(";")[-2].startswith("B=0 L=0,0"))

    async def test_token_is_enforced(self):
        port = free_port()
        proc = subprocess.Popen([str(self.binary), str(port), "s3cret"], stdout=subprocess.PIPE, text=True)
        try:
            proc.stdout.readline()
            with self.assertRaises(SwitchError):
                await SwitchLink("127.0.0.1", port, mode="native").connect()                 # sans jeton
            with self.assertRaises(SwitchError):
                await SwitchLink("127.0.0.1", port, mode="native", token="faux").connect()
            good = SwitchLink("127.0.0.1", port, mode="native", token="s3cret")
            await good.connect()
            self.assertEqual(await good.get_title_id(), self.catalog["game"]["title_id"])
            await good.close()
        finally:
            proc.kill()
            proc.wait()

    async def test_console_refuses_dangerous_requests(self):
        with self.assertRaises(SwitchError):
            await self.link.poke_abs(0x8004000100, b"\0\0\0\0")      # le code doit passer par pokeMain (annulable)
        with self.assertRaises(SwitchError):
            await self.link.peek_abs(0x1000, 4)                       # hors du processus
        with self.assertRaises(SwitchError):
            await self.link.click_seq("A,HOME")
        with self.assertRaises(SwitchError):
            await self.link.pointer_all([0x1234, 0x10])               # pointeur nul : chaîne qui ne mène nulle part
        await self.ctl("!attach 0")
        await asyncio.sleep(1.2)
        self.assertEqual(await self.link.get_title_id(), "0000000000000000")
        with self.assertRaises(SwitchError):
            await self.link.poke_main(0x1000, b"\0\0\0\0")


if __name__ == "__main__":
    unittest.main()
