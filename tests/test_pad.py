import os
import pathlib
import struct
import unittest

from _helpers import ROOT  # noqa: F401
from totk_cc import pad as P


class SequenceParsingTests(unittest.TestCase):
    def test_same_grammar_as_the_sysmodule(self):
        steps = P.parse_sequence("A,W250,+X,W500,-X,%0,32767,W200,%0,0")
        kinds = [s[0] for s in steps]
        self.assertEqual(kinds, ["press", "wait", "release", "wait", "press", "wait", "release", "lstick", "wait", "lstick"])
        self.assertEqual(steps[7][2:], (0, 32767))
        self.assertEqual(P.parse_sequence("&-32768,5")[0][2:], (-32767, 5))                  # borné comme sur la console

    def test_rejections(self):
        for bad in ("", "A,HOME", "W99999", "%5", ",A", "Z", "+HOME", "W", "A," + ",".join(["W1"] * 300), "W10000," * 4 + "W10000"):
            with self.assertRaises(P.PadError, msg=bad):
                P.parse_sequence(bad)


class PadEngineTests(unittest.TestCase):
    def setUp(self):
        self.t = [0.0]
        self.backend = P.NullPad()
        self.e = P.PadEngine(self.backend, clock=lambda: self.t[0])

    def at(self, seconds):
        self.t[0] = seconds
        self.e.tick()
        return self.backend.states[-1]

    def test_timeline(self):
        self.e.click_seq("A,W250,+X,W500,-X,%0,32767,W200,%0,0")
        self.assertEqual(self.backend.states[-1][0], P.A)
        self.assertEqual(self.at(0.069)[0], P.A)
        self.assertEqual(self.at(0.071)[0], 0)
        self.assertEqual(self.at(0.33)[0], P.X)
        s = self.at(0.83)
        self.assertEqual((s[0], s[2]), (0, 32767))
        self.assertEqual(self.at(1.04)[1:], (0, 0, 0, 0))
        self.assertEqual(self.e.channels, [])

    def test_hold_watchdog_cancel_and_limits(self):
        self.e.click_seq("+ZL,W1000,W1000")
        self.assertEqual(self.backend.states[-1][0], P.ZL)
        self.assertEqual(self.at(19.0)[0], P.ZL)
        self.assertEqual(self.at(21.0)[0], 0)                                               # relâché de force après 20 s
        self.e.click_seq("+B,W5000,-B")
        self.e.click_cancel()
        self.assertEqual(self.backend.states[-1], (0, 0, 0, 0, 0))
        for _ in range(4):
            self.e.click_seq("W1000,A")                                                      # reste actif pendant l'attente
        with self.assertRaises(P.PadError):
            self.e.click_seq("W1000,A")

    def test_viewer_input_merges_with_the_physical_pad(self):
        class Reader:
            state = (P.A | P.ZR, 12000, -5000, 0, 8000)

            def poll(self):
                return self.state

            def close(self):
                pass

        r = Reader()
        e = P.PadEngine(self.backend, r, clock=lambda: self.t[0])
        e.tick()
        self.assertEqual(self.backend.states[-1], (P.A | P.ZR, 12000, -5000, 0, 8000))      # relais pur
        e.click_seq("+X,%0,32767,W3000,-X,%0,0")
        self.assertEqual(self.backend.states[-1][0], P.A | P.ZR | P.X)                      # boutons ajoutés
        self.assertEqual(self.backend.states[-1][1:3], (0, 32767))                          # le spectateur reprend le stick gauche
        self.assertEqual(self.backend.states[-1][3:], (0, 8000))                            # pas le droit
        self.t[0] = 3.5
        e.tick()
        self.assertEqual(self.backend.states[-1][1:3], (12000, -5000))                      # la vraie manette reprend la main

    def test_backend_failure_is_recorded_not_raised(self):
        class Broken:
            def set_state(self, *a):
                raise P.PadError("périphérique disparu")

            def close(self):
                pass

        e = P.PadEngine(Broken(), clock=lambda: 0.0)
        e.click_seq("A")
        self.assertIn("disparu", e.error)

    def test_close_releases_everything(self):
        self.e.click_seq("+A")
        self.e.close()
        self.assertEqual(self.backend.states[-1], (0, 0, 0, 0, 0))
        self.assertTrue(self.backend.closed)


class BackendTests(unittest.TestCase):
    def make_uinput(self, layout):
        pad = P.UInputPad.__new__(P.UInputPad)                                              # sans ouvrir /dev/uinput
        pad.layout, pad.cache = layout, {}
        return pad

    def test_layouts_and_axis_directions(self):
        pos, lab = self.make_uinput("position"), self.make_uinput("label")
        self.assertEqual(pos.translate(P.A, 0, 0, 0, 0)[(P.EV_KEY, P.KEYS["B"])], 1)         # position : A de la Switch = bouton de droite
        self.assertEqual(lab.translate(P.A, 0, 0, 0, 0)[(P.EV_KEY, P.KEYS["A"])], 1)
        t = pos.translate(P.ZL | P.DUP | P.DRIGHT, 100, 32767, -50, -32768)
        self.assertEqual(t[(P.EV_ABS, P.ABS_Z)], 255)
        self.assertEqual(t[(P.EV_ABS, P.ABS_HAT0Y)], -1)                                     # haut = négatif sous Linux
        self.assertEqual(t[(P.EV_ABS, P.ABS_HAT0X)], 1)
        self.assertEqual(t[(P.EV_ABS, P.ABS_Y)], -32767)                                     # stick poussé vers l'avant
        self.assertEqual(t[(P.EV_ABS, P.ABS_RY)], 32767)

    def test_event_and_device_encoding(self):
        ev = P.UInputPad.event(P.EV_KEY, 0x130, 1, now=12.5)
        self.assertEqual(len(ev), struct.calcsize("llHHi"))
        self.assertEqual(struct.unpack("llHHi", ev), (12, 500000, P.EV_KEY, 0x130, 1))
        blob = P.uinput_device_blob()
        self.assertEqual(len(blob), 1116)                                                    # sizeof(struct uinput_user_dev)
        _, bus, vendor, product, _, _ = struct.unpack_from("80sHHHHi", blob)
        self.assertEqual((bus, vendor, product), (3, 0x045E, 0x028E))                        # se présente comme une manette Xbox 360

    def test_unavailable_backends_explain_themselves(self):
        if not os.path.exists("/dev/uinput"):
            with self.assertRaises(P.PadError) as ctx:
                P.UInputPad()
            self.assertIn("YUZU.md", str(ctx.exception))
        try:
            import vgamepad  # noqa: F401
        except ImportError:
            with self.assertRaises(P.PadError) as ctx:
                P.ViGEmPad()
            self.assertIn("vgamepad", str(ctx.exception))
        self.assertIsInstance(P.make_backend("none"), P.NullPad)
        with self.assertRaises(P.PadError):
            P.make_backend("inconnu")
        self.assertIsNone(P.make_reader(False))


class ReaderTests(unittest.TestCase):
    def test_the_virtual_pad_is_never_relayed_as_a_physical_one(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            dev, sys_ = pathlib.Path(tmp, "dev"), pathlib.Path(tmp, "sys")
            for n, name in ((0, P.VIRTUAL_NAME), (1, "Xbox Wireless Controller")):
                (dev).mkdir(exist_ok=True)
                (dev / f"js{n}").touch()
                (sys_ / f"js{n}" / "device").mkdir(parents=True)
                (sys_ / f"js{n}" / "device" / "name").write_text(name + "\n")
            self.assertEqual(P.pick_joystick(str(dev), str(sys_)), str(dev / "js1"))        # js0 est notre propre manette
            (dev / "js1").unlink()
            self.assertIsNone(P.pick_joystick(str(dev), str(sys_)))

    def test_xinput_reader_skips_the_virtual_index(self):
        class Dll:
            def XInputGetState(self, index, ref):
                self.asked.append(index)
                return 0 if index == 2 else 1

            asked = []

        reader = P.XInputReader.__new__(P.XInputReader)
        reader.ctypes, reader.layout, reader.exclude, reader.dll = __import__("ctypes"), "position", 0, Dll()
        reader.State = lambda: type("S", (), {"Gamepad": type("G", (), dict(wButtons=0, bLeftTrigger=0, bRightTrigger=0, sThumbLX=0, sThumbLY=0, sThumbRX=0, sThumbRY=0))()})()
        reader.ctypes = type("C", (), {"byref": staticmethod(lambda x: x)})
        self.assertEqual(reader.poll(), (0, 0, 0, 0, 0))
        self.assertNotIn(0, Dll.asked)                                                       # l'index de la manette virtuelle n'est jamais lu
        self.assertIn(2, Dll.asked)

    def test_passthrough_is_the_exact_inverse_of_the_output_mapping(self):
        for layout in ("position", "label"):
            for xname in ("A", "B", "X", "Y"):
                buttons = P.xinput_to_internal(P.XI[xname], 0, 0, 0, 0, 0, 0, layout)[0]
                internal = next(n for n, m in P.NAMES.items() if m == buttons)
                self.assertEqual(P.xbox_name(internal, layout), xname, (layout, xname))

    def test_xinput_conversion(self):
        b, lx, ly, rx, ry = P.xinput_to_internal(P.XI["L"] | P.XI["DUP"], 200, 50, 3000, 20000, -32768, 0)
        self.assertEqual(b, P.L | P.DUP | P.ZL)
        self.assertEqual((lx, ly, rx, ry), (0, 20000, -32767, 0))                            # zone morte, bornes

    def test_joystick_device_events(self):
        r, w = os.pipe()
        os.set_blocking(r, False)
        reader = P.JoystickReader(fd=r, layout="position")
        for etype, number, value in [(1, 0, 1), (2, 0, 20000), (2, 1, 20000), (2, 2, 32767), (2, 6, -32767), (0x81, 7, 0)]:
            os.write(w, P.JS_EVENT.pack(0, value, etype, number))
        b, lx, ly, rx, ry = reader.poll()
        self.assertEqual(b, P.B | P.ZL | P.DLEFT)                                            # A Xbox -> B interne (disposition position)
        self.assertEqual((lx, ly, rx, ry), (20000, -20000, 0, 0))                            # haut = positif en interne
        os.write(w, P.JS_EVENT.pack(0, 0, 1, 0))
        self.assertEqual(reader.poll()[0], P.ZL | P.DLEFT)
        reader.close()
        os.close(w)


if __name__ == "__main__":
    unittest.main()
