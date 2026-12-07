# Viewfinder – Face Recognition (Flask + OpenCV LBPH + SQLite)

## Live Demo

- **Web app:** https://face-recognition-frontend-brown.vercel.app
- **Backend health:** https://face-recognition-app-yp0a.onrender.com/health

The frontend is hosted on Vercel and proxies `/api/*` requests to the Flask API on Render. The hosted app supports photo uploads and browser-camera recognition over HTTPS. The free Render service may sleep when idle, so the first request can take a little longer.

## Run it (Windows)
Double-click `run_windows.bat`, or in a terminal:

    python -m venv .venv
    .venv\Scripts\activate
    pip install -r requirements.txt
    python app.py

Open **http://127.0.0.1:5000**. First start trains the model (~5 s) — nothing else to download.
Use `http://127.0.0.1:5000` (not your LAN IP) so the browser allows the camera.

## Pages
- **Recognize** – upload/drop a photo or use the live camera. Several faces per image are supported.
- **People** – rename demo subjects, enroll yourself (photos or an 8-photo camera burst, consent required), delete anyone.
- **Activity** – recognition log in SQLite, 7-day chart, CSV export, clear.
- **Model** – held-out accuracy, confusion matrix, calibrated "unknown" threshold, retrain button.

Try the images in `seed_data/yale/test/` first (e.g. `subject01.gif`).

## Command line
    python train_evaluate.py      # train + print accuracy / confusion matrix

## Deploy
Set `ADMIN_TOKEN` (protects People / Activity / retrain) and keep `APP_DATA_DIR` on a persistent disk.

    docker build -t viewfinder . && docker run -p 8000:8000 -e ADMIN_TOKEN=choose-a-secret -v vf-data:/app/instance viewfinder

Render / Railway / Fly: use the Dockerfile; mount a volume at `/app/instance`.
Camera access in the browser requires **https** on a deployed site (hosts provide it automatically).
Run a single worker (the Dockerfile does) because the model lives in memory.

## What was fixed vs. the original
| Problem | Fix |
|---|---|
| Model trained on whole photos but queried with face crops → mismatched features | Same pipeline for training and prediction: detect → crop → 128×128 → CLAHE |
| `lbph_classifier.yml` was 872 MB (radius 4, 14 neighbours, 9×9 grid) | Standard LBPH (1, 8, 8×8): ~16 MB |
| App crashed without the model file | Trains automatically on first run, retrains when people change |
| "Unknown" threshold hard-coded to 80 | Calibrated from data (see Model page) |
| Only the largest face; labels shown as "Subject N" | All faces, names stored in SQLite, rename/enroll/delete |
| `cv2.imshow` in the training script | Saves an image instead (works headless) |
| Phone photos rotated | EXIF orientation handled |
| Dlib weights (211 MB) unused | Removed – not needed |

## Honest limits
LBPH is a 2000s-era method: it works on the clean Yale images (~87 % on the hard held-out set) but is sensitive to pose, lighting and
glasses, and it is **not** safe for security/authentication use. Unknown-person detection is calibrated on only 3 held-out subjects.

## Troubleshooting
- `module 'cv2' has no attribute 'face'` → you have the wrong OpenCV package. In a clean venv run
  `pip uninstall -y opencv-python opencv-contrib-python` then `pip install -r requirements.txt`.
- Camera does nothing → open the app at `http://127.0.0.1:5000` (or `localhost`), and allow camera access.
- Reset everything → stop the app and delete the `instance` folder.
