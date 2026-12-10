"""Liaison émulateur : client GDB, EmulatorLink et moteur d'effets, contre un FAUX Yuzu (le vrai Yuzu n'a pas pu être essayé)."""
import asyncio
import copy
import pathlib
import struct
import tempfile
import unittest

from _helpers import ROOT, Hub, State, load_catalog  # noqa: F401
from totk_cc import pad as P
from totk_cc.catalog import patch_bytes, pointer_chain
from totk_cc.emulator import EmulatorLink, parse_info
from totk_cc.engine import Engine
from totk_cc.fakeyuzu import HEAP, MAIN, VY_ADDR, FakeYuzu
from totk_cc.gdb import GdbClient, GdbError, checksum, is_stop, rle_decode
from totk_cc.switch import SwitchError


def off(effect, i=0):
    return int(effect["patches"][i]["offset"], 16)


class EmuRig:
    def __init__(self, **fake_kwargs):
        self.catalog = copy.deepcopy(load_catalog())
        for e in self.catalog["effects"]:
            if e["duration_seconds"] > 0:
                e["duration_seconds"] = 0.4
            e["cooldown_seconds"] = 0.1
        self.fake = FakeYuzu(self.catalog, **fake_kwargs)
        self.pad_backend = P.NullPad()
        self.tmp = tempfile.TemporaryDirectory()

    async def __aenter__(self):
        port = await self.fake.start()
        self.padengine = P.PadEngine(self.pad_backend)
        self.link = EmulatorLink(self.catalog, "127.0.0.1", port, pad=self.padengine, timeout=1.0, live_timeout=0.3)
        await self.link.connect()
        self.engine = Engine(self.catalog, self.link, Hub(), State(pathlib.Path(self.tmp.name) / "s.json"),
                             min_gap=0.01, global_cooldown=0.0, require_verified=False)
        self.engine.ready = True
        self.engine.start()
        return self

    async def __aexit__(self, *exc):
        await self.link.close()
        await self.fake.stop()
        self.tmp.cleanup()


class GdbProtocolTests(unittest.IsolatedAsyncioTestCase):
    def test_framing_helpers(self):
        self.assertEqual(checksum(b"OK"), b"9a")
        self.assertEqual(rle_decode("0* "), "0000")
        self.assertTrue(is_stop("T05thread:01;"))
        self.assertFalse(is_stop("OK"))
        self.assertFalse(is_stop("deadbeef"))
        self.assertFalse(is_stop("E01"))

    async def test_handshake_negotiates_no_ack_and_stops_at_connection(self):
        fake = FakeYuzu(load_catalog())
        port = await fake.start()
        g = GdbClient("127.0.0.1", port, 1.0)
        await g.connect()
        self.assertTrue(g.no_ack)
        self.assertTrue(g.last_stop.startswith("T05"))
        self.assertTrue(fake.stopped)
        await g.resume()
        await asyncio.sleep(0.05)
        self.assertFalse(fake.stopped)
        await g.write_memory(MAIN + 0x100, b"\x01\x02\x03\x04")
        self.assertEqual(await g.read_memory(MAIN + 0x100, 4), b"\x01\x02\x03\x04")
        with self.assertRaises(GdbError):
            await g.read_memory(0x1234, 4)                                        # adresse non mappée
        await g.close()
        await asyncio.sleep(0.1)
        self.assertTrue(fake.detached)                                            # « detach » envoyé : l'émulation reprend
        await fake.stop()

    async def test_large_reads_are_chunked_and_monitor_output_assembled(self):
        fake = FakeYuzu(load_catalog())
        port = await fake.start()
        g = GdbClient("127.0.0.1", port, 1.0)
        await g.connect()
        await g.resume()
        data = bytes(range(256)) * 10
        await g.write_memory(MAIN + 0x1000, data[:0x300])
        self.assertEqual(await g.read_memory(MAIN + 0x1000, 0x300), data[:0x300])
        text = await g.monitor("get info")
        self.assertIn("Program Id", text)
        self.assertIn("main", text)
        with self.assertRaises(GdbError):
            await g.monitor("commande inconnue")
        await g.close()
        await fake.stop()

    async def test_unreachable_stub_gives_a_helpful_message(self):
        with self.assertRaises(GdbError) as ctx:
            await GdbClient("127.0.0.1", 1, 0.5).connect()
        self.assertIn("Enable GDB Stub", str(ctx.exception))


class InfoParsingTests(unittest.TestCase):
    def test_parse_info(self):
        text = FakeYuzu(load_catalog()).info_text()
        info = parse_info(text)
        self.assertEqual(info["program_id"], 0x0100F2C0115B6000)
        self.assertEqual([m[2] for m in info["modules"]], ["rtld", "main", "subsdk0"])
        self.assertEqual(info["modules"][1][0], MAIN)
        self.assertEqual(info["aslr"][0], 0x80000000)
        self.assertEqual(parse_info("n'importe quoi")["program_id"], None)
        self.assertEqual(parse_info("")["modules"], [])


class EmulatorLinkTests(unittest.IsolatedAsyncioTestCase):
    async def test_identity_and_version_guard(self):
        async with EmuRig() as r:
            self.assertEqual(await r.link.get_title_id(), r.catalog["game"]["title_id"])
            self.assertEqual(await r.link.get_build_id(), r.catalog["game"]["build_id_prefix"])
            self.assertEqual(await r.link.get_main_base(), MAIN)
        async with EmuRig() as r:                                                  # autre version du jeu : le code ne correspond pas
            for off_, words in r.link._fingerprint[:8]:
                r.fake._write(MAIN + off_, b"\x00\x11\x22\x33")
            r.link._base_checked = None
            self.assertEqual(await r.link.get_build_id(), "0" * 16)

    async def test_no_game_loaded(self):
        async with EmuRig(info_format="empty") as r:
            self.assertEqual(await r.link.get_title_id(), "0" * 16)
            self.assertEqual(await r.link.get_build_id(), "0" * 16)

    async def test_main_found_by_scanning_when_info_has_no_main_module(self):
        async with EmuRig(info_format="no_main") as r:
            self.assertEqual(await r.link.get_main_base(), MAIN)

    async def test_patch_effect_applies_reverts_and_invalidates_the_jit_cache(self):
        async with EmuRig() as r:
            e = r.engine.effects["infinite_stamina"]
            await r.engine.submit("infinite_stamina", "a", "t", manual=True)
            await asyncio.sleep(0.2)
            self.assertEqual(r.fake.main_bytes(off(e)), patch_bytes(e["patches"][0]["apply"]))
            self.assertGreaterEqual(r.fake.invalidations, 1)
            await asyncio.sleep(0.6)
            self.assertEqual(r.fake.main_bytes(off(e)), patch_bytes(e["patches"][0]["restore"]))
            self.assertEqual(r.fake.breakpoints, {})                               # aucun point d'arrêt oublié

    async def test_unexpected_bytes_refuse_the_patch(self):
        async with EmuRig() as r:
            e = r.engine.effects["infinite_stamina"]
            r.fake._write(MAIN + off(e), b"\x00\x00\x00\x00")
            results = []

            async def done(status):
                results.append(status)

            await r.engine.submit("infinite_stamina", "a", "t", manual=True, on_done=done)
            await asyncio.sleep(0.3)
            self.assertEqual(results, ["canceled"])

    async def test_every_patch_effect_applies_and_reverts(self):
        async with EmuRig() as r:
            for e in [x for x in r.catalog["effects"] if x["kind"] == "patch"]:
                e["duration_seconds"] = 0.2
                self.assertTrue((await r.engine.submit(e["id"], "t", "test", manual=True))["ok"], e["id"])
                await asyncio.sleep(0.15)
                for p in e["patches"]:
                    self.assertEqual(r.fake.main_bytes(int(p["offset"], 16)), patch_bytes(p["apply"]), f"{e['id']} {p['offset']}")
                await asyncio.sleep(0.45)
                for p in e["patches"]:
                    self.assertEqual(r.fake.main_bytes(int(p["offset"], 16)), patch_bytes(p["restore"]), f"{e['id']} {p['offset']}")

    async def test_gravity_filter_and_pointer_chain(self):
        async with EmuRig() as r:
            self.assertEqual(await r.link.pointer_all(pointer_chain(r.catalog["pointers"]["link_vy"])), VY_ADDR)
            r.fake._write(VY_ADDR, struct.pack("<f", -12.0))
            await r.engine.submit("low_gravity", "a", "t", manual=True)
            await asyncio.sleep(0.4)
            self.assertAlmostEqual(struct.unpack("<f", r.fake._read(VY_ADDR, 4))[0], -2.5, places=3)
            await r.engine.submit("launch_up", "a", "t", manual=True)
            await asyncio.sleep(1.0)
            self.assertAlmostEqual(struct.unpack("<f", r.fake._read(VY_ADDR, 4))[0], 10.0, places=2)

    async def test_pointer_chain_breaks_cleanly(self):
        async with EmuRig() as r:
            chain = pointer_chain(r.catalog["pointers"]["link_vy"])
            r.fake._write(MAIN + chain[0], b"\x00" * 8)                            # jeu en chargement
            with self.assertRaises(SwitchError):
                await r.link.pointer_all(chain)

    async def test_absolute_writes_cannot_touch_game_code(self):
        async with EmuRig() as r:
            await r.link.get_main_base()
            with self.assertRaises(SwitchError):
                await r.link.poke_abs(MAIN + 0x1000, b"\0\0\0\0")

    async def test_stub_that_stays_silent_while_running_switches_to_halt_mode(self):
        async with EmuRig(strict_all_stop=True) as r:
            e = r.engine.effects["infinite_stamina"]
            await r.engine.submit("infinite_stamina", "a", "t", manual=True)
            await asyncio.sleep(1.5)
            self.assertTrue(r.link.halt)
            self.assertGreaterEqual(r.fake.interrupts, 1)
            self.assertEqual(r.fake.main_bytes(off(e)), patch_bytes(e["patches"][0]["restore"]))     # appliqué puis restauré
            self.assertFalse(r.fake.stopped)                                       # l'émulation a bien été relancée

    async def test_game_exception_stops_are_resumed_but_not_forever(self):
        async with EmuRig() as r:
            await r.link.get_title_id()
            r.fake.crash()
            await asyncio.sleep(0.1)
            await r.link.peek_main(0x100, 4)                                       # relance automatique
            self.assertFalse(r.fake.stopped)
            for _ in range(4):
                r.fake.crash()
                await asyncio.sleep(0.05)
                try:
                    await r.link.peek_main(0x100, 4)
                except GdbError as exc:
                    self.assertIn("en boucle", str(exc))
                    return
            self.fail("la boucle d'arrêts n'a pas été détectée")

    async def test_buttons_go_through_the_virtual_pad(self):
        async with EmuRig() as r:
            await r.engine.submit("press_a", "a", "t", manual=True)
            await r.engine.submit("walk_forward", "a", "t", manual=True)
            await asyncio.sleep(0.2)
            r.padengine.tick()
            states = r.pad_backend.states
            self.assertTrue(any(s[0] & P.A for s in states))
            self.assertTrue(any(s[2] == 32767 for s in states))

    async def test_missing_virtual_pad_only_disables_button_effects(self):
        async with EmuRig() as r:
            r.link.pad, r.link.pad_error = None, "manette virtuelle indisponible : test"
            results = []

            async def done(status):
                results.append(status)

            await r.engine.submit("press_a", "a", "t", manual=True, on_done=done)
            await r.engine.submit("infinite_stamina", "a", "t", manual=True, on_done=done)
            await asyncio.sleep(0.4)
            self.assertEqual(sorted(results), ["canceled", "fulfilled"])

    async def test_game_closing_is_reported_as_connection_loss(self):
        async with EmuRig() as r:
            await r.link.get_title_id()
            await r.fake.stop()
            r.fake._server = None
            for w in list(r.fake._writers):
                w.close()
            await asyncio.sleep(0.1)
            with self.assertRaises(SwitchError):
                for _ in range(3):
                    r.link._info = None
                    await r.link.get_title_id()


if __name__ == "__main__":
    unittest.main()
