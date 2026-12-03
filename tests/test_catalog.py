import copy
import json
import unittest

from _helpers import ROOT, load_catalog
from totk_cc.catalog import CatalogError, build_sequence, patch_bytes, validate


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.catalog = load_catalog()
        self.effects = {e["id"]: e for e in self.catalog["effects"]}

    def test_schema_and_unique_ids(self):
        self.assertEqual(self.catalog["schema_version"], 2)
        ids = [e["id"] for e in self.catalog["effects"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_target_game_version(self):
        game = self.catalog["game"]
        self.assertEqual(game["version"], "1.4.3")
        self.assertEqual(game["build_id_prefix"], "277178B7DBA1B6D4")
        self.assertEqual(game["title_id"], "0100F2C0115B6000")

    def test_dangerous_effects_disabled_by_default(self):
        self.assertFalse(self.effects["kill_link"]["enabled"])
        self.assertTrue(self.effects["kill_link"]["parameters"]["confirmation"])
        for e in self.catalog["effects"]:
            if e["risk"] == "high":
                self.assertFalse(e["enabled"], e["id"])

    def test_planned_effects_never_enabled(self):
        for e in self.catalog["effects"]:
            if e["kind"] == "planned":
                self.assertFalse(e["enabled"], e["id"])

    def test_patch_encoding_matches_known_cheat_values(self):
        # 0x0047E09C : MOV W8,#imm16,LSL#16 -> constantes float 1.0, 2.0, 3.0, 10.0
        self.assertEqual(self.effects["speed_2x"]["patches"][0]["apply"], "52A80008")
        self.assertEqual(self.effects["speed_3x"]["patches"][0]["apply"], "52A80808")
        self.assertEqual(self.effects["speed_10x"]["patches"][0]["apply"], "52A82408")
        self.assertEqual(self.effects["speed_2x"]["patches"][0]["restore"], "52A7F008")
        self.assertEqual(self.effects["speed_slow"]["patches"][0]["apply"], "52A7E008")
        self.assertEqual(patch_bytes("1E204040"), bytes([0x40, 0x40, 0x20, 0x1E]))

    def test_every_patch_can_be_restored(self):
        for e in self.catalog["effects"]:
            if e["kind"] == "patch":
                for p in e["patches"]:
                    self.assertNotEqual(p["apply"].upper(), p["restore"].upper(), e["id"])

    def test_code_caves_are_written_first_and_removed_last(self):
        for e in self.catalog["effects"]:
            if e["kind"] != "patch":
                continue
            flags = [p["restore"] == "00000000" for p in e["patches"]]       # True = cave de code
            if any(flags) and not all(flags):
                self.assertEqual(flags, sorted(flags, reverse=True), e["id"])  # caves d'abord, branchements ensuite

    def test_new_effects_match_cheat_list(self):
        self.assertEqual(self.effects["infinite_health"]["patches"][-1],
                         {"offset": "0x004407D0", "apply": "149DE607", "restore": "F9400008"})
        self.assertEqual(self.effects["time_rewind"]["patches"][0]["apply"], "1E37D009")
        self.assertEqual(self.effects["longer_days_4x"]["group"], "time")
        self.assertEqual(self.effects["damage_x2"]["group"], self.effects["damage_x4"]["group"])

    def test_button_sequences(self):
        self.assertEqual(build_sequence(self.effects["press_x"]), ("X", 100))
        self.assertEqual(build_sequence(self.effects["hold_zl"]), ("+ZL,W5000,-ZL", 5000))
        seq, ms = build_sequence(self.effects["mash_x"])
        self.assertEqual(seq.count("X"), 8)
        self.assertEqual(ms, 8 * 350)
        self.assertEqual(build_sequence(self.effects["walk_forward"])[0], "%0,32767,W2500,%0,0")
        self.assertEqual(build_sequence(self.effects["camera_spin"])[0], "&32767,0,W1200,&0,0")

    def test_validation_rejects_bad_data(self):
        for mutate in (
            lambda c: c["effects"][0].update(cost=0),
            lambda c: c["effects"][0].update(id="Bad Id"),
            lambda c: c["effects"][0]["patches"][0].update(offset="31D398"),
            lambda c: c["effects"][0]["patches"][0].update(apply="ZZ"),
            lambda c: c["effects"].append(copy.deepcopy(c["effects"][0])),
            lambda c: c["effects"][0].update(duration_seconds=0),
            lambda c: self._by_id(c, "press_a").update(button="HOME"),
            lambda c: self._by_id(c, "low_gravity").update(pointer="nope"),
            lambda c: self._by_id(c, "speed_10x").update(enabled=True),
            lambda c: self._by_id(c, "launch_up").update(value=1e9),
        ):
            data = copy.deepcopy(self.catalog)
            mutate(data)
            with self.assertRaises(CatalogError):
                validate(data)

    @staticmethod
    def _by_id(data, eid):
        return next(e for e in data["effects"] if e["id"] == eid)

    def test_overlapping_patches_need_a_group(self):
        data = copy.deepcopy(self.catalog)
        self._by_id(data, "speed_2x").pop("group")
        with self.assertRaises(CatalogError):
            validate(data)


if __name__ == "__main__":
    unittest.main()
