import argparse
import asyncio
import sys

from .app import App, load_config
from .catalog import CatalogError, load_catalog
from .switch import SwitchError, SwitchLink


def main(argv=None):
    p = argparse.ArgumentParser(prog="totk_cc", description="TOTK Crowd Control — pont PC")
    p.add_argument("command", nargs="?", default="run", choices=["run", "list", "check", "restore-all"])
    p.add_argument("--config", default="config.json")
    p.add_argument("--simulate", action="store_true", help="faux sys-botbase intégré, sans console ni Twitch")
    p.add_argument("--demo", action="store_true", help="en simulation : faux spectateurs qui déclenchent des effets")
    p.add_argument("--no-twitch", action="store_true")
    p.add_argument("--port", type=int, help="port du tableau de bord")
    args = p.parse_args(argv)

    try:
        catalog = load_catalog()
    except (CatalogError, OSError, ValueError) as exc:
        print(f"Catalogue invalide : {exc}")
        return 2
    if args.command == "check":
        print(f"Catalogue OK : {len(catalog['effects'])} effets, jeu {catalog['game']['version']}")
        return 0
    if args.command == "list":
        for e in catalog["effects"]:
            state = "activé" if e["enabled"] else "désactivé"
            print(f"{e['id']:26} {e['cost']:>5} pts  {e['kind']:13} risque {e['risk']:6} [{state}]  {e['name']}")
        return 0
    cfg = load_config(args.config)
    if args.port:
        cfg["dashboard"]["port"] = args.port
    if args.command == "restore-all":
        async def restore():
            from .engine import Engine
            from .hub import Hub
            from .state import State
            link = SwitchLink(cfg["switch"]["host"], cfg["switch"]["port"], mode=cfg["switch"].get("mode") or None, token=cfg["switch"].get("token", ""))
            await link.connect()
            engine = Engine(catalog, link, Hub(), State(cfg["data_dir"] + "/state.json"))
            print(f"{await engine.restore_all()} patch(s) remis à l'état d'origine")
        try:
            asyncio.run(restore())
        except SwitchError as exc:
            print(f"Échec : {exc}")
            return 1
        return 0
    try:
        asyncio.run(App(cfg, simulate=args.simulate, demo=args.demo, no_twitch=args.no_twitch).run())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
