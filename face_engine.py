"""
Face detection + LBPH recognition engine.

What was wrong in the original project (and what this module fixes)
-------------------------------------------------------------------
1. The original trained LBPH on WHOLE photos but, in the web app, queried it with
   cropped face regions of a different size. LBPH histograms are position-based,
   so the two never matched properly. Here training and prediction use exactly
   the same pipeline: detect face -> crop -> resize to 128x128 -> CLAHE.
2. The original used radius=4, neighbors=14, grid 9x9. That creates 2^14 bins per
   cell and produced an 872 MB model file. Standard LBPH settings (1, 8, 8x8)
   give a model of a few MB and work as well or better on this data.
3. The "Unknown" threshold was a hard-coded guess (80). It is now calibrated
   from data at training time (see `_calibrate`).
4. The model file was never shipped, so the app could not start. The model is
   now trained automatically on first run.
"""
import io
import json
import os
import shutil
import threading
import time
from datetime import datetime, timezone

import cv2
import numpy as np
from PIL import Image, ImageOps
from sklearn.metrics import classification_report, confusion_matrix

Image.MAX_IMAGE_PIXELS = 50_000_000

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SEED_DIR = os.path.join(BASE_DIR, "seed_data", "yale")
DATA_DIR = os.environ.get("APP_DATA_DIR", os.path.join(BASE_DIR, "instance"))
ENROLL_DIR = os.path.join(DATA_DIR, "enrolled")
MODEL_PATH = os.path.join(DATA_DIR, "lbph_model.yml")
META_PATH = os.path.join(DATA_DIR, "model_meta.json")

FACE_SIZE = 128
MAX_SIDE = 1280
DEFAULT_THRESHOLD = 90.0
FIRST_ENROLLED_LABEL = 100  # demo subjects are 1..15, enrolled people start at 100

os.makedirs(ENROLL_DIR, exist_ok=True)


class ModelNotReady(RuntimeError):
    pass


# ----------------------------------------------------------------------------
# Image helpers
# ----------------------------------------------------------------------------
def load_gray(src):
    """Load a file path or raw bytes as an upright grayscale uint8 array."""
    img = Image.open(src if isinstance(src, str) else io.BytesIO(src))
    img = ImageOps.exif_transpose(img)  # phone photos are often rotated via EXIF
    img = img.convert("L")  # for animated GIFs this is the first frame
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE))
    return np.asarray(img, dtype=np.uint8)


def _find_cascade():
    candidates = [os.environ.get("FACE_CASCADE_PATH")]
    try:
        candidates.append(os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml"))
    except Exception:
        pass
    candidates.append(os.path.join(BASE_DIR, "haarcascade_frontalface_default.xml"))
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    raise RuntimeError(
        "Could not find haarcascade_frontalface_default.xml. Reinstall opencv-contrib-python-headless "
        "or set FACE_CASCADE_PATH."
    )


_CLAHE = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))


def crop_face(gray, box):
    x, y, w, h = box
    face = gray[max(y, 0): y + h, max(x, 0): x + w]
    return cv2.resize(face, (FACE_SIZE, FACE_SIZE), interpolation=cv2.INTER_AREA)


def normalize(face):
    """Lighting normalisation applied identically at training and prediction time."""
    return _CLAHE.apply(face)


def center_square(gray):
    h, w = gray.shape
    s = min(h, w)
    y, x = (h - s) // 2, (w - s) // 2
    return cv2.resize(gray[y:y + s, x:x + s], (FACE_SIZE, FACE_SIZE), interpolation=cv2.INTER_AREA)


def _new_recognizer():
    # Standard LBPH settings: radius=1, neighbors=8, 8x8 grid.
    return cv2.face.LBPHFaceRecognizer_create(radius=1, neighbors=8, grid_x=8, grid_y=8)


def _subject_label(filename):
    """'subject07.happy.gif' -> 7"""
    head = os.path.basename(filename).split(".")[0].lower()
    if not head.startswith("subject"):
        return None
    try:
        return int(head.replace("subject", ""))
    except ValueError:
        return None


# ----------------------------------------------------------------------------
# Engine
# ----------------------------------------------------------------------------
class Engine:
    def __init__(self):
        self.lock = threading.RLock()  # OpenCV cascades / recognisers are not thread safe
        self.cascade = cv2.CascadeClassifier(_find_cascade())
        self.recognizer = None
        self.meta = {}
        self._seed_cache = {}

    # -- properties --------------------------------------------------------
    @property
    def threshold(self):
        return float(self.meta.get("threshold", DEFAULT_THRESHOLD))

    @property
    def ready(self):
        return self.recognizer is not None

    # -- detection ---------------------------------------------------------
    def detect(self, gray):
        h, w = gray.shape
        min_size = max(40, int(min(h, w) * 0.08))
        eq = cv2.equalizeHist(gray)
        boxes = self.cascade.detectMultiScale(
            eq, scaleFactor=1.1, minNeighbors=6, minSize=(min_size, min_size)
        )
        boxes = [tuple(int(v) for v in b) for b in boxes]
        boxes.sort(key=lambda b: b[2] * b[3], reverse=True)
        return boxes[:8]

    def face_for_enrollment(self, gray):
        """Return (face128 | None, problem | None). Rejects empty and group photos."""
        with self.lock:
            boxes = self.detect(gray)
        if not boxes:
            return None, "no face found"
        if len(boxes) > 1 and boxes[1][2] * boxes[1][3] > 0.35 * boxes[0][2] * boxes[0][3]:
            return None, "more than one face"
        return crop_face(gray, boxes[0]), None

    # -- training data -----------------------------------------------------
    def _seed(self, split):
        if split in self._seed_cache:
            return self._seed_cache[split]
        folder = os.path.join(SEED_DIR, split)
        items = []
        if os.path.isdir(folder):
            for name in sorted(os.listdir(folder)):
                label = _subject_label(name)
                if label is None:
                    continue
                try:
                    gray = load_gray(os.path.join(folder, name))
                except Exception:
                    continue
                boxes = self.detect(gray)
                face = crop_face(gray, boxes[0]) if boxes else center_square(gray)
                items.append((label, face))
        self._seed_cache[split] = items
        return items

    def _enrolled(self):
        items = []
        if not os.path.isdir(ENROLL_DIR):
            return items
        for folder in sorted(os.listdir(ENROLL_DIR)):
            if not folder.isdigit():
                continue
            full = os.path.join(ENROLL_DIR, folder)
            for name in sorted(os.listdir(full)):
                if not name.lower().endswith(".png"):
                    continue
                face = cv2.imread(os.path.join(full, name), cv2.IMREAD_GRAYSCALE)
                if face is not None:
                    items.append((int(folder), cv2.resize(face, (FACE_SIZE, FACE_SIZE))))
        return items

    def enrolled_count(self, label):
        folder = os.path.join(ENROLL_DIR, str(label))
        if not os.path.isdir(folder):
            return 0
        return len([n for n in os.listdir(folder) if n.lower().endswith(".png")])

    def save_enrollment(self, label, faces):
        folder = os.path.join(ENROLL_DIR, str(label))
        os.makedirs(folder, exist_ok=True)
        stamp = int(time.time() * 1000)
        for i, face in enumerate(faces):
            # Only the cropped 128x128 grayscale face is kept - never the original photo.
            cv2.imwrite(os.path.join(folder, f"{stamp}_{i}.png"), face)

    def delete_enrollment(self, label):
        shutil.rmtree(os.path.join(ENROLL_DIR, str(label)), ignore_errors=True)

    def seed_labels(self):
        return sorted({l for l, _ in self._seed("train")} | {l for l, _ in self._seed("test")})

    # -- training ----------------------------------------------------------
    @staticmethod
    def _fit(samples):
        rec = _new_recognizer()
        rec.train([normalize(f) for _, f in samples], np.array([l for l, _ in samples], dtype=np.int32))
        return rec

    def _expected_labels(self):
        return sorted({l for l, _ in self._seed("train")} | {l for l, _ in self._enrolled()})

    def train(self):
        with self.lock:
            seed_train, seed_test, enrolled = self._seed("train"), self._seed("test"), self._enrolled()
            known = seed_train + enrolled
            if not known:
                raise RuntimeError("No training images found (seed_data/yale/train is empty).")

            rec = self._fit(known)
            tmp = MODEL_PATH.replace(".yml", ".tmp.yml")
            rec.write(tmp)
            os.replace(tmp, MODEL_PATH)

            threshold, calibration = self._calibrate(seed_train, seed_test)
            self.recognizer = rec
            self.meta = {
                "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "labels": sorted({l for l, _ in known}),
                "train_images": len(known),
                "enrolled_images": len(enrolled),
                "threshold": threshold,
                "calibration": calibration,
                "evaluation": self._evaluate(rec, seed_test, {l for l, _ in known}),
                "params": {"radius": 1, "neighbors": 8, "grid": "8x8", "face_size": FACE_SIZE},
                "model_size_mb": round(os.path.getsize(MODEL_PATH) / 1e6, 2),
            }
            with open(META_PATH, "w", encoding="utf-8") as fh:
                json.dump(self.meta, fh, indent=2)
            return self.meta

    def _evaluate(self, rec, seed_test, known_labels):
        """Closed-set accuracy on the held-out demo test images (demo subjects only)."""
        rows = [(l, f) for l, f in seed_test if l in known_labels]
        if not rows:
            return None
        y_true, y_pred, dist = [], [], []
        for label, face in rows:
            pred, d = rec.predict(normalize(face))
            y_true.append(label)
            y_pred.append(int(pred))
            dist.append(float(d))
        labels = sorted(set(y_true))
        report = classification_report(y_true, y_pred, labels=labels, output_dict=True, zero_division=0)
        return {
            "n_test": len(rows),
            "accuracy": round(float(np.mean(np.array(y_true) == np.array(y_pred))), 4),
            "macro_f1": round(float(report["macro avg"]["f1-score"]), 4),
            "labels": labels,
            "confusion": confusion_matrix(y_true, y_pred, labels=labels).tolist(),
            "per_class": {str(l): {k: round(float(report[str(l)][k]), 3) for k in ("precision", "recall", "f1-score")}
                          for l in labels if str(l) in report},
            "mean_distance": round(float(np.mean(dist)), 1),
        }

    def _calibrate(self, seed_train, seed_test):
        """
        Pick the "Unknown" distance threshold from data instead of guessing.

        Train a temporary model that has never seen the 3 highest-numbered demo
        subjects. Their images play the role of strangers (impostors); the other
        subjects' test images are genuine attempts. Choose the threshold that
        best separates them (balanced accuracy). With only 15 subjects this is a
        rough estimate, which is reported honestly in the UI.
        """
        labels = sorted({l for l, _ in seed_train})
        if len(labels) < 8:
            return DEFAULT_THRESHOLD, None
        held = set(labels[-3:])
        tmp = self._fit([(l, f) for l, f in seed_train if l not in held])

        genuine = []
        for label, face in seed_test:
            if label in held:
                continue
            pred, d = tmp.predict(normalize(face))
            genuine.append((int(pred) == label, float(d)))
        impostor = [float(tmp.predict(normalize(f))[1]) for l, f in seed_train + seed_test if l in held]
        if not genuine or not impostor:
            return DEFAULT_THRESHOLD, None

        values = sorted({d for _, d in genuine} | set(impostor))
        cuts = [values[0] - 1] + [(a + b) / 2 for a, b in zip(values, values[1:])] + [values[-1] + 1]
        best = None
        for t in cuts:
            tpr = float(np.mean([ok and d <= t for ok, d in genuine]))
            tnr = float(np.mean([d > t for d in impostor]))
            score = (tpr + tnr) / 2
            if best is None or score > best[0] + 1e-9:
                best = (score, t, tpr, tnr)
        score, t, tpr, tnr = best
        return round(float(t), 1), {
            "genuine_samples": len(genuine),
            "impostor_samples": len(impostor),
            "true_accept_rate": round(tpr, 3),
            "true_reject_rate": round(tnr, 3),
            "balanced_accuracy": round(score, 3),
            "genuine_median_distance": round(float(np.median([d for _, d in genuine])), 1),
            "impostor_median_distance": round(float(np.median(impostor)), 1),
        }

    def load_or_train(self):
        """Load the saved model if it is valid and up to date, otherwise train it."""
        with self.lock:
            try:
                with open(META_PATH, encoding="utf-8") as fh:
                    meta = json.load(fh)
                rec = _new_recognizer()
                rec.read(MODEL_PATH)
                if meta.get("labels") == self._expected_labels():
                    self.recognizer, self.meta = rec, meta
                    return meta
            except Exception:
                pass
            return self.train()

    # -- recognition -------------------------------------------------------
    def recognize(self, gray):
        with self.lock:
            if not self.ready:
                raise ModelNotReady("Model is not trained yet.")
            t = self.threshold
            out = []
            for box in self.detect(gray):
                face = normalize(crop_face(gray, box))
                label, dist = self.recognizer.predict(face)
                dist = float(dist)
                known = dist <= t
                out.append({
                    "box": list(box),
                    "status": "recognized" if known else "unknown",
                    "label": int(label) if known else None,
                    "nearest_label": int(label),
                    "distance": round(dist, 1),
                    # Heuristic 0-100 strength bar; NOT a probability.
                    "strength": int(round(100 * float(np.clip(1 - dist / (1.5 * t), 0, 1)))),
                })
            return out


engine = Engine()
