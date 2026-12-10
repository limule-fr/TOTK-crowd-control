"""Historique des actions des spectateurs : mémoire + fichier JSONL (une ligne par mise à jour)."""
import csv
import json
import os
import pathlib
import time

# États d'une entrée
QUEUED, ACTIVE, ENDED, VALIDATED = "en file", "appliqué", "terminé", "validé"
REFUSED, FAILED, REFUNDED, BLOCKED = "refusé", "échec", "remboursé", "bloqué"
CLOSED = {ENDED, VALIDATED, REFUSED, FAILED, REFUNDED, BLOCKED}


class History:
    def __init__(self, path, keep=2000):
        self.path = pathlib.Path(path)
        self.keep = keep
        self.entries = {}
        self._next = 1
        lines = 0
        if self.path.exists():
            try:
                for line in self.path.read_text(encoding="utf-8").splitlines():
                    lines += 1
                    try:
                        e = json.loads(line)
                        self.entries[e["id"]] = e
                    except (ValueError, KeyError, TypeError):
                        continue                              # ligne abîmée : ignorée
            except OSError:
                pass
        if self.entries:
            self._next = max(self.entries) + 1
        if len(self.entries) > keep:
            for eid in sorted(self.entries)[:-keep]:
                del self.entries[eid]
        if lines > 3 * len(self.entries) + 100:               # compactage : on réécrit une ligne par entrée
            self._rewrite()

    def _rewrite(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in self.entries.values()), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass

    def _append(self, entry):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass                                              # un disque plein ne doit pas arrêter le jeu

    def add(self, **fields):
        entry = {"id": self._next, "ts": time.time(), "user": "", "user_key": "", "user_id": "", "effect": "", "name": "",
                 "cost": 0, "source": "", "redemption_id": "", "reward_id": "", "status": QUEUED, "detail": "",
                 "refundable_until": None, "job": None}
        entry.update(fields)
        self._next += 1
        self.entries[entry["id"]] = entry
        self._append(entry)
        return entry

    def update(self, eid, **fields):
        e = self.entries.get(eid)
        if e is None:
            return None
        e.update(fields)
        self._append(e)
        return e

    def get(self, eid):
        return self.entries.get(eid)

    def find_job(self, job_id):
        for e in reversed(list(self.entries.values())):
            if e.get("job") == job_id:
                return e
        return None

    def recent(self, n=300):
        return [dict(e) for e in list(self.entries.values())[-n:]]

    def user_stats(self):
        stats = {}
        for e in self.entries.values():
            if e["status"] in (REFUSED, BLOCKED, FAILED, REFUNDED):
                continue
            s = stats.setdefault(e["user_key"] or e["user"], {"user": e["user"], "actions": 0, "points": 0})
            s["actions"] += 1
            s["points"] += int(e.get("cost") or 0)
        return stats

    def export_csv(self, path):
        with open(path, "w", newline="", encoding="utf-8-sig") as f:        # utf-8-sig : accents corrects dans Excel
            w = csv.writer(f, delimiter=";")
            w.writerow(["id", "date", "spectateur", "effet", "coût", "état", "détail", "source"])
            for e in self.entries.values():
                w.writerow([e["id"], time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e["ts"])), e["user"], e["name"],
                            e["cost"], e["status"], e["detail"], e["source"]])
        return len(self.entries)
