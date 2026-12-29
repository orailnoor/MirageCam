"""Phone notifications, and slowing down when the phone is hot or low on battery.

Android commands do not run reliably inside Ubuntu, so scripts/termux-bridge.sh runs them in Termux.
The two sides share a folder: notes go out, battery readings come in.
"""
import json
import os
import re
import time

PACE = {"full": 0.0, "slow": 1 / 3, "rest": 1.0}      # shortest time between checked pictures, in seconds


class Phone:
    def __init__(self, folder=None, port=8000, saver="auto"):
        self.folder, self.port, self.saver = folder, port, saver
        self.battery, self.level, self.read = None, "full", 0

    def update(self, now=None):
        """Read the battery about every 10 seconds and choose the speed."""
        now = now or time.time()
        if not self.folder or now - self.read < 10:
            return
        self.read = now
        try:
            path = os.path.join(self.folder, "battery.json")
            fresh = now - os.path.getmtime(path) < 200
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.battery = {"percent": int(data["percentage"]), "heat": round(float(data["temperature"]), 1),
                            "charging": str(data.get("plugged", "")).upper() not in ("", "UNPLUGGED")} if fresh else None
        except (OSError, ValueError, KeyError, TypeError):
            self.battery = None
        self.level = self._level(self.battery) if self.battery else "full"

    def _level(self, b):
        # Each limit is a little easier to enter than to leave, so the speed does not jump back and forth.
        slow, rest = self.level != "full", self.level == "rest"
        low = 100 if b["charging"] else b["percent"]
        if b["heat"] >= (44 if rest else 46) or low <= (13 if rest else 10):
            return "rest"
        if b["heat"] >= (40 if slow else 42) or low <= (23 if slow else 20):
            return "slow"
        return "full"

    @property
    def pace(self):
        level = {"on": "slow", "off": "full"}.get(self.saver, self.level)
        return PACE["rest"] if self.saver == "on" and self.level == "rest" else PACE[level]

    def state(self):
        link = "none" if not self.folder else "ready" if self.battery else "waiting"
        return {"link": link, "battery": self.battery, "saver": self.saver, "pace": round(self.pace, 2)}

    def notify(self, event, title, text, image=None):
        """Show an Android notification. Calling it again with the same event updates it."""
        if not self.folder:
            return
        name = f"{int(event)}.jpg"
        try:
            if image is not None:
                small = image.copy()
                small.thumbnail((640, 640))
                small.save(os.path.join(self.folder, name), quality=80)
                self._tidy()
            lines = [str(int(event)), title, text, name, str(int(self.port))]
            note = os.path.join(self.folder, f"{int(event)}-{time.time_ns()}")
            with open(note + ".tmp", "w", encoding="utf-8", newline="\n") as f:
                f.write("\n".join(re.sub(r"\s+", " ", line)[:300] for line in lines) + "\n")
            os.replace(note + ".tmp", note + ".note")
        except OSError as error:
            print("Could not send a notification:", error, flush=True)

    def _tidy(self):
        shots = sorted((n for n in os.listdir(self.folder) if re.fullmatch(r"\d+\.jpg", n)), key=lambda n: int(n[:-4]))
        for name in shots[:-20]:
            os.remove(os.path.join(self.folder, name))
