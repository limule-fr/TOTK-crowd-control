import asyncio
import struct
import unittest

from _helpers import Rig
from totk_cc.catalog import patch_bytes
from totk_cc.fakeswitch import VY_ADDR
from totk_cc.engine import apply_filter


def off(effect, i=0):
    return int(effect["patches"][i]["offset"], 16)


class EngineTests(unittest.IsolatedAsyncioTestCase):
    async def test_patch_is_applied_then_reverted(self):
        async with Rig() as r:
            e = r.engine.effects["infinite_stamina"]
            res = await r.engine.submit("infinite_stamina", "alice", "test", manual=True)
            self.assertTrue(res["ok"])
            await asyncio.sleep(0.2)
            self.assertEqual(r.fake.main_bytes(off(e)), patch_bytes(e["patches"][0]["apply"]))
            self.assertEqual(len(r.engine.snapshot()["active"]), 1)
            await asyncio.sleep(0.5)
            self.assertEqual(r.fake.main_bytes(off(e)), patch_bytes(e["patches"][0]["restore"]))
            self.assertEqual(r.engine.snapshot()["active"], [])

    async def test_unexpected_bytes_abort_and_refund(self):
        async with Rig() as r:
            e = r.engine.effects["infinite_stamina"]
            r.fake._write(0x8004000000 + off(e), b"\x00\x00\x00\x00")    # autre version du jeu
            results = []

            async def done(status):
                results.append(status)

            await r.engine.submit("infinite_stamina", "bob", "test", manual=True, on_done=done)
            await asyncio.sleep(0.2)
            self.assertEqual(results, ["canceled"])
            self.assertEqual(r.fake.main_bytes(off(e)), b"\x00\x00\x00\x00")   # rien n'a été écrit
            self.assertNotIn("infinite_stamina", r.engine.cooldowns)

    async def test_fulfilled_callback_and_cooldown(self):
        async with Rig() as r:
            r.engine.cooldowns.clear()
            results = []

            async def done(status):
                results.append(status)

            r.catalog_cd = r.engine.effects["press_a"]
            r.engine.effects["press_a"]["cooldown_seconds"] = 5
            await r.engine.submit("press_a", "carol", "test", manual=True, on_done=done)
            again = await r.engine.submit("press_a", "dave", "test", manual=True)
            await asyncio.sleep(0.2)
            self.assertEqual(results, ["fulfilled"])
            self.assertFalse(again["ok"])
            self.assertIn("recharge", again["reason"])
            self.assertIn("clickSeq A", r.fake.commands)

    async def test_exclusive_group_queues_second_effect(self):
        async with Rig() as r:
            await r.engine.submit("speed_2x", "a", "t", manual=True)
            await r.engine.submit("speed_3x", "b", "t", manual=True)
            await asyncio.sleep(0.2)
            snap = r.engine.snapshot()
            self.assertEqual([a["effect"] for a in snap["active"]], ["speed_2x"])
            self.assertEqual([q["effect"] for q in snap["queue"]], ["speed_3x"])
            await asyncio.sleep(1.0)
            e3 = r.engine.effects["speed_3x"]
            self.assertEqual(r.fake.main_bytes(off(e3)), patch_bytes(e3["patches"][0]["restore"]))
            self.assertEqual(r.engine.snapshot()["queue"], [])
            self.assertTrue(any(c.startswith("pokeMain 0x47E09C 0x0808A852") for c in r.fake.commands))   # speed_3x appliqué

    async def test_gravity_filter_clamps_fall_speed(self):
        async with Rig() as r:
            r.fake._write(VY_ADDR, struct.pack("<f", -12.0))
            await r.engine.submit("low_gravity", "a", "t", manual=True)
            await asyncio.sleep(0.3)
            vy = struct.unpack("<f", r.fake._read(VY_ADDR, 4))[0]
            self.assertAlmostEqual(vy, -2.5, places=3)
            await asyncio.sleep(0.6)                                             # effet terminé : plus d'écriture
            r.fake._write(VY_ADDR, struct.pack("<f", -12.0))
            await asyncio.sleep(0.3)
            self.assertAlmostEqual(struct.unpack("<f", r.fake._read(VY_ADDR, 4))[0], -12.0, places=3)

    async def test_launch_up_writes_velocity(self):
        async with Rig() as r:
            await r.engine.submit("launch_up", "a", "t", manual=True)
            await asyncio.sleep(0.9)
            self.assertAlmostEqual(struct.unpack("<f", r.fake._read(VY_ADDR, 4))[0], 10.0, places=3)

    async def test_incoherent_pointer_value_is_refused(self):
        async with Rig() as r:
            r.fake._write(VY_ADDR, struct.pack("<f", 1e20))
            results = []

            async def done(status):
                results.append(status)

            await r.engine.submit("launch_up", "a", "t", manual=True, on_done=done)
            await asyncio.sleep(0.2)
            self.assertEqual(results, ["canceled"])

    async def test_panic_restores_everything_and_refunds_queue(self):
        async with Rig() as r:
            e = r.engine.effects["infinite_stamina"]
            e["duration_seconds"] = 30
            results = []

            async def done(status):
                results.append(status)

            await r.engine.submit("infinite_stamina", "a", "t", manual=True)
            await r.engine.submit("speed_2x", "b", "t", manual=True)
            await r.engine.submit("speed_3x", "c", "t", manual=True, on_done=done)     # restera en file
            await asyncio.sleep(0.2)
            await r.engine.panic()
            self.assertEqual(r.fake.main_bytes(off(e)), patch_bytes(e["patches"][0]["restore"]))
            self.assertEqual(results, ["canceled"])
            self.assertTrue(r.engine.paused)
            refused = await r.engine.submit("press_b", "d", "t", manual=True)
            self.assertFalse(refused["ok"])
            r.engine.resume()
            self.assertTrue((await r.engine.submit("press_b", "d", "t", manual=True))["ok"])

    async def test_restore_all_heals_leftover_patches(self):
        async with Rig() as r:
            e = r.engine.effects["time_stop"]
            r.fake._write(0x8004000000 + off(e), patch_bytes(e["patches"][0]["apply"]))
            self.assertEqual(await r.engine.restore_all(), 1)
            self.assertEqual(r.fake.main_bytes(off(e)), patch_bytes(e["patches"][0]["restore"]))

    async def test_twitch_rules_require_enabled_and_verified(self):
        async with Rig(max_queue=10) as r:
            r.engine.require_verified = True
            self.assertEqual(r.engine.check("press_a", manual=False), "effet non validé par le streamer")
            r.state.set_verified("press_a", True)
            self.assertIsNone(r.engine.check("press_a", manual=False))
            r.state.set_enabled("press_a", False)
            self.assertEqual(r.engine.check("press_a", manual=False), "effet désactivé")
            self.assertIsNone(r.engine.check("press_a", manual=True))                  # le test manuel reste possible
            self.assertIn("planifié", r.engine.check("kill_link", manual=True))
            r.engine.ready = False
            self.assertIn("console", r.engine.check("press_a", manual=True))

    async def test_queue_limit(self):
        async with Rig(max_queue=2) as r:
            r.engine._worker.cancel()                                                  # la file ne se vide plus
            for eid in ("press_a", "press_b"):
                self.assertTrue((await r.engine.submit(eid, "v", "t", manual=True))["ok"])
            self.assertEqual((await r.engine.submit("press_x", "v", "t", manual=True))["reason"], "file d'attente pleine")


class NativeFeaturesTests(unittest.IsolatedAsyncioTestCase):
    async def test_console_restores_by_itself_if_pc_vanishes(self):
        async with Rig() as r:
            e = r.engine.effects["infinite_stamina"]
            await r.link.poke_main(off(e), patch_bytes(e["patches"][0]["apply"]), ttl_ms=300)
            self.assertEqual(r.fake.main_bytes(off(e)), patch_bytes(e["patches"][0]["apply"]))
            await asyncio.sleep(0.6)                                   # aucun retour du PC : la console s'en charge
            self.assertEqual(r.fake.main_bytes(off(e)), patch_bytes(e["patches"][0]["restore"]))

    async def test_multi_part_patch_is_reverted_branch_first(self):
        async with Rig() as r:
            e = r.engine.effects["infinite_health"]
            await r.engine.submit("infinite_health", "a", "t", manual=True)
            await asyncio.sleep(0.2)
            for p in e["patches"]:
                self.assertEqual(r.fake.main_bytes(int(p["offset"], 16)), patch_bytes(p["apply"]), p["offset"])
            r.fake.commands.clear()
            await asyncio.sleep(0.7)
            pokes = [c.split()[1] for c in r.fake.commands if c.startswith("pokeMain")]
            self.assertEqual(pokes[0], "0x4407D0")                      # le branchement vers la cave d'abord
            for p in e["patches"]:
                self.assertEqual(r.fake.main_bytes(int(p["offset"], 16)), patch_bytes(p["restore"]), p["offset"])

    async def test_native_gravity_filter_runs_on_console(self):
        async with Rig() as r:
            r.fake._write(VY_ADDR, struct.pack("<f", -12.0))
            await r.engine.submit("low_gravity", "a", "t", manual=True)
            await asyncio.sleep(0.3)
            self.assertTrue(any(c.startswith("filterStart") for c in r.fake.commands))
            self.assertFalse(any(c.startswith("peekAbsolute") for c in r.fake.commands))   # plus de boucle côté PC
            self.assertAlmostEqual(struct.unpack("<f", r.fake._read(VY_ADDR, 4))[0], -2.5, places=3)
            await asyncio.sleep(0.8)
            self.assertEqual(r.fake.filters, {})

    async def test_panic_uses_native_commands(self):
        async with Rig() as r:
            r.engine.effects["infinite_stamina"]["duration_seconds"] = 30
            await r.engine.submit("infinite_stamina", "a", "t", manual=True)
            await r.engine.submit("low_gravity", "b", "t", manual=True)
            await asyncio.sleep(0.3)
            await r.engine.panic()
            self.assertIn("filterStopAll", r.fake.commands)
            self.assertEqual(r.fake.filters, {})
            self.assertEqual(r.fake.journal, {})

    async def test_errors_from_console_are_reported(self):
        from totk_cc.switch import SwitchError
        async with Rig() as r:
            with self.assertRaises(SwitchError) as ctx:
                await r.link._tell("fail")
            self.assertIn("refusé", str(ctx.exception))


class BotbaseModeTests(unittest.IsolatedAsyncioTestCase):
    async def test_legacy_mode_sends_no_hello_and_expects_no_ack(self):
        async with Rig(mode="botbase") as r:
            self.assertFalse(r.link.native)
            await r.engine.submit("press_a", "a", "t", manual=True)
            await r.engine.submit("infinite_stamina", "b", "t", manual=True)
            await asyncio.sleep(0.8)
            self.assertNotIn("hello", r.fake.commands)
            e = r.engine.effects["infinite_stamina"]
            self.assertEqual(r.fake.main_bytes(off(e)), patch_bytes(e["patches"][0]["restore"]))
            self.assertTrue(all(len(c.split()) <= 3 for c in r.fake.commands if c.startswith("pokeMain")))   # pas de ttl
            r.engine.effects["low_gravity"]["duration_seconds"] = 0.4
            r.fake._write(VY_ADDR, struct.pack("<f", -12.0))
            await r.engine.submit("low_gravity", "c", "t", manual=True)
            await asyncio.sleep(0.3)
            self.assertAlmostEqual(struct.unpack("<f", r.fake._read(VY_ADDR, 4))[0], -2.5, places=3)   # boucle côté PC


class FilterMathTests(unittest.TestCase):
    def test_filters(self):
        self.assertEqual(apply_filter(-10.0, {"min": -2.5}), -2.5)
        self.assertEqual(apply_filter(4.0, {"min": -2.5}), 4.0)
        self.assertAlmostEqual(apply_filter(-10.0, {"scale_neg": 1.1, "min": -35.0}), -11.0)
        self.assertEqual(apply_filter(-40.0, {"scale_neg": 1.1, "min": -35.0}), -35.0)
        self.assertAlmostEqual(apply_filter(5.0, {"scale_pos": 0.6}), 3.0)


if __name__ == "__main__":
    unittest.main()
