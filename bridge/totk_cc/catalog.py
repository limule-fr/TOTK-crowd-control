"""Chargement et validation stricte du catalogue d'effets (schéma v2).

Règle du projet : Twitch ne fournit jamais une adresse, un octet ou une commande. Tout ce qui
touche la console vient de ce fichier local, validé au démarrage.
"""
import json
import math
import pathlib
import re
import struct
import sys

ROOT = pathlib.Path(sys._MEIPASS) if getattr(sys, "frozen", False) else pathlib.Path(__file__).resolve().parents[2]
DEFAULT_CATALOG = ROOT / "shared" / "effects.json"

KINDS = {"patch", "buttons", "stick", "memory_filter", "memory_write", "planned"}
BUTTONS = {"A", "B", "X", "Y", "L", "R", "ZL", "ZR", "PLUS", "MINUS",
           "DUP", "DDOWN", "DLEFT", "DRIGHT", "LSTICK", "RSTICK"}
RISKS = {"low", "medium", "high"}
ID_RE = re.compile(r"^[a-z0-9_]{2,40}$")
HEX8 = re.compile(r"^[0-9A-Fa-f]{8}$")
MAX_SEQUENCE_MS = 15000


class CatalogError(ValueError):
    pass


def _need(cond, msg):
    if not cond:
        raise CatalogError(msg)


def _hex_int(text, what, limit):
    _need(isinstance(text, str) and re.fullmatch(r"0x[0-9A-Fa-f]{1,8}", text), f"{what} : hexadécimal attendu ({text!r})")
    value = int(text, 16)
    _need(value < limit, f"{what} hors limites")
    return value


def patch_bytes(word_hex):
    """Instruction ARM64 écrite comme dans les cheats (ex. 1E204040) -> 4 octets little-endian."""
    _need(isinstance(word_hex, str) and HEX8.match(word_hex), f"instruction invalide : {word_hex!r}")
    return int(word_hex, 16).to_bytes(4, "little")


def pointer_chain(pointer):
    return [int(x, 16) for x in pointer["chain"]]


def build_sequence(effect):
    """Retourne (chaîne clickSeq de sys-botbase, durée estimée en ms) pour un effet bouton/stick."""
    kind = effect["kind"]
    if kind == "stick":
        mark = "%" if effect["side"] == "LEFT" else "&"
        hold = effect["hold_ms"]
        return f"{mark}{effect['x']},{effect['y']},W{hold},{mark}0,0", hold
    b = effect["button"]
    mode = effect.get("mode", "click")
    if mode == "click":
        return b, 100
    if mode == "hold":
        hold = effect["hold_ms"]
        return f"+{b},W{hold},-{b}", hold
    parts, total = [], 0
    for _ in range(effect["repeat"]):
        parts += [b, f"W{effect['interval_ms']}"]
        total += 100 + effect["interval_ms"]
    return ",".join(parts), total


def validate(data):
    _need(data.get("schema_version") == 2, "schema_version 2 attendu")
    game = data.get("game", {})
    _need(re.fullmatch(r"[0-9A-F]{16}", game.get("title_id", "")), "title_id invalide")
    _need(re.fullmatch(r"[0-9A-F]{16}", game.get("build_id_prefix", "")), "build_id_prefix invalide")
    pointers = data.get("pointers", {})
    for pid, p in pointers.items():
        _need(ID_RE.match(pid), f"id de pointeur invalide : {pid}")
        _need(p.get("type") == "f32", f"{pid} : seul le type f32 est géré")
        _need(2 <= len(p.get("chain", [])) <= 12, f"{pid} : chaîne de 2 à 12 éléments")
        for item in p["chain"]:
            _hex_int(item, f"{pid}.chain", 0x10000000)
    seen = set()
    for e in data.get("effects", []):
        eid = e.get("id", "")
        _need(ID_RE.match(eid), f"id invalide : {eid!r}")
        _need(eid not in seen, f"id en double : {eid}")
        seen.add(eid)
        _need(e.get("kind") in KINDS, f"{eid} : kind inconnu")
        _need(isinstance(e.get("cost"), int) and e["cost"] > 0, f"{eid} : coût invalide")
        _need(e.get("risk") in RISKS, f"{eid} : risk invalide")
        _need(isinstance(e.get("enabled"), bool), f"{eid} : enabled doit être booléen")
        _need(isinstance(e.get("unstable", False), bool), f"{eid} : unstable doit être booléen")
        _need(isinstance(e.get("unstable_reason", ""), str), f"{eid} : unstable_reason doit être du texte")
        _need(not (e["risk"] == "high" and e["enabled"]), f"{eid} : un effet à risque élevé doit être désactivé par défaut")
        for key in ("duration_seconds", "cooldown_seconds"):
            _need(isinstance(e.get(key), (int, float)) and 0 <= e[key] <= 3600, f"{eid} : {key} invalide")
        kind = e["kind"]
        if kind == "patch":
            _need(e["patches"], f"{eid} : aucun patch")
            _need(e["duration_seconds"] > 0, f"{eid} : un patch doit avoir une durée (retour à l'état d'origine)")
            for p in e["patches"]:
                _hex_int(p["offset"], f"{eid}.offset", 0x10000000)
                patch_bytes(p["apply"])
                patch_bytes(p["restore"])
        elif kind in ("buttons", "stick"):
            if kind == "buttons":
                _need(e.get("button") in BUTTONS, f"{eid} : bouton inconnu")
                _need(e.get("mode", "click") in ("click", "hold", "mash"), f"{eid} : mode inconnu")
                if e.get("mode") == "hold":
                    _need(isinstance(e.get("hold_ms"), int) and 50 <= e["hold_ms"] <= 10000, f"{eid} : hold_ms")
                if e.get("mode") == "mash":
                    _need(isinstance(e.get("repeat"), int) and 1 <= e["repeat"] <= 40, f"{eid} : repeat")
                    _need(isinstance(e.get("interval_ms"), int) and 50 <= e["interval_ms"] <= 2000, f"{eid} : interval_ms")
            else:
                _need(e.get("side") in ("LEFT", "RIGHT"), f"{eid} : side")
                for axis in ("x", "y"):
                    _need(isinstance(e.get(axis), int) and -32768 <= e[axis] <= 32767, f"{eid} : {axis}")
                _need(isinstance(e.get("hold_ms"), int) and 100 <= e["hold_ms"] <= 10000, f"{eid} : hold_ms")
            _need(build_sequence(e)[1] <= MAX_SEQUENCE_MS, f"{eid} : séquence trop longue")
        elif kind in ("memory_filter", "memory_write"):
            _need(e.get("pointer") in pointers, f"{eid} : pointeur inconnu")
            if kind == "memory_filter":
                _need(e["duration_seconds"] > 0, f"{eid} : durée requise")
                f = e.get("filter", {})
                _need(set(f) <= {"min", "max", "scale_pos", "scale_neg"} and f, f"{eid} : filtre invalide")
                _need(all(isinstance(v, (int, float)) and math.isfinite(v) for v in f.values()), f"{eid} : filtre non numérique")
                _need(1 <= e.get("tick_hz", 10) <= 30, f"{eid} : tick_hz")
            else:
                _need(isinstance(e.get("value"), (int, float)) and math.isfinite(e["value"]) and abs(e["value"]) <= 50, f"{eid} : value")
                _need(isinstance(e.get("repeat"), int) and 1 <= e["repeat"] <= 30, f"{eid} : repeat")
                _need(isinstance(e.get("interval_ms"), int) and 20 <= e["interval_ms"] <= 1000, f"{eid} : interval_ms")
    _check_patch_overlaps(data)
    return data


def _check_patch_overlaps(data):
    """Deux effets qui écrivent au même offset doivent partager un groupe d'exclusion."""
    by_offset = {}
    for e in data["effects"]:
        if e["kind"] == "patch":
            for p in e["patches"]:
                by_offset.setdefault(int(p["offset"], 16), []).append(e)
    for offset, effects in by_offset.items():
        for i, a in enumerate(effects):
            for b in effects[i + 1:]:
                _need(a.get("group") and a.get("group") == b.get("group"),
                      f"{a['id']} et {b['id']} écrivent à {offset:#x} sans groupe commun")


def load_catalog(path=DEFAULT_CATALOG):
    with open(path, encoding="utf-8") as f:
        return validate(json.load(f))


def f32_bytes(value):
    return struct.pack("<f", value)
