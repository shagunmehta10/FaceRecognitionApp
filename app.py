"""
Face Recognition web app (Flask + OpenCV LBPH + SQLite).

Run locally:   python app.py          ->  http://127.0.0.1:5000
Production:    gunicorn -b 0.0.0.0:$PORT -w 1 --threads 4 app:app

Environment variables (all optional)
  ADMIN_TOKEN   if set, managing people / activity / retraining requires this token
  APP_DATA_DIR  where the database, model and enrolled faces live (default ./instance)
  PORT          port for `python app.py` (default 5000)
"""
import base64
import binascii
import os
from functools import wraps

from flask import Flask, Response, jsonify, render_template, request

import db
from face_engine import ModelNotReady, engine, load_gray

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
MIN_ENROLL_FACES = 3
MAX_ENROLL_FILES = 20


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if ADMIN_TOKEN and request.headers.get("X-Admin-Token", "") != ADMIN_TOKEN:
            return jsonify(ok=False, error="Admin token required."), 401
        return fn(*args, **kwargs)
    return wrapper


def bootstrap():
    """Create the database, then load (or train) the model. Safe to call repeatedly."""
    meta = engine.load_or_train()
    db.init(engine.seed_labels())
    return meta


# --------------------------------------------------------------------------- pages
@app.get("/")
def page_recognize():
    return render_template("recognize.html", page="recognize")


@app.get("/people")
def page_people():
    return render_template("people.html", page="people", admin_protected=bool(ADMIN_TOKEN))


@app.get("/activity")
def page_activity():
    return render_template("activity.html", page="activity")


@app.get("/model")
def page_model():
    return render_template("model.html", page="model")


@app.get("/health")
def health():
    return jsonify(ok=True, model_ready=engine.ready)


# --------------------------------------------------------------------------- recognition
def _read_image_bytes():
    if "image" in request.files:
        return request.files["image"].read()
    payload = request.get_json(silent=True) or {}
    data = payload.get("image")
    if data:
        try:
            return base64.b64decode(data.split(",")[-1], validate=False)
        except (binascii.Error, ValueError):
            return None
    return None


@app.post("/api/recognize")
def api_recognize():
    raw = _read_image_bytes()
    if not raw:
        return jsonify(ok=False, error="No image received."), 400
    try:
        gray = load_gray(raw)
    except Exception:
        return jsonify(ok=False, error="That file is not a readable image."), 400

    try:
        faces = engine.recognize(gray)
    except ModelNotReady:
        return jsonify(ok=False, error="The model is not ready yet."), 503

    names = db.person_names()
    for f in faces:
        f["name"] = names.get(f["label"]) if f["label"] is not None else None

    payload = request.get_json(silent=True) or {}
    wants_log = request.form.get("log") == "1" or payload.get("log") is True
    if wants_log and faces:
        db.log_faces(request.form.get("source") or payload.get("source") or "upload", faces)

    h, w = gray.shape
    return jsonify(ok=True, width=int(w), height=int(h), faces=faces, threshold=engine.threshold)


# --------------------------------------------------------------------------- people
@app.get("/api/people")
@admin_required
def api_people():
    people = db.list_people()
    for p in people:
        p["images"] = engine.enrolled_count(p["label"]) if p["source"] == "enrolled" else None
    return jsonify(ok=True, people=people)


@app.post("/api/people")
@admin_required
def api_enroll():
    name = (request.form.get("name") or "").strip()
    if not 1 <= len(name) <= 60:
        return jsonify(ok=False, error="Enter a name (1-60 characters)."), 400
    if request.form.get("consent") != "true":
        return jsonify(ok=False, error="Consent is required to store a person's face data."), 400
    files = request.files.getlist("images")[:MAX_ENROLL_FILES]
    if not files:
        return jsonify(ok=False, error="Add at least one photo."), 400

    faces, rejected = [], []
    for f in files:
        try:
            gray = load_gray(f.read())
        except Exception:
            rejected.append({"file": f.filename, "reason": "not a readable image"})
            continue
        face, problem = engine.face_for_enrollment(gray)
        if face is None:
            rejected.append({"file": f.filename, "reason": problem})
        else:
            faces.append(face)

    if len(faces) < MIN_ENROLL_FACES:
        return jsonify(
            ok=False, rejected=rejected,
            error=f"Only {len(faces)} usable face photo(s). At least {MIN_ENROLL_FACES} are needed "
                  f"(one clear face per photo, different angles/expressions work best).",
        ), 422

    label = db.add_person(name)
    engine.save_enrollment(label, faces)
    try:
        engine.train()
    except Exception as exc:  # roll back so we never keep a half-enrolled person
        engine.delete_enrollment(label)
        db.delete_person(label)
        engine.train()
        return jsonify(ok=False, error=f"Training failed: {exc}"), 500
    return jsonify(ok=True, label=label, name=name, used=len(faces), rejected=rejected), 201


@app.patch("/api/people/<int:label>")
@admin_required
def api_rename(label):
    name = ((request.get_json(silent=True) or {}).get("name") or "").strip()
    if not 1 <= len(name) <= 60:
        return jsonify(ok=False, error="Enter a name (1-60 characters)."), 400
    if not db.rename_person(label, name):
        return jsonify(ok=False, error="Person not found."), 404
    return jsonify(ok=True)


@app.delete("/api/people/<int:label>")
@admin_required
def api_delete_person(label):
    person = db.get_person(label)
    if not person:
        return jsonify(ok=False, error="Person not found."), 404
    if person["source"] != "enrolled":
        return jsonify(ok=False, error="Demo dataset subjects cannot be deleted (they can be renamed)."), 400
    engine.delete_enrollment(label)
    db.delete_person(label)
    engine.train()
    return jsonify(ok=True)


# --------------------------------------------------------------------------- activity & model
@app.get("/api/log")
@admin_required
def api_log():
    rows = db.get_log(request.args.get("limit", 200), request.args.get("status"))
    return jsonify(ok=True, rows=rows, stats=db.stats())


@app.get("/api/log.csv")
@admin_required
def api_log_csv():
    return Response(
        db.log_csv(), mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=recognition_log.csv"},
    )


@app.delete("/api/log")
@admin_required
def api_log_clear():
    return jsonify(ok=True, deleted=db.clear_log())


@app.get("/api/model")
def api_model():
    return jsonify(ok=True, ready=engine.ready, meta=engine.meta)


@app.post("/api/retrain")
@admin_required
def api_retrain():
    return jsonify(ok=True, meta=engine.train())


@app.errorhandler(413)
def too_large(_):
    return jsonify(ok=False, error="Upload too large (limit 32 MB)."), 413


@app.errorhandler(404)
def not_found(_):
    if request.path.startswith("/api/"):
        return jsonify(ok=False, error="Not found."), 404
    return render_template("recognize.html", page="recognize"), 404


@app.errorhandler(500)
def server_error(_):
    return jsonify(ok=False, error="Unexpected server error."), 500


# Runs on import so it also works under gunicorn / waitress.
bootstrap()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    print(f"\n  Face Recognition ready -> http://127.0.0.1:{port}\n")
    app.run(host="127.0.0.1" if not os.environ.get("PORT") else "0.0.0.0", port=port, debug=False)
