"""The three Cactus models: Mirage (vision), Needle (commands) and Whistle (speech).

They share one engine that handles one call at a time, so live detection never waits on them.
"""
import os
import queue
import threading
from typing import Literal

os.environ.setdefault("CACTUS_TELEMETRY", "0")
import cactus  # noqa: E402

from .detector import LABELS  # noqa: E402

ALIASES = {"people": "person", "someone": "person", "somebody": "person", "anyone": "person", "human": "person",
           "man": "person", "woman": "person", "child": "person", "kid": "person", "intruder": "person",
           "stranger": "person", "visitor": "person", "anybody": "person", "guest": "person", "men": "person", "women": "person",
           "children": "person", "girl": "person", "boy": "person", "bike": "bicycle", "motorbike": "motorcycle",
           "scooter": "motorcycle", "van": "truck", "lorry": "truck", "phone": "cell phone", "mobile": "cell phone",
           "bag": "backpack", "sofa": "couch", "plant": "potted plant", "television": "tv", "puppy": "dog",
           "kitten": "cat", "mug": "cup", "fridge": "refrigerator"}


def to_label(text):
    """Map everyday wording ("cars", "a man") to a label the fast detector knows."""
    word = " ".join(w for w in str(text).lower().strip(" .?!").split() if w not in ("a", "an", "the", "any", "my"))
    for w in (word, word[:-1] if word.endswith("s") else word, word[:-2] if word.endswith("es") else word):
        w = ALIASES.get(w, w)
        if w in LABELS:
            return w
    return None


@cactus.tool
def watch_for(thing: str):
    "Start alerting when an object such as a person, car or dog appears on camera."


@cactus.tool
def stop_watching(thing: str):
    "Stop alerting about an object."


@cactus.tool
def set_alarm(state: Literal["on", "off"]):
    "Turn the security alarm on or off, arm or disarm it."


@cactus.tool
def search_events(thing: str):
    "Search past recorded events, for example when a car or person was seen."


@cactus.tool
def describe_view():
    "Describe what the camera sees right now, or read text in view."


class Brain:
    def __init__(self):
        self._mirage = self._needle = None
        self._make = threading.Lock()
        self._jobs = queue.Queue(maxsize=8)
        threading.Thread(target=self._work, daemon=True).start()

    def look(self, image, sections=("scene", "objects", "text"), masks=True):
        with self._make:
            self._mirage = self._mirage or cactus.Mirage()
        image = image.copy()
        image.thumbnail((1024, 1024))
        return self._mirage.describe(image, sections=list(sections), max_text_lines=12, text_conf=0.5,
                                     mask_format="polygons",
                                     fields=["bbox", "score", "description"] + (["mask"] if masks else []))

    def later(self, image, done):
        """Describe an image in the background. Returns False when the queue is full."""
        try:
            self._jobs.put_nowait((image, done))
            return True
        except queue.Full:
            return False

    def _work(self):
        while True:
            image, done = self._jobs.get()
            try:
                done(summary(self.look(image, masks=False)))
            except Exception as error:
                print("Mirage could not describe an event:", error, flush=True)
                done("")

    def understand(self, text):
        with self._make:
            if self._needle is None:
                self._needle = cactus.Cactus(tools=[watch_for, stop_watching, set_alarm, search_events, describe_view])
        self._needle.reset()
        return self._needle.complete(text)

    def hear(self, samples):
        return cactus.transcribe(samples, language="en")["text"].strip()


def summary(result):
    """Turn Mirage's JSON into one readable, searchable line."""
    names = []
    for o in result.get("objects", []):
        colour = (o.get("description") or {}).get("color")
        name = f"{colour} {o['name']}" if isinstance(colour, str) else o.get("name", "")
        if name and name not in names:
            names.append(name)
    scene = result.get("scene") or {}
    place = scene.get("location") or scene.get("setting") if isinstance(scene, dict) else str(scene)
    words = [t["string"] for t in result.get("text", []) if t.get("string")]
    parts = [str(place).capitalize() if place else "", ", ".join(names[:7]),
             'Text: "' + " / ".join(words[:4]) + '"' if words else ""]
    return ". ".join(p for p in parts if p)
