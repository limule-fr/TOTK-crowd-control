"""État local persistant : effets validés par le streamer, activations modifiées, correspondance récompenses."""
import json
import os
import pathlib
import tempfile


class State:
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.data = {"verified": [], "enabled": {}, "rewards": {}}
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
