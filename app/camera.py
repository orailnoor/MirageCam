"""One camera: detection, tracking, the alert zone, the counting line and alerts."""
import base64
import collections
import io
import math
import re
import threading
import time
import urllib.parse
import urllib.request

import numpy as np
from PIL import Image, ImageDraw

from .brain import to_label
from .clips import LENGTH, Recorder
from .detector import Tracker, iou
from .phone import Phone

DEFAULTS = {"armed": True, "watch": ["person"], "zone": None, "line": None, "line_alert": False,
            "conf": 0.4, "describe": True, "clips": [],
            "stay": 0, "schedule": None, "notify": True, "log": True}
COOLDOWN = 10       # seconds between alerts for the same kind of object


def clean(settings):
    """Validate settings that came from the browser."""
    out = {}
    for key in ("armed", "line_alert", "describe", "notify", "log"):
        if key in settings:
            out[key] = bool(settings[key])
    for key in ("watch", "clips"):
        if key in settings:
            labels = [to_label(w) for w in list(settings[key])[:80]]
            out[key] = sorted({w for w in labels if w})
    if "conf" in settings:
        conf = float(settings["conf"])
        if not math.isfinite(conf):
            raise ValueError("conf needs a number")
        out["conf"] = min(0.9, max(0.15, conf))
    if "stay" in settings:
        out["stay"] = min(3600, max(0, int(settings["stay"])))
    if "schedule" in settings:
        value = settings["schedule"]
        if value is not None:
            value = [str(v) for v in value]
            if len(value) != 2 or value[0] == value[1] or not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v) for v in value):
                raise ValueError("The schedule needs two different times")
        out["schedule"] = value
    for key in ("zone", "line"):
        if key in settings:
            value = settings[key]
            if value is not None:
                value = [float(v) for v in value]
                if len(value) != 4 or not all(map(math.isfinite, value)):
                    raise ValueError(f"{key} needs four numbers")
                value = [min(1.0, max(0.0, v)) for v in value]
                if key == "zone":
                    value = [min(value[0], value[2]), min(value[1], value[3]),
                             max(value[0], value[2]), max(value[1], value[3])]
            out[key] = value
    return out


def scheduled(schedule, clock):
    """Whether the alarm should be on at a time like "23:30". The span may pass midnight."""
    on, off = schedule
    return on <= clock < off if on < off else clock >= on or clock < off


def side(line, p):
    """Signed distance of a point from the line."""
    x1, y1, x2, y2 = line
    return ((x2 - x1) * (p[1] - y1) - (y2 - y1) * (p[0] - x1)) / (math.hypot(x2 - x1, y2 - y1) or 1e-9)


def crossed(line, a, b):
    """+1 or -1 when the move from a to b passes through the segment, otherwise 0."""
    before, after = side(line, a), side(line, b)
    if before * after >= 0:
        return 0
    path = (*a, *b)
    if side(path, line[:2]) * side(path, line[2:]) > 0:
        return 0
    return 1 if after > 0 else -1


class Camera:
    def __init__(self, name, detector, brain, store, encoder, settings=None, phone=None):
        self.name, self.detector, self.brain, self.store = name, detector, brain, store
        self.settings = {**DEFAULTS, **(settings or {})}
        self.lock = threading.Lock()
        self.tracker, self.tracks = Tracker(), []
        self.jpeg, self.image, self.updated = None, None, 0
        self.counts = {"in": 0, "out": 0}
        self.last_alert, self.last_event = {}, 0
        self.times = collections.deque(maxlen=20)
        self.infer_ms, self.thumb, self.checked = 0, None, 0
        self.source = None
        self.recorder = Recorder(name, encoder)
        self.last_clip = {}
        self.phone, self.past = phone or Phone(), []
        self.planned = None         # what the schedule last asked for

    def process(self, jpeg, now=None):
        if (now or time.time()) - self.updated < self.phone.pace * 0.9:
            return self.state()         # the battery saver skips this picture
        try:
            image = Image.open(io.BytesIO(jpeg))
        except OSError:
            raise ValueError("this is not a readable picture") from None
        if image.width * image.height > 12_000_000:
            raise ValueError("image is too large")
        image = image.convert("RGB")
        image.thumbnail((1280, 1280))
        with self.lock:
            now = now or time.time()
            thumb = np.asarray(image.convert("L").resize((32, 32)), np.int16)
            still = self.thumb is not None and np.abs(thumb - self.thumb).mean() < 1.2
            # A still, empty scene is only checked once a second, which saves phone battery.
            if not still or self.tracker.tracks or now - self.checked > 1:
                start = time.perf_counter()
                found = self.detector.detect(image, self.settings["conf"])
                self.infer_ms = round((time.perf_counter() - start) * 1000)
                self.tracks = self.tracker.update(found, now)
                self.thumb, self.checked = thumb, now
            self.jpeg, self.image, self.updated = jpeg, image, now
            self.times.append(now)
            self.recorder.add(now, jpeg)
            for track in self.tracks:
                self._log(track, now)
                self._rules(track, now)
            return self._state(now)

    def _in_zone(self, track):
        zone, (x, y) = self.settings["zone"], track.foot
        return not zone or (zone[0] <= x <= zone[2] and zone[1] <= y <= zone[3])

    def _log(self, track, now):
        """Note each visit once, even if the detector loses a parked car for a moment."""
        if not self.settings["log"]:
            return
        if not track.visit:
            self.past = [v for v in self.past if now - v["end"] < 120]
            track.visit = next((v for v in self.past if v["label"] == track.label and iou(v["box"], track.box) > 0.3
                                and not any(t.visit is v for t in self.tracks)), None)
            if not track.visit:
                track.visit = {"id": self.store.add_visit(self.name, track.label, track.first), "label": track.label}
                self.past.append(track.visit)
        track.visit.update(end=now, box=track.box)

    def _rules(self, track, now):
        if self._in_zone(track):
            track.entered, track.inside = track.entered or now, now
        elif now - track.inside > 2:
            track.entered = None
        s, watched = self.settings, track.label in self.settings["watch"]
        line = s["line"]
        if line and (not s["watch"] or watched) and abs(side(line, track.foot)) > 0.012:
            way = crossed(line, track.anchor, track.foot) if track.anchor else 0
            track.anchor = track.foot
            if way:
                self.counts["in" if way > 0 else "out"] += 1
                if s["armed"] and s["line_alert"]:
                    self._event("line", track, now)
        if s["armed"] and watched and not track.alerted and track.entered and self._in_zone(track) \
                and now - track.entered >= s["stay"]:
            track.alerted = True
            if now - self.last_alert.get(track.label, 0) > COOLDOWN:
                self.last_alert[track.label] = now
                self._event("stayed" if s["stay"] else "seen", track, now)
        if s["armed"] and track.label in s["clips"] and not track.clipped and self._in_zone(track):
            if self.recorder.active:
                track.clipped = True        # already in the clip being recorded
            elif now - self.last_clip.get(track.label, 0) > LENGTH + COOLDOWN:
                cover = self.image.copy()
                cover.thumbnail((480, 480))
                if self.recorder.start(track.label, cover):
                    track.clipped = True
                    self.last_clip[track.label] = now

    def _event(self, kind, track, now):
        shot = self.image.copy()
        w, h = shot.size
        x1, y1, x2, y2 = track.box
        marked = shot.copy()
        ImageDraw.Draw(marked).rectangle((x1 * w, y1 * h, x2 * w, y2 * h), outline=(255, 176, 32), width=max(2, w // 220))
        event = self.store.add(self.name, kind, track.label, track.score, marked, now)
        self.last_event = event
        what = {"seen": "seen", "line": "crossed the line", "stayed": f"stayed {round(now - (track.entered or now))} s"}[kind]
        title, notify = f"{track.label.capitalize()} {what}", self.settings["notify"]
        where = f"{self.name}, {time.strftime('%H:%M', time.localtime(now))}"
        if notify:
            self.phone.notify(event, title, where, marked)

        def described(text):
            self.store.describe(event, text)
            if notify and text:
                self.phone.notify(event, title, f"{where}. {text}")

        if self.settings["describe"] and self.phone.pace < 1:
            px, py = (x2 - x1) * 0.4, (y2 - y1) * 0.25
            crop = shot.crop((int(max(0, x1 - px) * w), int(max(0, y1 - py) * h),
                              math.ceil(min(1, x2 + px) * w), math.ceil(min(1, y2 + py) * h)))
            self.brain.later(crop, described)

    def configure(self, settings):
        with self.lock:
            settings = clean(settings)
            if "line" in settings:
                self.counts = {"in": 0, "out": 0}
                for t in self.tracker.tracks:
                    t.anchor = None
            for t in self.tracker.tracks:
                if "watch" in settings or "zone" in settings:
                    t.alerted = False
                if "clips" in settings or "zone" in settings:
                    t.clipped = False
            if "schedule" in settings:
                self.planned = None
            self.settings.update(settings)
            return dict(self.settings)

    def plan(self, clock):
        """The alarm change the schedule asks for now, or None. A manual change lasts until the next one."""
        schedule = self.settings["schedule"]
        want = scheduled(schedule, clock) if schedule else None
        if want == self.planned:
            return None
        self.planned = want
        return want

    def state(self):
        with self.lock:
            return self._state(time.time())

    def _state(self, now):
        live = now - self.updated < 5
        span = self.times[-1] - self.times[0] if len(self.times) > 1 else 0
        return {"cam": self.name, "live": live, "updated": self.updated, "ms": self.infer_ms,
                "fps": round((len(self.times) - 1) / span, 1) if live and span else 0,
                "tracks": [{"id": t.id, "label": t.label, "score": round(t.score, 2),
                            "box": [round(v, 4) for v in t.box], "for": round(now - (t.entered or t.first)),
                            "watched": t.label in self.settings["watch"] and self._in_zone(t)}
                           for t in self.tracks] if live else [],
                "counts": self.counts, "recording": self.recorder.active, "phone": self.phone.state(),
                "clock": time.strftime("%H:%M"), "last_event": self.last_event, "settings": self.settings,
                "source": self.source.label if self.source else None,
                "error": self.source.error if self.source else None}


class Source:
    """Reads an IP camera (MJPEG stream or JPEG snapshot URL) into a Camera."""

    def __init__(self, camera, url):
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("The camera address must start with http:// or https://")
        self.camera, self.url, self.error = camera, url, None
        port = f":{parts.port}" if parts.port else ""
        self.label = f"{parts.hostname}{port}"      # never shows the camera's password
        self.request = urllib.request.Request(parts._replace(netloc=self.label).geturl())
        if parts.username:
            login = f"{urllib.parse.unquote(parts.username)}:{urllib.parse.unquote(parts.password or '')}"
            self.request.add_header("Authorization", "Basic " + base64.b64encode(login.encode()).decode())
        self.frame, self.ready, self.stopped = None, threading.Event(), False
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._process, daemon=True).start()

    def stop(self):
        self.stopped = True
        self.ready.set()

    def _put(self, jpeg):
        self.frame, self.error = jpeg, None
        self.ready.set()

    def _read(self):
        while not self.stopped:
            try:
                with urllib.request.urlopen(self.request, timeout=10) as r:
                    if r.headers.get_content_type() == "image/jpeg":
                        self._put(r.read(8_000_000))
                        time.sleep(0.15)
                        continue
                    data = b""
                    while not self.stopped:
                        chunk = r.read1(65536)
                        if not chunk:
                            raise OSError("the stream ended")
                        data += chunk
                        end = data.rfind(b"\xff\xd9")
                        if end >= 0:
                            start = data.rfind(b"\xff\xd8", 0, end)
                            if start >= 0:
                                self._put(data[start:end + 2])
                            data = data[end + 2:]
                        elif len(data) > 8_000_000:
                            raise OSError("this address is not an MJPEG stream")
            except Exception as error:
                self.error = f"Cannot read the camera: {error}"
                time.sleep(3)

    def _process(self):
        while not self.stopped:
            self.ready.wait()
            self.ready.clear()
            if self.stopped or not self.frame:
                continue
            try:
                self.camera.process(self.frame)
            except Exception as error:
                self.error = f"Cannot use this frame: {error}"
            time.sleep(0.03)
