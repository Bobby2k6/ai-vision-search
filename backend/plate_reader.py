"""
Finds and reads the number plates in stored videos and remembers them, so that a plate search only has to
compare text.

The plates are looked for directly in the picture, not inside the indexed vehicles: a scooter that is
hidden behind its riders is often not recognised as a vehicle although its plate is clearly visible.

A video is read when it is indexed. Videos indexed before that are read by
`python -m backend.scripts.read_plates`, or by the first plate search that needs them.
"""
import json
import os
import sqlite3
import threading
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from .config import TEMP_DOWNLOADS_DIR
from .video_frames import sampled_frames
from .license_plate import canonicalize_for_comparison, four_point_transform, is_full_plate, normalize_ocr_text

# Increase this number after changing how plates are found or read: every video is then read again when needed.
READER_VERSION = 1
PLATE_READS_DB = os.path.join(os.path.dirname(TEMP_DOWNLOADS_DIR), "plate_sightings.db")

DETECTOR_MODEL = "yolo-v9-t-384-license-plate-end2end"
READER_MODELS = ("cct-xs-v2-global-model", "cct-s-v2-global-model")
DETECTOR_MIN_CONFIDENCE = 0.20
SCAN_FPS = float(os.environ.get("PLATE_SCAN_FPS", "5"))   # a passing plate can be readable for under a second
MIN_PLATE_W, MIN_PLATE_H = 38, 14     # smaller plates cannot be read
PARKED_READS = 4                      # a plate that stays in the same place is read this often...
PARKED_RECHECK_SEC = 30.0             # ...and again after it was away for this long

# A typed plate matches a sighting if one reading is at least this similar and the best three are on average.
# Measured on real footage: 11 of 11 known plates found, under 1 % of made-up plates matched anything.
MATCH_BEST, MATCH_TOP3 = 0.80, 0.73
# It also matches if its last four digits were read correctly this often, at this many different moments: on
# two-line plates the small upper line (AP31BH) is often misread while the large number below it is right.
NUMBER_READS, NUMBER_MOMENTS = 3, 2


def plate_workers():
    """Frames searched at the same time. More than half of the (logical) processors makes it slower."""
    env = os.environ.get("PLATE_OCR_WORKERS")
    if env and env.isdigit() and int(env) >= 1:
        return int(env)
    return max(1, min(8, (os.cpu_count() or 2) // 2))


# --- models --------------------------------------------------------------------
def onnx_providers():
    """Where onnxruntime runs the models: the NVIDIA graphics card if onnxruntime-gpu is installed and torch can
    use the card, else the processor. onnxruntime-gpu lists CUDA even on a computer without a working card, so
    torch is asked; importing torch also loads the CUDA libraries that onnxruntime-gpu needs."""
    import onnxruntime
    if "CUDAExecutionProvider" in onnxruntime.get_available_providers():
        try:
            import torch
            if torch.cuda.is_available():
                return ["CUDAExecutionProvider", "CPUExecutionProvider"]
        except Exception:
            pass
    return ["CPUExecutionProvider"]


_models = None
_models_lock = threading.Lock()


def _load_models():
    """(plate detector, [plate readers]); downloaded once (about 15 MB), then loaded from the user's cache folder."""
    global _models
    with _models_lock:
        if _models is None:
            import onnxruntime
            from fast_plate_ocr import LicensePlateRecognizer
            from open_image_models import create_detector
            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = 1   # the frames are already spread over several threads
            settings = {"providers": onnx_providers(), "sess_options": options}
            detector = create_detector(DETECTOR_MODEL, conf_thresh=DETECTOR_MIN_CONFIDENCE, **settings)
            _models = detector, [LicensePlateRecognizer(name, **settings) for name in READER_MODELS]
    return _models


def plate_reader_problem():
    """None if plates can be read on this computer, else the reason."""
    try:
        _load_models()
        return None
    except ImportError as err:
        return (f"The number-plate reader is not installed ({err}). Run: "
                f"pip install --no-deps fast-plate-ocr open-image-models rich pyyaml markdown-it-py mdurl pygments")
    except Exception as err:
        return f"The number-plate reader could not be loaded: {err}"


# --- finding and reading plates in one frame -----------------------------------
def _overlap(a, b):
    """Intersection over union of two boxes."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    both = w * h
    return both / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - both)


def _tiles(width, height):
    """Six overlapping parts of the picture: in the whole picture at once, plates are too small to be found."""
    w, h = width * 5 // 12, height * 7 // 12
    return [(x, y, w, h) for y in (0, height - h) for x in (0, (width - w) // 2, width - w)]


def _moving_tiles(gray, previous, tiles):
    """The tiles where something of some size moved (`gray` pictures are a quarter of the frame's size)."""
    if previous is None:
        return tiles
    moved = (cv2.absdiff(gray, previous) > 25).astype("uint8")
    # share of moved pixels per 8x8 block, so that noise and leaves do not count
    blocks = cv2.resize(moved * 255, (gray.shape[1] // 8, gray.shape[0] // 8), interpolation=cv2.INTER_AREA) > 90
    return [(x, y, w, h) for x, y, w, h in tiles
            if np.count_nonzero(blocks[y // 32:(y + h) // 32, x // 32:(x + w) // 32]) >= 12]


def _find_plates(frame, tiles):
    """Boxes [x1, y1, x2, y2] of the plates in these parts of the frame."""
    detector, _readers = _load_models()
    boxes = []
    for x, y, w, h in tiles:
        for found in detector.predict(frame[y:y + h, x:x + w]):
            b = found.bounding_box
            box = [int(b.x1 + x), int(b.y1 + y), int(b.x2 + x), int(b.y2 + y)]
            bw, bh = box[2] - box[0], box[3] - box[1]
            if bw < MIN_PLATE_W or bh < MIN_PLATE_H or not 0.9 < bw / bh < 7 or bw > frame.shape[1] // 4:
                continue
            if all(_overlap(box, other) <= 0.5 for other in boxes):
                boxes.append(box)
    return boxes


def _straightened(crop):
    """The plate seen from the front, or None if its outline is not clear."""
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(cv2.GaussianBlur(gray, (5, 5), 0), 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    hull = cv2.convexHull(max(contours, key=cv2.contourArea))
    if cv2.contourArea(hull) < 0.4 * gray.size:
        return None
    for tolerance in (0.03, 0.05, 0.08, 0.10):
        corners = cv2.approxPolyDP(hull, tolerance * cv2.arcLength(hull, True), True)
        if len(corners) == 4:
            return four_point_transform(crop, corners.reshape(4, 2).astype("float32"))
    return four_point_transform(crop, cv2.boxPoints(cv2.minAreaRect(hull)).astype("float32"))


def _read_plate(frame, box):
    """Every reading of one plate: two readers, each on the plate as it is and straightened."""
    _detector, readers = _load_models()
    dx, dy = int((box[2] - box[0]) * 0.1), int((box[3] - box[1]) * 0.1)
    crop = frame[max(0, box[1] - dy):box[3] + dy, max(0, box[0] - dx):box[2] + dx]
    texts = []
    for picture in (crop, _straightened(crop)):
        if picture is None or picture.size == 0:
            continue
        for reader in readers:
            text = reader.run(np.ascontiguousarray(picture))[0].plate.replace("_", "")
            if len(text) >= 5:
                texts.append(text)
    return texts


def read_photo_plate(vehicle):
    """
    The number plate in a photo of a vehicle (cut out of the photo). "" if none was read completely, None if the
    plate reader is not available. The plate is looked for at several sizes; the most frequent reading wins.
    """
    if plate_reader_problem():
        return None
    detector, _readers = _load_models()
    votes = Counter()
    for side in (1280, 800, 500, 350):
        scale = min(1.0, side / max(vehicle.shape[:2]))
        picture = np.ascontiguousarray(cv2.resize(vehicle, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA))
        for found in detector.predict(picture):
            b = found.bounding_box
            box = [max(0, int(b.x1)), max(0, int(b.y1)), int(b.x2), int(b.y2)]
            votes.update(t for t in _read_plate(picture, box) if is_full_plate(t))
    return votes.most_common(1)[0][0] if votes else ""


# --- reading a whole video -----------------------------------------------------
class _Sightings:
    """Joins the plates found in successive frames into sightings of one vehicle."""

    def __init__(self):
        self.done, self.open = [], []

    def wants(self, ts, box):
        """False for a plate that stays in the same place and was read often enough."""
        for s in self.open:
            if ts - s["seen"] <= PARKED_RECHECK_SEC and _overlap(s["box"], box) > 0.7:
                s["still"] += 1
                s["seen"], s["box"] = ts, box
                return s["still"] <= PARKED_READS
        return True

    def add(self, ts, box, texts):
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        for s in list(self.open):
            if ts - s["seen"] > PARKED_RECHECK_SEC:
                self.open.remove(s)
        near = None
        for s in self.open:
            b = s["box"]
            reach = 6 * max(b[2] - b[0], box[2] - box[0])   # how far a vehicle can get between two frames
            if (ts - s["seen"] <= 1.2 and abs((b[0] + b[2]) / 2 - cx) < reach
                    and abs((b[1] + b[3]) / 2 - cy) < reach):
                near = s
        if near is None:
            near = {"still": 1, "moments": []}
            self.open.append(near)
            self.done.append(near)
        near["seen"], near["box"] = ts, box
        if texts:
            near["moments"].append({"time": round(ts, 2), "bbox": [int(v) for v in box], "texts": texts})

    def result(self):
        return [s["moments"] for s in self.done if s["moments"]]


def scan_video(video_path, workers=None, canceled=None, progress=None):
    """
    Plate sightings of a video file on this computer. A sighting is one vehicle passing by: the list of the
    moments its plate was read, [{"time", "bbox" (of the plate), "texts"}]. None if it was canceled. progress(seconds done, seconds in total) is called now and then.
    """
    _load_models()
    workers = workers or plate_workers()
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError("the video could not be opened")
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps or not 1 <= fps <= 240:
        fps = 25.0
    length = max(0.0, cap.get(cv2.CAP_PROP_FRAME_COUNT) / fps)
    step = max(1, int(round(fps / SCAN_FPS)))
    sightings, waiting, previous, tiles, n = _Sightings(), deque(), None, None, -1

    def collect():
        ts, frame, job = waiting.popleft()
        for box in job.result():
            if sightings.wants(ts, box):
                sightings.add(ts, box, _read_plate(frame, box))

    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        for n, frame in sampled_frames(cap, step, label=os.path.basename(video_path)):
            if tiles is None:
                tiles = _tiles(frame.shape[1], frame.shape[0])
            small = cv2.resize(frame, (frame.shape[1] // 4, frame.shape[0] // 4), interpolation=cv2.INTER_AREA)
            small = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
            moving = _moving_tiles(small, previous, tiles)
            previous = small
            if moving:
                waiting.append((n / fps, frame, pool.submit(_find_plates, frame, moving)))
            while len(waiting) > 2 * workers:
                collect()
            if (n // step) % 50 == 0:
                if canceled and canceled():
                    return None
                if progress:
                    progress(n / fps, length)
        while waiting:
            collect()
        if n < 0:
            raise RuntimeError("the video has no readable pictures")
        return sightings.result()
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        cap.release()   # Windows cannot delete a file that is still open


# --- saved sightings -----------------------------------------------------------
def _open_db():
    os.makedirs(os.path.dirname(PLATE_READS_DB), exist_ok=True)
    db = sqlite3.connect(PLATE_READS_DB, timeout=30)
    db.execute("CREATE TABLE IF NOT EXISTS videos (video TEXT PRIMARY KEY, version INTEGER NOT NULL, sightings TEXT NOT NULL)")
    return db


def load_sightings(video_names):
    """{video name: [sightings]} of the videos that were already read; the others are left out."""
    found = {}
    db = _open_db()
    try:
        for name in video_names:
            row = db.execute("SELECT sightings FROM videos WHERE video=? AND version=?", (name, READER_VERSION)).fetchone()
            if row:
                found[name] = json.loads(row[0])
    finally:
        db.close()
    return found


def save_sightings(video_name, sightings):
    db = _open_db()
    try:
        with db:
            db.execute("INSERT OR REPLACE INTO videos VALUES (?, ?, ?)",
                       (video_name, READER_VERSION, json.dumps(sightings)))
    finally:
        db.close()


def delete_sightings(video_name):
    db = _open_db()
    try:
        with db:
            db.execute("DELETE FROM videos WHERE video=?", (video_name,))
    finally:
        db.close()


def read_plates_after_indexing(video_name, video_path, workers=None):
    """Reads the plates of a video that was just indexed. Never raises: indexing must not fail because of it."""
    try:
        if load_sightings([video_name]):
            return
        problem = plate_reader_problem()
        if problem:
            print(f"[plates] {problem}")
            return
        sightings = scan_video(video_path, workers=workers)
        save_sightings(video_name, sightings)
        print(f"[plates] {video_name}: {len(sightings)} plate sighting(s) read")
    except Exception as err:
        print(f"[plates] could not read the plates of {video_name}: {err}")


# --- comparing with a typed plate ----------------------------------------------
def _similarity(a, b):
    """1 for equal texts, less for every character that has to be changed, added or removed."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        above, row = row, [i]
        for j, y in enumerate(b, 1):
            row.append(min(above[j] + 1, row[-1] + 1, above[j - 1] + (x != y)))
    return 1.0 - row[-1] / max(len(a), len(b), 1)


def compare_with_sighting(plate, sighting):
    """
    (is it a match, similarity of the best reading, that reading, the moment it was read).
    Similar-looking characters (0/O, 8/B) count as equal.
    """
    wanted = canonicalize_for_comparison(plate)
    scored = sorted(((_similarity(wanted, canonicalize_for_comparison(text)), text, moment)
                     for moment in sighting for text in moment["texts"]), key=lambda s: s[0], reverse=True)
    if not wanted or not scored:
        return False, 0.0, "", None
    number = wanted[-4:]
    if normalize_ocr_text(plate)[-4:].isdigit() and len(number) == 4:
        same_number = [s for s in scored if canonicalize_for_comparison(s[1]).endswith(number)]
        if len(same_number) >= NUMBER_READS and len({s[2]["time"] for s in same_number}) >= NUMBER_MOMENTS:
            return (True, *same_number[0])
    best, text, moment = scored[0]
    top3 = [s[0] for s in scored[:3]]
    match = best >= MATCH_BEST - 1e-9 and (best >= 1.0 - 1e-9 or sum(top3) / len(top3) >= MATCH_TOP3 - 1e-9)
    return match, best, text, moment
