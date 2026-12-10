import argparse
import asyncio
import sys

from . import __version__
from .app import App, AppRunner, load_config, save_config
from .launcher import startup_questions
from .catalog import CatalogError, load_catalog
from .switch import SwitchError, SwitchLink


def main(argv=None):
    p = argparse.ArgumentParser(prog="totk_cc", description="TOTK Crowd Control — pont PC")
    p.add_argument("command", nargs="?", default="run", choices=["run", "list", "check", "restore-all", "check-emulator"])
    p.add_argument("--config", default="config.json")
    p.add_argument("--simulate", action="store_true", help="faux sys-botbase intégré, sans console ni Twitch")
    p.add_argument("--demo", action="store_true", help="en simulation : faux spectateurs qui déclenchent des effets")
    p.add_argument("--no-twitch", action="store_true")
    p.add_argument("--target", choices=["switch", "yuzu"], help="console modifiée (par défaut) ou émulateur Yuzu (stub GDB)")
    p.add_argument("--no-gui", action="store_true", help="sans fenêtre : page web seulement")
    p.add_argument("--yes", action="store_true", help="ne pose aucune question au lancement (utilise config.json)")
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
            flag = "instable" if e.get("unstable") else "stable"
            print(f"{e['id']:26} {e['cost']:>5} pts  {e['kind']:13} risque {e['risk']:6} {flag:9} [{state}]  {e['name']}")
        return 0
    cfg = load_config(args.config)
    saved_target = cfg.get("target", "switch")                       # la cible choisie en ligne de commande n'est pas mémorisée
    if args.target:
        cfg["target"] = args.target
    if args.port:
        cfg["dashboard"]["port"] = args.port
    if args.command == "check-emulator":
        from .diagnose import diagnose
        emu = cfg["emulator"]
        return 0 if asyncio.run(diagnose(emu["gdb_host"], emu["gdb_port"], emu["pad_backend"], emu["pad_layout"], emu["passthrough"])) else 1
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
    print(f"TOTK Crowd Control {__version__}")
    interactive = sys.stdin is not None and sys.stdin.isatty() and not args.yes and not args.simulate
    if interactive:
        print()
        if startup_questions(cfg):
            save_config({**cfg, "target": saved_target}, args.config)  # la prochaine fois, ces réponses sont proposées par défaut
        print()
    app = App(cfg, simulate=args.simulate, demo=args.demo, no_twitch=args.no_twitch, config_path=args.config)
    runner = AppRunner(app)
    gui = None
    if not args.no_gui:
        try:
            from . import gui
        except ImportError:
            print("Interface graphique indisponible (tkinter manquant). Sous Linux : installez le paquet python3-tk.")
            print("La page web reste disponible.")
    try:
        runner.start()
    except RuntimeError as exc:
        print(f"Erreur : {exc}")
        return 1
    if gui:
        try:
            return gui.run(runner)
        except gui.GuiUnavailable as exc:
            print(f"Pas d'affichage graphique ({exc}). Mode page web seule : Ctrl+C pour quitter.")
    try:
        while runner.thread.is_alive():
            runner.thread.join(0.5)
    except KeyboardInterrupt:
        print("Arrêt en cours…")
        runner.stop()
    return 0

if __name__ == "__main__":
    sys.exit(main())
