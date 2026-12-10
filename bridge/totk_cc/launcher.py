"""Questions posées dans le terminal au lancement (adresse de la Switch, commandes instables)."""
import re

IP_PORT_RE = re.compile(r"^(?P<host>[A-Za-z0-9][A-Za-z0-9.\-]*)(:(?P<port>\d{1,5}))?$")
YES = {"y", "yes", "o", "oui"}
NO = {"n", "no", "non"}


def ask_switch_ip(default, port, input_fn=input, out=print):
    """Demande l'adresse locale de la Switch. Entrée vide = valeur actuelle de config.json. Retourne (hôte, port)."""
    if default:
        out(f"   (Entrée = garder {default})")
    while True:
        try:
            raw = input_fn("/> local switch's IP : ").strip()
        except EOFError:
            return default, port
        if not raw and default:
            return default, port
        m = IP_PORT_RE.match(raw)
        if m and (m["port"] is None or 1 <= int(m["port"]) <= 65535):
            return m["host"], int(m["port"]) if m["port"] else port
        out("   Adresse invalide. Exemple : 192.168.1.12   (ou 192.168.1.12:6500)")


def ask_yes_no(question, default, input_fn=input, out=print):
    """Pose une question [Y/N]. Entrée vide = valeur par défaut."""
    while True:
        try:
            raw = input_fn(f"/> {question} [Y/N] : ").strip().lower()
        except EOFError:
            return default
        if not raw:
            return default
        if raw in YES:
            return True
        if raw in NO:
            return False
        out("   Répondez Y (oui) ou N (non).")


def ask_port(question, default, input_fn=input, out=print):
    """Demande un numéro de port. Entrée vide = valeur par défaut."""
    out(f"   (Entrée = garder {default})")
    while True:
        try:
            raw = input_fn(f"/> {question} : ").strip()
        except EOFError:
            return default
        if not raw:
            return default
        if raw.isdigit() and 1 <= int(raw) <= 65535:
            return int(raw)
        out("   Port invalide (1 à 65535).")


def startup_questions(cfg, input_fn=input, out=print):
    """Les deux questions, l'une après l'autre. Modifie cfg et retourne True si quelque chose a changé."""
    safety = cfg["safety"]
    if cfg.get("target") == "yuzu":                                          # émulateur : pas d'IP, le port du stub GDB
        emu = cfg["emulator"]
        before = (emu["gdb_port"], safety["disable_unstable"])
        port = ask_port("yuzu GDB stub port", emu["gdb_port"], input_fn, out)
        unstable = ask_yes_no("disable unstable commands (recommended)", bool(safety["disable_unstable"]), input_fn, out)
        emu["gdb_port"], safety["disable_unstable"] = port, unstable
        return before != (port, unstable)
    sw = cfg["switch"]
    before = (sw["host"], sw["port"], safety["disable_unstable"])
    host, port = ask_switch_ip(sw.get("host", ""), sw["port"], input_fn, out)
    unstable = ask_yes_no("disable unstable commands (recommended)", bool(safety["disable_unstable"]), input_fn, out)
    sw["host"], sw["port"], safety["disable_unstable"] = host, port, unstable
    return before != (host, port, unstable)
