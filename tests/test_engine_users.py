import asyncio
import unittest

from _helpers import Rig
from totk_cc.catalog import patch_bytes


class UserRulesTests(unittest.IsolatedAsyncioTestCase):
    async def test_unstable_commands_can_be_disabled(self):
        async with Rig(disable_unstable=True) as r:
            self.assertTrue(r.catalog["effects"][0] is not None)
            low = r.engine.effects["low_gravity"]
            self.assertTrue(low["unstable"])
            res = await r.engine.submit("low_gravity", "a", "t", manual=True)
            self.assertEqual(res, {"ok": False, "reason": "commande instable désactivée"})     # même pour un test manuel
            ok = await r.engine.submit("press_a", "a", "t", manual=True)
            self.assertTrue(ok["ok"])
            r.engine.disable_unstable = False
            self.assertTrue((await r.engine.submit("low_gravity", "a", "t", manual=True))["ok"])

    async def test_per_user_cooldown_and_queue_limit(self):
        async with Rig(user_cooldown=5.0, max_queue_per_user=2) as r:
            meta = {"user_key": "alice"}
            self.assertTrue((await r.engine.submit("press_a", "Alice", "twitch", meta=meta))["ok"])
            again = await r.engine.submit("press_b", "Alice", "twitch", meta=meta)
            self.assertFalse(again["ok"])
            self.assertIn("doit attendre", again["reason"])
            self.assertTrue((await r.engine.submit("press_b", "Bob", "twitch", meta={"user_key": "bob"}))["ok"])
        async with Rig(max_queue_per_user=2) as r:
            r.engine._worker.cancel()                                                         # la file ne se vide plus
            for eid in ("press_a", "press_b"):
                self.assertTrue((await r.engine.submit(eid, "A", "twitch", meta={"user_key": "a"}))["ok"])
            third = await r.engine.submit("press_x", "A", "twitch", meta={"user_key": "a"})
            self.assertEqual(third["reason"], "trop de demandes en attente pour ce spectateur")
            self.assertTrue((await r.engine.submit("press_x", "B", "twitch", meta={"user_key": "b"}))["ok"])

    async def test_stop_job_reverts_an_active_patch(self):
        async with Rig() as r:
            e = r.engine.effects["infinite_stamina"]
            e["duration_seconds"] = 30
            events = []
            r.engine.listener = lambda kind, **info: events.append((kind, info.get("meta")))
            await r.engine.submit("infinite_stamina", "a", "t", manual=True, meta={"entry_id": 7})
            await asyncio.sleep(0.2)
            job_id = next(iter(r.engine.active))
            self.assertTrue(await r.engine.stop_job(job_id))
            self.assertEqual(r.fake.main_bytes(int(e["patches"][0]["offset"], 16)), patch_bytes(e["patches"][0]["restore"]))
            self.assertEqual(r.engine.active, {})
            self.assertNotIn("infinite_stamina", r.engine.cooldowns)
            self.assertFalse(await r.engine.stop_job(job_id))                                 # déjà arrêté
            self.assertEqual([k for k, _ in events], ["applied", "stopped"])
            self.assertEqual(events[0][1], {"entry_id": 7})

    async def test_stop_job_removes_a_queued_job(self):
        async with Rig() as r:
            r.engine._worker.cancel()
            await r.engine.submit("press_a", "a", "t", manual=True)
            job = r.engine.queue[0]
            self.assertTrue(await r.engine.stop_job(job.id))
            self.assertEqual(len(r.engine.queue), 0)
            self.assertTrue((await r.engine.submit("press_a", "a", "t", manual=True))["ok"])   # la recharge a été annulée

    async def test_cancel_user_stops_only_that_user(self):
        async with Rig() as r:
            r.engine.effects["infinite_stamina"]["duration_seconds"] = 30
            r.engine.effects["stealth_mode"]["duration_seconds"] = 30
            await r.engine.submit("infinite_stamina", "Alice", "t", meta={"user_key": "alice"}, manual=True)
            await r.engine.submit("stealth_mode", "Bob", "t", meta={"user_key": "bob"}, manual=True)
            await asyncio.sleep(0.3)
            self.assertEqual(len(r.engine.active), 2)
            stopped = await r.engine.cancel_user("alice")
            self.assertEqual(len(stopped), 1)
            self.assertEqual([a["viewer"] for a in r.engine.active.values()], ["Bob"])

    async def test_native_gravity_filter_stopped_by_stop_job(self):
        async with Rig() as r:
            r.engine.effects["low_gravity"]["duration_seconds"] = 30
            await r.engine.submit("low_gravity", "a", "t", manual=True)
            await asyncio.sleep(0.3)
            self.assertEqual(len(r.fake.filters), 1)
            await r.engine.stop_job(next(iter(r.engine.active)))
            self.assertEqual(r.fake.filters, {})


if __name__ == "__main__":
    unittest.main()
