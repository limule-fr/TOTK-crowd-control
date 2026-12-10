"""Diagnostic de la liaison avec l'émulateur : ne modifie rien dans le jeu. À lancer avec « python -m totk_cc check-emulator »."""
import time

from . import pad as P
from .catalog import load_catalog
from .emulator import EmulatorLink, NoMainModule, parse_info
from .switch import SwitchError


async def diagnose(host, port, pad_backend="auto", layout="position", passthrough=True, out=print):
    catalog = load_catalog()
    ok = True
    link = EmulatorLink(catalog, host, port, timeout=3.0)
    out(f"1) Connexion au stub GDB {host}:{port}")
    try:
        await link.connect()
    except SwitchError as exc:
        out(f"   ÉCHEC : {exc}")
        return False
    g = link.gdb
    out(f"   OK. Mode sans accusés : {'oui' if g.no_ack else 'non'} ; arrêt initial : {g.last_stop[:20]!r}")
    try:
        out("2) « monitor get info » (sortie brute, à me transmettre si quelque chose cloche) :")
        text = await link._call(lambda t: g.monitor("get info", timeout=t))
        for line in (text.strip().splitlines() or ["   (vide : aucun jeu chargé ?)"]):
            out("   | " + line)
        info = parse_info(text)
        pid = info["program_id"]
        out(f"   Programme : {pid:#018x}" if pid else "   Programme : non reconnu")
        out(f"   Modules reconnus : {[m[2] for m in info['modules']] or 'aucun'}")
        if pid and f"{pid:016X}" != catalog["game"]["title_id"]:
            out(f"   ATTENTION : ce n'est pas Tears of the Kingdom ({catalog['game']['title_id']})")
            ok = False
        out("3) Module principal et empreinte du code (version 1.4.3)")
        try:
            base = await link.get_main_base()
            out(f"   OK : main = {base:#x}, {len(link._fingerprint)} instructions vérifiées")
        except NoMainModule as exc:
            out(f"   ÉCHEC : {exc}")
            ok = False
        out("4) Lecture mémoire en direct (émulation en cours)")
        if link._base:
            t0 = time.perf_counter()
            for _ in range(20):
                await link._read(link._base + link._fingerprint[0][0], 4)
            out(f"   OK : {(time.perf_counter() - t0) / 20 * 1000:.1f} ms par lecture ; mode « arrêt à chaque opération » : {'oui' if link.halt else 'non'}")
        out("5) Points d'arrêt logiciels (utilisés pour vider le cache du recompilateur après un patch de code)")
        try:
            cave = next(int(p["offset"], 16) for e in catalog["effects"] if e["kind"] == "patch" for p in e["patches"] if p["restore"] == "00000000")
            if link._base:
                a = link._base + cave
                r1 = await link._call(lambda t: g.request(f"Z0,{a:x},4", timeout=t))
                r2 = await link._call(lambda t: g.request(f"z0,{a:x},4", timeout=t))
                out(f"   Z0 -> {r1 or 'non géré'} ; z0 -> {r2 or 'non géré'}   (« OK » attendu des deux)")
        except SwitchError as exc:
            out(f"   non vérifié : {exc}")
    except SwitchError as exc:
        out(f"   ÉCHEC : {exc}")
        ok = False
    finally:
        await link.close()
    out("6) Manette virtuelle")
    try:
        backend = P.make_backend(pad_backend, layout)
        out(f"   OK : {type(backend).__name__}")
        try:
            reader = P.make_reader(passthrough, layout, backend)
            out("   Relais de la vraie manette : " + ("désactivé dans les réglages" if reader is None else f"OK ({type(reader).__name__})"))
            if reader:
                reader.close()
        except P.PadError as exc:
            out(f"   Relais de la vraie manette indisponible : {exc}")
        backend.close()
    except P.PadError as exc:
        out(f"   INDISPONIBLE : {exc}")
        out("   (les effets « manette » seront refusés ; les patchs et la gravité fonctionnent sans)")
    out("Résultat : " + ("tout est prêt." if ok else "des points sont à corriger (voir ci-dessus)."))
    return ok
