"""Logique d'affichage de l'interface graphique, sans tkinter : testable partout.

Toutes les fonctions *_rows retournent des lignes (identifiant, valeurs, étiquette de couleur) prêtes pour sync_tree."""
import time

STATUS_COLORS = {"ok": "#1b7f5c", "warn": "#b07a00", "bad": "#b3362f"}
RISK = {"low": "faible", "medium": "moyen", "high": "élevé"}
CATEGORIES = {"vitals": "Santé et endurance", "combat": "Combat", "movement": "Déplacement", "gravity": "Gravité",
              "environment": "Environnement", "inventory": "Inventaire", "economy": "Économie", "map": "Carte",
              "buttons": "Manette", "status": "États", "world": "Monde", "restriction": "Restrictions", "extreme": "Extrême"}


def fmt_time(ts):
    return time.strftime("%H:%M:%S", time.localtime(ts)) if ts else ""


def fmt_remaining(seconds):
    seconds = max(0, int(seconds + 0.999))
    return f"{seconds // 60}:{seconds % 60:02d}"


def status_pills(snap):
    """Quatre pastilles d'état : (texte, niveau)."""
    sw, tw, eng = snap["switch"], snap["twitch"], snap["engine"]
    what = "Émulateur" if snap.get("target") == "yuzu" else "Console"
    if not sw["connected"]:
        console = (f"{what} injoignable", "bad")
    elif not sw["game_ok"]:
        console = ("Jeu non reconnu", "warn")
    elif not sw["build_ok"]:
        console = ("Version du jeu inconnue", "warn")
    else:
        console = (f"{what} prêt" if what == "Émulateur" else f"{what} prête", "ok")
    if not tw["enabled"]:
        twitch = ("Twitch désactivé", "warn")
    elif tw["connected"]:
        twitch = (f"Twitch : {tw['login']}", "ok")
    elif tw.get("auth"):
        twitch = ("Twitch : autorisation requise", "warn")
    else:
        twitch = ("Twitch : connexion…", "warn")
    master = ("Crowd Control ACTIVÉ", "ok") if snap["master"] else ("Crowd Control DÉSACTIVÉ", "bad")
    pills = [master, console, twitch]
    if snap.get("simulate"):
        pills.append(("Simulation", "warn"))
    return pills


def banner(snap):
    """Message d'attention à afficher en haut de la fenêtre (texte vide = rien)."""
    tw, sw = snap["twitch"], snap["switch"]
    if tw.get("auth"):
        return f"Autorisez Twitch : ouvrez {tw['auth']['uri']} et saisissez le code {tw['auth']['code']}"
    if not snap["master"]:
        return "Crowd Control désactivé : rien n'est appliqué au jeu, les récompenses Twitch sont masquées."
    if sw["connected"] and not snap["engine"]["ready"]:
        what = "Émulateur connecté" if snap.get("target") == "yuzu" else "Console connectée"
        return f"{what}, mais ce n'est pas Tears of the Kingdom {snap['game']['version']}."
    return ""


def history_rows(entries, server_now, text=""):
    """Lignes du tableau d'historique, plus récentes d'abord."""
    text = text.strip().lower()
    rows = []
    for e in reversed(entries):
        if text and text not in f"{e['user']} {e['name']} {e['status']} {e['detail']}".lower():
            continue
        if e.get("refundable") and e.get("refundable_until"):
            refund = "remboursable " + fmt_remaining(e["refundable_until"] - server_now)
        elif e.get("refundable"):
            refund = "remboursable"
        else:
            refund = ""
        status = e["status"] + (f" ({e['detail']})" if e["detail"] and e["status"] in ("refusé", "échec", "bloqué", "remboursé") else "")
        tag = {"refusé": "bad", "échec": "bad", "bloqué": "bad", "remboursé": "warn"}.get(e["status"], "")
        rows.append((str(e["id"]), (fmt_time(e["ts"]), e["user"], e["name"], e["cost"] or "", status, refund), tag))
    return rows


def effect_rows(effects, text=""):
    text = text.strip().lower()
    rows = []
    for e in effects:
        if text and text not in f"{e['name']} {e['id']} {e['category']}".lower():
            continue
        if e["planned"]:
            stab = "non implémenté"
        elif e["unstable"]:
            stab = "instable"
        else:
            stab = "stable"
        dur = f"{e['duration']} s" if e["duration"] else ("manette" if e["kind"] in ("buttons", "stick") else "instantané")
        rows.append((e["id"], ("✓" if e["enabled"] else "", "✓" if e["verified"] else "", e["name"], e["cost"], dur,
                               RISK[e["risk"]], stab, "✓" if e["reward"] else "", CATEGORIES.get(e["category"], e["category"])),
                     "planned" if e["planned"] else ("unstable" if e["unstable"] else "")))
    return rows


def blocked_rows(blocked):
    return [(b["login"], (b["login"], b.get("note", ""), time.strftime("%d/%m %H:%M", time.localtime(b["since"]))), "") for b in blocked]


def stats_rows(stats):
    ordered = sorted(stats.items(), key=lambda kv: (-kv[1]["points"], kv[1]["user"].lower()))
    return [(key, (s["user"], s["actions"], s["points"]), "") for key, s in ordered]


def active_rows(engine, server_now):
    return [(str(a["id"]), (a["name"], a["viewer"], fmt_remaining(a["ends"] - server_now) if a.get("ends") else ""), "") for a in engine["active"]]


def queue_rows(engine):
    return [(str(j["id"]), (i + 1, j["name"], j["viewer"]), "") for i, j in enumerate(engine["queue"])]


def parse_number(text, kind=float):
    """Lit un nombre saisi (virgule ou point). Retourne None si invalide."""
    try:
        return kind(str(text).strip().replace(",", "."))
    except ValueError:
        return None
