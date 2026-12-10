"""Manette virtuelle pour les émulateurs : séquences de boutons (même grammaire que le sysmodule), fusion avec la vraie manette,
sorties uinput (Linux) ou ViGEm (Windows, module `vgamepad`).

En interne, tout est exprimé en boutons de Switch. Le « layout » indique comment ils sont présentés à l'émulateur :
  position : A->Xbox B, B->Xbox A, X->Xbox Y, Y->Xbox X (l'ordre physique de la Switch ; défaut de Yuzu avec une manette Xbox)
  label    : A->Xbox A, etc. (selon les étiquettes)
"""
import asyncio
import os
import struct
import sys
import time

from .switch import SwitchError

A, B, X, Y, LSTICK, RSTICK, L, R, ZL, ZR, PLUS, MINUS, DLEFT, DUP, DRIGHT, DDOWN = (1 << i for i in range(16))
NAMES = {"A": A, "B": B, "X": X, "Y": Y, "LSTICK": LSTICK, "RSTICK": RSTICK, "L": L, "R": R, "ZL": ZL, "ZR": ZR, "PLUS": PLUS,
         "MINUS": MINUS, "DLEFT": DLEFT, "DUP": DUP, "DRIGHT": DRIGHT, "DDOWN": DDOWN}
MAX_STEPS, MAX_WAIT_MS, MAX_SEQ_MS, MAX_HOLD_S, MAX_CHANNELS = 256, 10000, 30000, 20.0, 4
SWAP = {"A": "B", "B": "A", "X": "Y", "Y": "X"}


class PadError(SwitchError):
    pass


def _clamp(v):
    return max(-32767, min(32767, int(v)))


def parse_sequence(seq, click_ms=70):
    """A,W250,+X,W500,-X,%0,32767,W2000,%0,0  ->  liste d'étapes (type, bouton, x, y). Même règles que le sysmodule."""
    steps, total = [], 0
    tokens = seq.split(",")
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if not t:
            raise PadError("séquence : jeton vide")
        if t[0] == "W":
            if not t[1:].isdigit() or int(t[1:]) > MAX_WAIT_MS:
                raise PadError("séquence : attente invalide")
            steps.append(("wait", int(t[1:]), 0, 0))
            total += int(t[1:])
        elif t[0] in "%&":
            try:
                x, y = int(t[1:]), int(tokens[i + 1])
            except (ValueError, IndexError):
                raise PadError("séquence : stick invalide") from None
            steps.append(("lstick" if t[0] == "%" else "rstick", 0, _clamp(x), _clamp(y)))
            i += 1
        elif t[0] in "+-":
            if t[1:] not in NAMES:
                raise PadError("séquence : bouton inconnu")
            steps.append(("press" if t[0] == "+" else "release", NAMES[t[1:]], 0, 0))
        else:
            if t not in NAMES:
                raise PadError("séquence : bouton inconnu")
            steps += [("press", NAMES[t], 0, 0), ("wait", click_ms, 0, 0), ("release", NAMES[t], 0, 0)]
            total += click_ms
        i += 1
        if len(steps) > MAX_STEPS or total > MAX_SEQ_MS:
            raise PadError("séquence trop longue")
    if not steps:
        raise PadError("séquence vide")
    return steps


# ------------------------------------------------------------------------------------------
# Sorties
# ------------------------------------------------------------------------------------------
def xbox_name(switch_name, layout):
    return SWAP.get(switch_name, switch_name) if layout == "position" else switch_name


class NullPad:
    """Sortie factice : mémorise les états (tests, ou manette virtuelle indisponible)."""

    def __init__(self):
        self.states, self.closed = [], False

    def set_state(self, buttons, lx, ly, rx, ry):
        self.states.append((buttons, lx, ly, rx, ry))

    def close(self):
        self.closed = True


EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
KEYS = {"A": 0x130, "B": 0x131, "X": 0x133, "Y": 0x134, "L": 0x136, "R": 0x137, "MINUS": 0x13A, "PLUS": 0x13B, "LSTICK": 0x13D, "RSTICK": 0x13E}
ABS_X, ABS_Y, ABS_Z, ABS_RX, ABS_RY, ABS_RZ, ABS_HAT0X, ABS_HAT0Y = 0, 1, 2, 3, 4, 5, 0x10, 0x11
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_ABSBIT, UI_DEV_CREATE, UI_DEV_DESTROY = 0x40045564, 0x40045565, 0x40045567, 0x5501, 0x5502


def uinput_device_blob(name=b"TOTK Crowd Control virtual pad"):
    """Structure uinput_user_dev : se fait passer pour une manette Xbox 360 (045e:028e), reconnue telle quelle par SDL/Yuzu."""
    absmax, absmin, absfuzz, absflat = [0] * 64, [0] * 64, [0] * 64, [0] * 64
    for code in (ABS_X, ABS_Y, ABS_RX, ABS_RY):
        absmax[code], absmin[code], absfuzz[code], absflat[code] = 32767, -32768, 16, 128
    for code in (ABS_Z, ABS_RZ):
        absmax[code] = 255
    for code in (ABS_HAT0X, ABS_HAT0Y):
        absmax[code], absmin[code] = 1, -1
    return struct.pack("80sHHHHi" + "64i" * 4, name, 3, 0x045E, 0x028E, 0x0110, 0, *absmax, *absmin, *absfuzz, *absflat)


class UInputPad:
    """Manette virtuelle Linux (/dev/uinput). Droits requis : voir docs/YUZU.md."""

    def __init__(self, layout="position"):
        try:
            import fcntl
            self._fcntl = fcntl
            self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        except (ImportError, OSError) as exc:
            raise PadError(f"/dev/uinput inaccessible ({exc}) : voir docs/YUZU.md (droits uinput)") from exc
        self.layout, self.cache = layout, {}
        ioctl = self._fcntl.ioctl
        for ev in (EV_KEY, EV_ABS, EV_SYN):
            ioctl(self.fd, UI_SET_EVBIT, ev)
        for code in KEYS.values():
            ioctl(self.fd, UI_SET_KEYBIT, code)
        for code in (ABS_X, ABS_Y, ABS_Z, ABS_RX, ABS_RY, ABS_RZ, ABS_HAT0X, ABS_HAT0Y):
            ioctl(self.fd, UI_SET_ABSBIT, code)
        os.write(self.fd, uinput_device_blob())
        ioctl(self.fd, UI_DEV_CREATE)

    @staticmethod
    def event(etype, code, value, now=None):
        t = time.time() if now is None else now
        return struct.pack("llHHi", int(t), int((t % 1) * 1e6), etype, code, value)

    def translate(self, buttons, lx, ly, rx, ry):
        """Etat interne -> {(type, code): valeur} en nomenclature evdev (y inversé : en haut = négatif sous Linux)."""
        out = {}
        for name, mask in NAMES.items():
            xn = xbox_name(name, self.layout)
            if xn in KEYS:
                out[(EV_KEY, KEYS[xn])] = 1 if buttons & mask else 0
        out[(EV_ABS, ABS_Z)] = 255 if buttons & ZL else 0
        out[(EV_ABS, ABS_RZ)] = 255 if buttons & ZR else 0
        out[(EV_ABS, ABS_HAT0X)] = (1 if buttons & DRIGHT else 0) - (1 if buttons & DLEFT else 0)
        out[(EV_ABS, ABS_HAT0Y)] = (1 if buttons & DDOWN else 0) - (1 if buttons & DUP else 0)
        out[(EV_ABS, ABS_X)], out[(EV_ABS, ABS_Y)] = _clamp(lx), -_clamp(ly)
        out[(EV_ABS, ABS_RX)], out[(EV_ABS, ABS_RY)] = _clamp(rx), -_clamp(ry)
        return out

    def set_state(self, buttons, lx, ly, rx, ry):
        changed = {k: v for k, v in self.translate(buttons, lx, ly, rx, ry).items() if self.cache.get(k) != v}
        if not changed:
            return
        blob = b"".join(self.event(t, c, v) for (t, c), v in changed.items()) + self.event(EV_SYN, 0, 0)
        try:
            os.write(self.fd, blob)
        except OSError as exc:
            raise PadError(f"écriture uinput impossible : {exc}") from exc
        self.cache.update(changed)

    def close(self):
        try:
            self._fcntl.ioctl(self.fd, UI_DEV_DESTROY)
            os.close(self.fd)
        except Exception:
            pass


class ViGEmPad:
    """Manette virtuelle Windows : pilote ViGEmBus + module Python `vgamepad` (pip install vgamepad)."""

    def __init__(self, layout="position"):
        try:
            import vgamepad as vg
        except ImportError as exc:
            raise PadError("module vgamepad absent : « pip install vgamepad » et installer le pilote ViGEmBus (voir docs/YUZU.md)") from exc
        try:
            self.vg, self.pad = vg, vg.VX360Gamepad()
        except Exception as exc:
            raise PadError(f"manette virtuelle impossible (pilote ViGEmBus installé ?) : {exc}") from exc
        self.layout, self.down = layout, set()
        try:
            self.xinput_index = self.pad.get_index()                                  # numéro XInput de la manette virtuelle
        except Exception:
            self.xinput_index = None
        self.xbtn = {"A": "XUSB_GAMEPAD_A", "B": "XUSB_GAMEPAD_B", "X": "XUSB_GAMEPAD_X", "Y": "XUSB_GAMEPAD_Y",
                     "L": "XUSB_GAMEPAD_LEFT_SHOULDER", "R": "XUSB_GAMEPAD_RIGHT_SHOULDER", "PLUS": "XUSB_GAMEPAD_START",
                     "MINUS": "XUSB_GAMEPAD_BACK", "LSTICK": "XUSB_GAMEPAD_LEFT_THUMB", "RSTICK": "XUSB_GAMEPAD_RIGHT_THUMB",
                     "DUP": "XUSB_GAMEPAD_DPAD_UP", "DDOWN": "XUSB_GAMEPAD_DPAD_DOWN", "DLEFT": "XUSB_GAMEPAD_DPAD_LEFT",
                     "DRIGHT": "XUSB_GAMEPAD_DPAD_RIGHT"}

    def set_state(self, buttons, lx, ly, rx, ry):
        want = set()
        for name, mask in NAMES.items():
            if buttons & mask and xbox_name(name, self.layout) in self.xbtn:
                want.add(xbox_name(name, self.layout))
        for name in want - self.down:
            self.pad.press_button(button=getattr(self.vg.XUSB_BUTTON, self.xbtn[name]))
        for name in self.down - want:
            self.pad.release_button(button=getattr(self.vg.XUSB_BUTTON, self.xbtn[name]))
        self.down = want
        self.pad.left_trigger(value=255 if buttons & ZL else 0)
        self.pad.right_trigger(value=255 if buttons & ZR else 0)
        self.pad.left_joystick(x_value=_clamp(lx), y_value=_clamp(ly))          # XInput : en haut = positif
        self.pad.right_joystick(x_value=_clamp(rx), y_value=_clamp(ry))
        self.pad.update()

    def close(self):
        try:
            self.pad.reset()
            self.pad.update()
        except Exception:
            pass


def make_backend(name="auto", layout="position"):
    name = (name or "auto").lower()
    if name == "auto":
        name = "vigem" if sys.platform == "win32" else "uinput"
    if name == "uinput":
        return UInputPad(layout)
    if name == "vigem":
        return ViGEmPad(layout)
    if name in ("none", "null"):
        return NullPad()
    raise PadError(f"type de manette virtuelle inconnu : {name}")


# ------------------------------------------------------------------------------------------
# Lecture de la vraie manette (pour la fusionner avec les ordres des spectateurs)
# ------------------------------------------------------------------------------------------
XI = {"DUP": 0x1, "DDOWN": 0x2, "DLEFT": 0x4, "DRIGHT": 0x8, "PLUS": 0x10, "MINUS": 0x20, "LSTICK": 0x40, "RSTICK": 0x80,
      "L": 0x100, "R": 0x200, "A": 0x1000, "B": 0x2000, "X": 0x4000, "Y": 0x8000}
DEADZONE = 6000


def deadzone(v):
    return 0 if abs(v) < DEADZONE else _clamp(v)


def xinput_to_internal(wbuttons, lt, rt, lx, ly, rx, ry, layout="position"):
    """État XInput (étiquettes Xbox) -> état interne tel que la manette virtuelle le restitue à l'identique."""
    buttons = 0
    for xname, flag in XI.items():
        if wbuttons & flag:
            buttons |= NAMES[xbox_name(xname, layout) if xname in SWAP else xname]       # le swap est son propre inverse
    if lt > 100:
        buttons |= ZL
    if rt > 100:
        buttons |= ZR
    return buttons, deadzone(lx), deadzone(ly), deadzone(rx), deadzone(ry)


class XInputReader:
    def __init__(self, layout="position", exclude=None):
        import ctypes
        self.ctypes, self.layout, self.exclude = ctypes, layout, exclude

        class Gamepad(ctypes.Structure):
            _fields_ = [("wButtons", ctypes.c_ushort), ("bLeftTrigger", ctypes.c_ubyte), ("bRightTrigger", ctypes.c_ubyte),
                        ("sThumbLX", ctypes.c_short), ("sThumbLY", ctypes.c_short), ("sThumbRX", ctypes.c_short), ("sThumbRY", ctypes.c_short)]

        class State(ctypes.Structure):
            _fields_ = [("dwPacketNumber", ctypes.c_uint32), ("Gamepad", Gamepad)]

        self.State = State
        for dll in ("xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll"):
            try:
                self.dll = ctypes.WinDLL(dll)
                break
            except OSError:
                continue
        else:
            raise PadError("XInput introuvable")

    def poll(self):
        for index in range(4):
            if index == self.exclude:
                continue                                                             # c'est notre manette virtuelle : jamais relayée
            state = self.State()
            if self.dll.XInputGetState(index, self.ctypes.byref(state)) == 0:
                g = state.Gamepad
                return xinput_to_internal(g.wButtons, g.bLeftTrigger, g.bRightTrigger, g.sThumbLX, g.sThumbLY, g.sThumbRX, g.sThumbRY, self.layout)
        return (0, 0, 0, 0, 0)                                                       # pas de manette physique branchée

    def close(self):
        pass


JS_BUTTONS = {0: "A", 1: "B", 2: "X", 3: "Y", 4: "L", 5: "R", 6: "MINUS", 7: "PLUS", 9: "LSTICK", 10: "RSTICK"}
JS_EVENT = struct.Struct("<IhBB")


class JoystickReader:
    """Lecture de /dev/input/js* (disposition du pilote xpad : manettes Xbox et compatibles)."""

    def __init__(self, path="/dev/input/js0", layout="position", fd=None):
        self.layout, self.buttons, self.axes = layout, {}, {}
        try:
            self.fd = fd if fd is not None else os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            raise PadError(f"manette physique illisible ({path}) : {exc}") from exc
        self.buf = b""

    def feed(self, etype, number, value):
        etype &= 0x7F                                                                # bit 0x80 = événement initial
        if etype == 1:
            self.buttons[number] = bool(value)
        elif etype == 2:
            self.axes[number] = value

    def poll(self):
        while True:
            try:
                chunk = os.read(self.fd, JS_EVENT.size * 32)
            except BlockingIOError:
                break
            except OSError:
                break
            if not chunk:
                break
            self.buf += chunk
        while len(self.buf) >= JS_EVENT.size:
            _, value, etype, number = JS_EVENT.unpack(self.buf[:JS_EVENT.size])
            self.buf = self.buf[JS_EVENT.size:]
            self.feed(etype, number, value)
        buttons = 0
        for num, name in JS_BUTTONS.items():
            if self.buttons.get(num):
                buttons |= NAMES[xbox_name(name, self.layout) if name in SWAP else name]
        if self.axes.get(2, -32767) > 0:
            buttons |= ZL
        if self.axes.get(5, -32767) > 0:
            buttons |= ZR
        hx, hy = self.axes.get(6, 0), self.axes.get(7, 0)
        buttons |= (DLEFT if hx < 0 else 0) | (DRIGHT if hx > 0 else 0) | (DUP if hy < 0 else 0) | (DDOWN if hy > 0 else 0)
        g = self.axes.get
        return buttons, deadzone(g(0, 0)), deadzone(-g(1, 0)), deadzone(g(3, 0)), deadzone(-g(4, 0))

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


VIRTUAL_NAME = "TOTK Crowd Control virtual pad"


def js_device_name(n, sysfs="/sys/class/input"):
    try:
        with open(f"{sysfs}/js{n}/device/name", encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def pick_joystick(devroot="/dev/input", sysfs="/sys/class/input"):
    """Premier /dev/input/js* qui n'est pas notre propre manette virtuelle (sinon les ordres des spectateurs seraient relus)."""
    for n in range(16):
        path = f"{devroot}/js{n}"
        if os.path.exists(path) and VIRTUAL_NAME not in js_device_name(n, sysfs):
            return path
    return None


def make_reader(enabled, layout="position", backend=None):
    if not enabled:
        return None
    if sys.platform == "win32":
        if isinstance(backend, ViGEmPad) and backend.xinput_index is None:
            raise PadError("numéro XInput de la manette virtuelle inconnu : relais désactivé pour éviter une boucle (mettre à jour vgamepad)")
        return XInputReader(layout, getattr(backend, "xinput_index", None))
    path = pick_joystick()
    if path is None:
        raise PadError("aucune manette physique trouvée (/dev/input/js*)")
    return JoystickReader(path, layout)


# ------------------------------------------------------------------------------------------
# Moteur : séquences, minuteries de sécurité, fusion
# ------------------------------------------------------------------------------------------
class PadEngine:
    def __init__(self, backend, reader=None, click_ms=70, clock=time.monotonic):
        self.backend, self.reader, self.click_ms, self.clock = backend, reader, click_ms, clock
        self.buttons = 0
        self.sticks = [0, 0, 0, 0]
        self.held_since = {}
        self.channels = []
        self._last = None
        self.error = ""

    # commandes (même sémantique que le sysmodule)
    def click_seq(self, seq):
        steps = parse_sequence(seq, self.click_ms)
        self.channels = [c for c in self.channels if c["idx"] < len(c["steps"])]
        if len(self.channels) >= MAX_CHANNELS:
            raise PadError("trop de séquences en cours")
        self.channels.append({"steps": steps, "idx": 0, "due": self.clock()})
        self.tick()

    def click_cancel(self):
        self.channels, self.buttons, self.sticks, self.held_since = [], 0, [0, 0, 0, 0], {}
        self.tick()

    def release(self, name):
        if name in NAMES:
            self.buttons &= ~NAMES[name]
            self.tick()

    def tick(self):
        now = self.clock()
        for ch in self.channels:
            while ch["idx"] < len(ch["steps"]) and now >= ch["due"]:
                kind, a, x, y = ch["steps"][ch["idx"]]
                if kind == "press":
                    self.buttons |= a
                    self.held_since[a] = now
                elif kind == "release":
                    self.buttons &= ~a
                elif kind == "lstick":
                    self.sticks[0], self.sticks[1] = x, y
                elif kind == "rstick":
                    self.sticks[2], self.sticks[3] = x, y
                else:
                    ch["due"] += a / 1000
                ch["idx"] += 1
        self.channels = [c for c in self.channels if c["idx"] < len(c["steps"])]
        for mask, t in list(self.held_since.items()):                               # aucun bouton ne reste bloqué
            if not self.buttons & mask:
                del self.held_since[mask]
            elif now - t > MAX_HOLD_S:
                self.buttons &= ~mask
                del self.held_since[mask]
        self._push()

    def effective(self):
        pb, plx, ply, prx, pry = self.reader.poll() if self.reader else (0, 0, 0, 0, 0)
        lx, ly = (self.sticks[0], self.sticks[1]) if (self.sticks[0] or self.sticks[1]) else (plx, ply)
        rx, ry = (self.sticks[2], self.sticks[3]) if (self.sticks[2] or self.sticks[3]) else (prx, pry)
        return (self.buttons | pb, lx, ly, rx, ry)

    def _push(self):
        state = self.effective()
        if state != self._last:
            try:
                self.backend.set_state(*state)
                self._last = state
                self.error = ""
            except SwitchError as exc:
                self.error = str(exc)

    async def run(self):
        while True:
            try:
                self.tick()
            except Exception as exc:                                                 # la manette ne doit jamais arrêter le pont
                self.error = str(exc)
            await asyncio.sleep(0.004)

    def close(self):
        self.channels, self.buttons, self.sticks = [], 0, [0, 0, 0, 0]
        try:
            self.backend.set_state(0, 0, 0, 0, 0)
        except Exception:
            pass
        self.backend.close()
        if self.reader:
            self.reader.close()
