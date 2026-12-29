"""Run with: python -m unittest discover tests"""
import datetime
import io
import json
import os
import queue
import tempfile
import time
import unittest

import av
from PIL import Image

from app import diary
from app.brain import summary, to_label
from app.clips import encode
from app.camera import Camera, clean, crossed, scheduled
from app.detector import Tracker
from app.phone import Phone
from app.store import Store


class FakeDetector:
    boxes = []

    def detect(self, image, conf):
        return self.boxes


class FakeEncoder:
    def __init__(self):
        self.jobs = queue.Queue()


class FakeBrain:
    def later(self, image, done):
        done("Street. red car")


def frame():
    out = io.BytesIO()
    Image.new("RGB", (320, 240), "gray").save(out, "JPEG")
    return out.getvalue()


def person(x, y=0.5):
    return ("person", 0.8, [x - 0.05, y - 0.2, x + 0.05, y + 0.2])


class Rules(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.store = Store(self.folder.name)
        self.detector = FakeDetector()
        self.cam = Camera("Test", self.detector, FakeBrain(), self.store, FakeEncoder())

    def tearDown(self):
        self.store.db.close()
        self.folder.cleanup()

    def play(self, xs, start=1000.0, step=0.2, y=0.5):
        for i, x in enumerate(xs):
            self.detector.boxes = [person(x, y)] if x is not None else []
            state = self.cam.process(frame(), start + i * step)
        return state

    def test_one_visit_makes_one_event(self):
        self.play([0.5] * 20)
        events = self.store.find()
        self.assertEqual([(e["label"], e["kind"], e["text"]) for e in events], [("person", "seen", "Street. red car")])

    def test_a_single_flicker_is_ignored(self):
        self.play([0.5, None, None, None])
        self.assertEqual(self.store.find(), [])

    def test_disarmed_and_unwatched_make_no_event(self):
        self.cam.configure({"armed": False})
        self.play([0.5] * 6)
        self.cam.configure({"armed": True, "watch": ["dog"]})
        self.play([0.5] * 6, 1010)
        self.assertEqual(self.store.find(), [])

    def test_zone(self):
        self.cam.configure({"zone": [0.9, 1, 0.6, 0]})
        self.play([0.2] * 6)
        self.assertEqual(self.store.find(), [])
        self.play([0.25, 0.35, 0.45, 0.55, 0.65, 0.7, 0.7], 1001.2)
        self.assertEqual(len(self.store.find()), 1)

    def test_line_counts_both_ways_and_ignores_jitter(self):
        self.cam.configure({"line": [0.5, 0, 0.5, 1]})
        walk = [0.3 + i * 0.05 for i in range(9)]
        state = self.play(walk)
        self.assertEqual(sum(state["counts"].values()), 1)
        state = self.play(walk[::-1], 1001.8)
        self.assertEqual(state["counts"], {"in": 1, "out": 1})
        state = self.play([0.3, 0.4, 0.495, 0.505, 0.495, 0.505, 0.4, 0.3], 1003.6)
        self.assertEqual(state["counts"], {"in": 1, "out": 1})

    def test_passing_beyond_the_end_of_a_line_is_not_a_crossing(self):
        self.assertEqual(crossed([0.5, 0, 0.5, 0.4], (0.4, 0.9), (0.6, 0.9)), 0)
        self.assertNotEqual(crossed([0.5, 0, 0.5, 1], (0.4, 0.9), (0.6, 0.9)), 0)

    def test_track_ids(self):
        t = Tracker()
        for i in range(6):
            tracks = t.update([person(0.2 + i * 0.03), person(0.8 - i * 0.03)], i * 0.1)
        self.assertEqual(sorted(x.id for x in tracks), [1, 2])

    def test_search_treats_wildcards_as_text(self):
        self.play([0.5] * 5)
        self.assertEqual(len(self.store.find("RED car")), 1)
        self.assertEqual(self.store.find("%"), [])

    def test_bad_settings(self):
        for bad in ({"zone": [1, 2]}, {"line": [0, 0, float("nan"), 1]}, {"conf": "x"}):
            with self.assertRaises(ValueError):
                clean(bad)

    def test_clip_has_the_seconds_before_and_the_right_length(self):
        self.cam.configure({"clips": ["people"], "watch": []})
        self.play([None] * 25)                                  # 5 empty seconds
        self.play([0.5] * 40, 1005)
        self.assertTrue(self.cam.recorder.active)
        self.cam.recorder.finish()
        cam, label, frames, cover = self.cam.recorder.encoder.jobs.get_nowait()
        self.assertEqual((cam, label), ("Test", "person"))
        # The object is noticed up to a second late, because a still, empty scene is checked once a second.
        self.assertTrue(1002.3 < frames[0][0] < 1003.5, frames[0][0])
        self.assertEqual(self.store.find(), [])                 # clips work without alerts
        clip = self.store.add_clip(cam, label, frames[0][0], cover, lambda path: encode(frames, path))
        with av.open(self.store.clip_path(clip)) as video:
            self.assertEqual(video.streams.video[0].codec_context.name, "h264")
            self.assertEqual(sum(1 for _ in video.decode(video=0)), len(frames))
            self.assertAlmostEqual(video.duration / 1e6, frames[-1][0] - frames[0][0], delta=0.4)
        self.store.remove_clip(clip)
        self.assertEqual((self.store.find_clips(), os.listdir(self.store.clips)), ([], []))

    def test_no_clip_when_not_chosen_or_alarm_off(self):
        self.play([0.5] * 6)
        self.cam.configure({"armed": False, "clips": ["person"]})
        self.play([0.5] * 6, 1010)
        self.assertFalse(self.cam.recorder.active)

    def test_one_clip_per_visit(self):
        self.cam.configure({"clips": ["person"]})
        self.play([0.5] * 10)
        self.cam.recorder.finish()
        self.play([0.5] * 200, 1002)
        self.assertFalse(self.cam.recorder.active)
        self.assertEqual(self.cam.recorder.encoder.jobs.qsize(), 1)

    def test_rotating_the_phone_keeps_the_clip(self):
        shots = []
        for i, size in enumerate([(321, 241), (240, 320)]):
            out = io.BytesIO()
            Image.new("RGB", size).save(out, "JPEG")
            shots.append((i * 0.1, out.getvalue()))
        path = os.path.join(self.folder.name, "x.mp4")
        encode(shots, path)
        with av.open(path) as video:
            self.assertEqual({(f.width, f.height) for f in video.decode(video=0)}, {(320, 240)})

    def test_stay_alert_waits_and_survives_short_gaps(self):
        self.cam.configure({"stay": 10})
        self.play([0.5] * 40)                                   # 8 seconds, then gone
        self.play([None] * 40, 1008)
        self.assertEqual(self.store.find(), [])
        self.play(([0.5] * 20 + [None] * 5) * 3, 1020)          # 15 seconds with one-second gaps
        self.assertEqual([e["kind"] for e in self.store.find()], ["stayed"])

    def test_schedule_past_midnight_and_manual_change(self):
        self.assertEqual([scheduled(["23:00", "06:00"], t) for t in ("22:59", "23:00", "02:00", "06:00")], [False, True, True, False])
        self.assertEqual([scheduled(["09:00", "17:00"], t) for t in ("08:59", "09:00", "17:00")], [False, True, False])
        self.cam.configure({"schedule": ["23:00", "06:00"]})
        self.assertIs(self.cam.plan("20:00"), False)
        self.assertIsNone(self.cam.plan("20:05"))               # a manual change is left alone here
        self.assertIs(self.cam.plan("23:00"), True)
        for bad in (["25:00", "06:00"], ["06:00", "06:00"], ["6:00"], ["06:00\n", "07:00"]):
            with self.assertRaises(ValueError):
                clean({"schedule": bad})

    def test_visits_are_counted_once_even_with_the_alarm_off(self):
        self.cam.configure({"armed": False})
        self.play([0.5] * 10 + [None] * 40 + [0.5] * 10)        # the detector loses it for 8 seconds
        self.assertEqual(len(self.store.visits([], 0, 9e9)), 1)
        self.play([0.1] * 5, 1200)
        self.assertEqual(len(self.store.visits(["person"], 0, 9e9)), 2)
        self.cam.configure({"log": False})
        self.play([0.9] * 5, 1500)
        self.assertEqual(len(self.store.visits([], 0, 9e9)), 2)

    def test_questions_about_the_day(self):
        now = datetime.datetime(2026, 12, 29, 18, 0)
        at = lambda day, hour, minute=0: datetime.datetime(2026, 12, day, hour, minute).timestamp()
        for label, when in (("person", at(28, 9)), ("car", at(28, 23)), ("person", at(29, 8, 5)), ("person", at(29, 13)),
                            ("person", at(29, 13, 30)), ("car", at(29, 16, 40)), ("dog", at(29, 17))):
            self.store.add_visit("Gate", label, when)
        event = self.store.add("Gate", "seen", "car", 0.9, Image.new("RGB", (9, 9)), at(29, 16, 40))
        self.store.describe(event, "Street. Red car")
        ask = lambda q: diary.answer(q, self.store, now)
        self.assertEqual(ask("How many people came today?"), "Person: 3 visits today. First 08:05, latest 13:30.")
        self.assertEqual(ask("How many people came yesterday"), "Person: 1 visit yesterday. At yesterday 09:00.")
        self.assertEqual(ask("when did the last car arrive?"), "Last car in the log: 16:40.")
        self.assertEqual(ask("When was the first person seen today?"), "First person today: 08:05.")
        self.assertEqual(ask("did any cars come last night?"), "Car: 1 visit last night. At yesterday 23:00.")
        self.assertEqual(ask("how many people this morning"), "Person: 1 visit this morning. At 08:05.")
        self.assertEqual(ask("how many vehicles in the last 2 hours"), "Car: 1 visit in the last 2 hours. At 16:40.")
        self.assertEqual(ask("was there a cat today?"), "No cat today.")
        self.assertEqual(ask("how many red cars today"), "1 alert mentions a red car today. Latest: 16:40.")
        self.assertIn("5 visits today: person 3, car 1, dog 1.", ask("what happened today?"))
        self.assertIn("Busiest hour: 13:00 to 14:00, 2 visits.", ask("when was it busiest today?"))

    def test_commands_are_not_mistaken_for_questions(self):
        for text in ("watch for cars", "tell me when a car arrives", "alert me when a dog shows up", "turn off the alarm",
                     "what do you see right now", "stop watching for cars", "how many unicorns came"):
            self.assertIsNone(diary.answer(text, self.store), text)

    def test_battery_saver(self):
        def read(percent, heat, plugged="UNPLUGGED"):
            with open(os.path.join(self.folder.name, "battery.json"), "w") as f:
                json.dump({"percentage": percent, "temperature": heat, "plugged": plugged}, f)
            phone.read = 0
            phone.update()
            return phone.level
        phone = Phone(self.folder.name)
        self.assertEqual([read(80, 35), read(80, 42.5), read(80, 41), read(80, 39)], ["full", "slow", "slow", "full"])
        self.assertEqual([read(18, 30), read(22, 30), read(24, 30), read(9, 30)], ["slow", "slow", "full", "rest"])
        self.assertEqual([read(9, 30, "PLUGGED_AC"), read(100, 47, "PLUGGED_AC")], ["full", "rest"])
        phone.saver = "off"
        self.assertEqual(phone.pace, 0)
        old = time.time() - 900
        os.utime(os.path.join(self.folder.name, "battery.json"), (old, old))
        phone.read = 0
        phone.update()
        self.assertEqual((phone.level, phone.state()["link"]), ("full", "waiting"))

    def test_saver_skips_pictures(self):
        self.cam.phone.saver = "on"
        self.play([0.5] * 20, step=0.1)
        self.assertTrue(5 <= len(self.cam.times) <= 8, len(self.cam.times))

    def test_words(self):
        self.assertEqual([to_label(w) for w in ("Cars", "a man", "buses", "people", "unicorn")],
                         ["car", "person", "bus", "person", None])
        self.assertEqual(summary({"scene": {"location": "kitchen"}, "objects": [
            {"name": "mug", "description": {"color": "red"}}], "text": [{"string": "HELLO"}]}),
            'Kitchen. red mug. Text: "HELLO"')


if __name__ == "__main__":
    unittest.main()
