"""Fast object detector (YOLOX, ONNX) and a small tracker that keeps IDs stable."""
import math
import os

import numpy as np
import onnxruntime as ort
from PIL import Image

LABELS = """person,bicycle,car,motorcycle,airplane,bus,train,truck,boat,traffic light,fire hydrant,stop sign,
parking meter,bench,bird,cat,dog,horse,sheep,cow,elephant,bear,zebra,giraffe,backpack,umbrella,handbag,tie,suitcase,
frisbee,skis,snowboard,sports ball,kite,baseball bat,baseball glove,skateboard,surfboard,tennis racket,bottle,
wine glass,cup,fork,knife,spoon,bowl,banana,apple,sandwich,orange,broccoli,carrot,hot dog,pizza,donut,cake,chair,
couch,potted plant,bed,dining table,toilet,tv,laptop,mouse,remote,keyboard,cell phone,microwave,oven,toaster,sink,
refrigerator,book,clock,vase,scissors,teddy bear,hair drier,toothbrush""".replace("\n", "").split(",")

SIZE = 416
MODELS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models")


def _nms(boxes, scores, limit=0.45):
    order, keep = scores.argsort()[::-1], []
    areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    while order.size:
        i, rest = order[0], order[1:]
        keep.append(i)
        w = np.minimum(boxes[i, 2], boxes[rest, 2]) - np.maximum(boxes[i, 0], boxes[rest, 0])
        h = np.minimum(boxes[i, 3], boxes[rest, 3]) - np.maximum(boxes[i, 1], boxes[rest, 1])
        inter = np.clip(w, 0, None) * np.clip(h, 0, None)
        order = rest[inter / (areas[i] + areas[rest] - inter + 1e-9) <= limit]
    return keep


class Detector:
    def __init__(self, name="nano", threads=0):
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads or max(1, min(4, (os.cpu_count() or 2) // 2))
        self.session = ort.InferenceSession(os.path.join(MODELS, f"yolox_{name}.onnx"), options,
                                            providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name
        grids, strides = [], []
        for stride in (8, 16, 32):
            n = SIZE // stride
            ys, xs = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
            grids.append(np.stack((xs, ys), 2).reshape(-1, 2))
            strides.append(np.full((n * n, 1), stride))
        self.grid = np.concatenate(grids).astype(np.float32)
        self.stride = np.concatenate(strides).astype(np.float32)

    def detect(self, image, conf=0.4):
        """Return [(label, score, [x1, y1, x2, y2])] with boxes in 0..1."""
        w, h = image.size
        scale = min(SIZE / w, SIZE / h)
        nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
        canvas = np.full((SIZE, SIZE, 3), 114, np.float32)
        canvas[:nh, :nw] = np.asarray(image.resize((nw, nh), Image.BILINEAR))[:, :, ::-1]
        out = self.session.run(None, {self.input: canvas.transpose(2, 0, 1)[None]})[0][0]
        scores = out[:, 4:5] * out[:, 5:]
        classes = scores.argmax(1)
        best = scores[np.arange(len(scores)), classes]
        mask = best >= conf
        if not mask.any():
            return []
        centre = (out[mask, :2] + self.grid[mask]) * self.stride[mask]
        size = np.exp(out[mask, 2:4]) * self.stride[mask]
        boxes = np.concatenate((centre - size / 2, centre + size / 2), 1) / np.array([nw, nh, nw, nh], np.float32)
        boxes, best, classes = boxes.clip(0, 1), best[mask], classes[mask]
        found = []
        for c in np.unique(classes):
            index = np.flatnonzero(classes == c)
            found += [(LABELS[c], float(best[index[k]]), boxes[index[k]].tolist())
                      for k in _nms(boxes[index], best[index])]
        return found


def iou(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    area = lambda r: (r[2] - r[0]) * (r[3] - r[1])
    return w * h / (area(a) + area(b) - w * h + 1e-9)


class Track:
    def __init__(self, number, label, score, box, now):
        self.id, self.label, self.score, self.box = number, label, score, box
        self.hits, self.first, self.seen = 1, now, now
        self.alerted = self.clipped = False
        self.entered, self.inside = None, 0     # when it came into the guarded area, and when it was last there
        self.visit = None
        self.anchor = None      # last point that was clearly on one side of the counting line

    @property
    def foot(self):
        return (self.box[0] + self.box[2]) / 2, self.box[3]


class Tracker:
    CONFIRM, LOST = 3, 3

    def __init__(self):
        self.tracks, self.next = [], 1

    def update(self, detections, now):
        pairs = []
        for t in self.tracks:
            for d, (label, _, box) in enumerate(detections):
                if label != t.label:
                    continue
                gap = math.dist(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2),
                                ((t.box[0] + t.box[2]) / 2, (t.box[1] + t.box[3]) / 2))
                reach = 0.6 * max(t.box[2] - t.box[0], t.box[3] - t.box[1])
                overlap = iou(t.box, box)
                if overlap > 0.2 or gap < reach:
                    pairs.append((overlap - gap, t, d))
        used, matched = set(), set()
        for _, t, d in sorted(pairs, key=lambda p: -p[0]):
            if t.id in matched or d in used:
                continue
            matched.add(t.id)
            used.add(d)
            _, t.score, box = detections[d]
            t.box = [0.35 * a + 0.65 * b for a, b in zip(t.box, box)]
            t.hits += 1
            t.seen = now
        for d, (label, score, box) in enumerate(detections):
            if d not in used:
                self.tracks.append(Track(self.next, label, score, box, now))
                self.next += 1
        self.tracks = [t for t in self.tracks if now - t.seen < self.LOST]
        return [t for t in self.tracks if t.hits >= self.CONFIRM and t.seen == now]
