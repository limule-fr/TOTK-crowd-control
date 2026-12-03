import copy
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bridge"))

from totk_cc.catalog import load_catalog          # noqa: E402
from totk_cc.engine import Engine                  # noqa: E402
from totk_cc.fakeswitch import FakeSwitch          # noqa: E402
from totk_cc.hub import Hub                        # noqa: E402
from totk_cc.state import State                    # noqa: E402
from totk_cc.switch import SwitchLink              # noqa: E402


class Rig:
    """Faux sys-botbase + client réel + moteur : exerce le vrai protocole TCP."""

    def __init__(self, mode=None, **engine_kwargs):
        self.mode = mode
        self.catalog = copy.deepcopy(load_catalog())
        for e in self.catalog["effects"]:                # durées courtes pour les tests
            if e["duration_seconds"] > 0:
                e["duration_seconds"] = 0.4
            e["cooldown_seconds"] = 0.1
        self.tmp = tempfile.TemporaryDirectory()
        self.fake = FakeSwitch(self.catalog)
        self.fake.simulate_physics = False
        self.hub = Hub()
        self.state = State(pathlib.Path(self.tmp.name) / "state.json")
        self.engine_kwargs = dict(min_gap=0.01, global_cooldown=0.0, require_verified=False, **engine_kwargs)

    async def __aenter__(self):
        port = await self.fake.start()
        self.link = SwitchLink("127.0.0.1", port, mode=self.mode)
        await self.link.connect()
        self.engine = Engine(self.catalog, self.link, self.hub, self.state, **self.engine_kwargs)
        self.engine.ready = True
        self.engine.start()
        return self

    async def __aexit__(self, *exc):
        await self.link.close()
        await self.fake.stop()
        self.tmp.cleanup()
