"""Records 10-second MP4 clips: a few seconds from before the object appeared, then the rest live."""
import collections
import io
import queue
import threading
import time
from fractions import Fraction

import av
from PIL import Image, ImageOps

LENGTH, BEFORE = 10, 3      # seconds


def encode(frames, path):
    """Write [(time, jpeg)] as an H.264 MP4 that phones, browsers and chat apps can play."""
    first = Image.open(io.BytesIO(frames[0][1]))
    size = (first.width // 2 * 2, first.height // 2 * 2)
    with av.open(path, "w", format="mp4", options={"movflags": "faststart"}) as out:
        stream = out.add_stream("libx264", rate=30, options={"crf": "25", "preset": "veryfast"})
        stream.width, stream.height, stream.pix_fmt = *size, "yuv420p"
        stream.codec_context.time_base = Fraction(1, 1000)
        stream.thread_count = 2         # leaves the processor free for live detection
        last = -1
        for when, jpeg in frames:
            image = Image.open(io.BytesIO(jpeg)).convert("RGB")
            if image.size != size:      # the phone was rotated during the clip
                image = ImageOps.pad(image, size)
            frame = av.VideoFrame.from_image(image)
            last = max(last + 1, round((when - frames[0][0]) * 1000))
            frame.pts, frame.time_base = last, Fraction(1, 1000)
            out.mux(stream.encode(frame))
        out.mux(stream.encode())
    return round((frames[-1][0] - frames[0][0]), 1)


class Encoder:
    """Writes finished recordings one at a time in the background."""

    def __init__(self, store):
        self.store, self.jobs = store, queue.Queue()
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        while True:
            cam, label, frames, cover = self.jobs.get()
            try:
                self.store.add_clip(cam, label, frames[0][0], cover, lambda path: encode(frames, path))
            except Exception as error:
                print("Could not save a clip:", error, flush=True)


class Recorder:
    """Keeps the last few seconds of one camera and turns a trigger into a clip."""

    def __init__(self, cam, encoder):
        self.cam, self.encoder = cam, encoder
        self.recent, self.frames = collections.deque(), None
        self.lock = threading.Lock()

    @property
    def active(self):
        return self.frames is not None

    def add(self, now, jpeg):
        with self.lock:
            self.recent.append((now, jpeg))
            while now - self.recent[0][0] > BEFORE:
                self.recent.popleft()
            if self.frames is not None:
                self.frames.append((now, jpeg))

    def start(self, label, cover):
        """Begin a clip that includes the seconds already seen. Returns False when one is being recorded."""
        with self.lock:
            if self.frames is not None:
                return False
            self.frames, self.label, self.cover = list(self.recent), label, cover
            left = LENGTH - (self.frames[-1][0] - self.frames[0][0])
        # A timer, not the next frame, ends the clip, so it is kept even if the camera disconnects.
        timer = threading.Timer(left, self.finish)
        timer.daemon = True
        timer.start()
        return True

    def finish(self):
        with self.lock:
            frames, self.frames = self.frames, None
        if frames:
            self.encoder.jobs.put((self.cam, self.label, frames, self.cover))
