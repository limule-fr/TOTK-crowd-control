"""État local persistant : effets validés, activations, correspondance récompenses, spectateurs bloqués, interrupteur général."""
import json
import os
import pathlib
import re
import tempfile
import time

LOGIN_RE = re.compile(r"^[a-z0-9_]{1,25}$")


def user_key(login):
    """Forme canonique d'un pseudo Twitch : minuscules, sans @."""
    return (login or "").strip().lstrip("@").lower()


class State:
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.data = {"verified": [], "enabled": {}, "rewards": {}, "blocked": {}, "cc_enabled": True}
        if self.path.exists():
            try:
                self.data.update(json.loads(self.path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=1)
        os.replace(tmp, self.path)

    def enabled(self, eid, default):
        return self.data["enabled"].get(eid, default)

    def set_enabled(self, eid, value):
        self.data["enabled"][eid] = bool(value)
        self.save()

    def is_verified(self, eid):
        return eid in self.data["verified"]

    def set_verified(self, eid, value):
        verified = set(self.data["verified"])
        verified.add(eid) if value else verified.discard(eid)
        self.data["verified"] = sorted(verified)
        self.save()

    @property
    def rewards(self):                       # reward_id Twitch -> id d'effet
        return self.data["rewards"]

    # -- interrupteur général ----------------------------------------------------------------
    @property
    def cc_enabled(self):
        return bool(self.data.get("cc_enabled", True))

    def set_cc_enabled(self, value):
        self.data["cc_enabled"] = bool(value)
        self.save()

    # -- spectateurs bloqués -----------------------------------------------------------------
    def block(self, login, uid="", note=""):
        key = user_key(login)
        if not LOGIN_RE.match(key):
            raise ValueError("pseudo Twitch invalide (lettres, chiffres et _ ; 25 caractères maximum)")
        old = self.data["blocked"].get(key, {})
        self.data["blocked"][key] = {"login": key, "id": uid or old.get("id", ""), "note": note[:120], "since": old.get("since", time.time())}
        self.save()
        return key

    def unblock(self, login):
        removed = self.data["blocked"].pop(user_key(login), None) is not None
        if removed:
            self.save()
        return removed

    def is_blocked(self, login="", uid=""):
        if user_key(login) in self.data["blocked"]:
            return True
        return bool(uid) and any(b.get("id") == uid for b in self.data["blocked"].values())

    def remember_id(self, login, uid):
        """Associe l'identifiant Twitch à un pseudo bloqué (un pseudo peut changer, pas l'identifiant)."""
        b = self.data["blocked"].get(user_key(login))
        if b and uid and b.get("id") != uid:
            b["id"] = uid
            self.save()

    def blocked_list(self):
        return sorted(self.data["blocked"].values(), key=lambda b: b["login"])
