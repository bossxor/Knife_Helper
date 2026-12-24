"""What the bot remembers between runs: targets, respawn times, closed doors, counters."""
import json


class Coach:
    def __init__(self, path):
        self.path = path
        self.data = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
        self.stats = self.data.setdefault("observed", {})

    def count(self, event):
        self.stats[event] = self.stats.get(event, 0)+1

    def save(self):
        self.path.parent.mkdir(exist_ok=True, parents=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, default=float), encoding="utf8")
        tmp.replace(self.path)
