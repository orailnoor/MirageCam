"""Events, snapshots and clips, kept in the data folder on this device."""
import os
import sqlite3
import threading
import time

KEEP, KEEP_CLIPS, KEEP_VISITS = 1000, 300, 90      # events, clips, days of visits


class Store:
    def __init__(self, folder):
        self.shots = os.path.join(folder, "snapshots")
        self.clips = os.path.join(folder, "clips")
        os.makedirs(self.shots, exist_ok=True)
        os.makedirs(self.clips, exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(os.path.join(folder, "events.db"), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL, cam TEXT, "
                        "kind TEXT, label TEXT, score REAL, text TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS clips (id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL, cam TEXT, "
                        "label TEXT, seconds REAL, size INTEGER)")
        self.db.execute("CREATE TABLE IF NOT EXISTS visits (id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL, cam TEXT, label TEXT)")
        self.db.execute("CREATE INDEX IF NOT EXISTS visit_time ON visits (time)")
        self.db.execute("DELETE FROM visits WHERE time < ?", (time.time() - KEEP_VISITS * 86400,))
        self.db.commit()

    def path(self, event):
        return os.path.join(self.shots, f"{int(event)}.jpg")

    def add(self, cam, kind, label, score, image, now):
        with self.lock:
            event = self.db.execute("INSERT INTO events (time, cam, kind, label, score) VALUES (?,?,?,?,?)",
                                    (now, cam, kind, label, score)).lastrowid
            image.save(self.path(event), quality=82)
            old = [r[0] for r in self.db.execute("SELECT id FROM events WHERE id <= ?", (event - KEEP,))]
            self._remove(old)
            self.db.commit()
        return event

    def describe(self, event, text):
        with self.lock:
            self.db.execute("UPDATE events SET text=? WHERE id=?", (text, event))
            self.db.commit()

    def find(self, query="", limit=60):
        sql, args = "SELECT * FROM events", []
        words = query.lower().split()[:8]
        if words:
            sql += " WHERE " + " AND ".join("instr(lower(label||' '||cam||' '||coalesce(text,'')), ?) > 0" for _ in words)
            args = words
        with self.lock:
            return [dict(r) for r in self.db.execute(sql + " ORDER BY id DESC LIMIT ?", (*args, limit))]

    def _remove(self, events):
        for event in events:
            self.db.execute("DELETE FROM events WHERE id=?", (event,))
            try:
                os.remove(self.path(event))
            except FileNotFoundError:
                pass

    def remove(self, event):
        with self.lock:
            self._remove([int(event)])
            self.db.commit()

    def add_visit(self, cam, label, when):
        with self.lock:
            visit = self.db.execute("INSERT INTO visits (time, cam, label) VALUES (?,?,?)", (when, cam, label)).lastrowid
            self.db.commit()
        return visit

    def visits(self, labels, start, end):
        """[(time, label)] in order. No labels means everything."""
        marks = f" AND label IN ({','.join('?' * len(labels))})" if labels else ""
        with self.lock:
            return [tuple(r) for r in self.db.execute(
                "SELECT time, label FROM visits WHERE time >= ? AND time < ?" + marks + " ORDER BY time", (start, end, *labels))]

    def colour_times(self, labels, colour, start, end):
        with self.lock:
            return [r[0] for r in self.db.execute(
                "SELECT time FROM events WHERE time >= ? AND time < ? AND instr(lower(coalesce(text,'')), ?) > 0 "
                f"AND label IN ({','.join('?' * len(labels))}) ORDER BY time", (start, end, colour, *labels))]

    def clip_path(self, clip, kind="mp4"):
        return os.path.join(self.clips, f"{int(clip)}.{kind}")

    def add_clip(self, cam, label, when, cover, write):
        """Encode first and list afterwards, so the page never shows an unfinished clip."""
        part = os.path.join(self.clips, "unfinished.part")
        seconds = write(part)
        with self.lock:
            clip = self.db.execute("INSERT INTO clips (time, cam, label, seconds, size) VALUES (?,?,?,?,?)",
                                   (when, cam, label, seconds, os.path.getsize(part))).lastrowid
            cover.save(self.clip_path(clip, "jpg"), quality=80)
            os.replace(part, self.clip_path(clip))
            old = [r[0] for r in self.db.execute("SELECT id FROM clips ORDER BY id DESC LIMIT -1 OFFSET ?", (KEEP_CLIPS,))]
            self._remove_clips(old)
            self.db.commit()
        return clip

    def find_clips(self):
        with self.lock:
            return [dict(r) for r in self.db.execute("SELECT * FROM clips ORDER BY id DESC")]

    def last_clip(self):
        with self.lock:
            return self.db.execute("SELECT coalesce(max(id), 0) FROM clips").fetchone()[0]

    def _remove_clips(self, clips):
        for clip in clips:
            self.db.execute("DELETE FROM clips WHERE id=?", (clip,))
            for kind in ("mp4", "jpg"):
                try:
                    os.remove(self.clip_path(clip, kind))
                except FileNotFoundError:
                    pass

    def remove_clip(self, clip):
        with self.lock:
            self._remove_clips([int(clip)])
            self.db.commit()
