"""Command-line training + evaluation (replaces the old lbph_face_recognition.py).

    python train_evaluate.py

Trains the LBPH model, prints accuracy / classification report / confusion matrix on the
held-out test images and saves an annotated sample image to instance/sample_result.png
(no pop-up window, so it also works on servers).
"""
import os

import cv2
import numpy as np

import face_engine as fe

meta = fe.engine.train()
ev = meta["evaluation"]
print("=" * 60)
print("LBPH FACE RECOGNITION - RESULTS")
print("=" * 60)
print(f"Training images : {meta['train_images']}  (enrolled: {meta['enrolled_images']})")
print(f"Test images     : {ev['n_test']}")
print(f"Accuracy        : {ev['accuracy'] * 100:.2f}%")
print(f"Macro F1        : {ev['macro_f1']:.3f}")
print(f"Unknown cut-off : {meta['threshold']}   calibration: {meta['calibration']}")
print(f"Model size      : {meta['model_size_mb']} MB  ->  {fe.MODEL_PATH}")
print("\nConfusion matrix (rows=true, cols=predicted):")
print(np.array(ev["confusion"]))

test = fe.engine._seed("test")
if test:
    label, face = test[0]
    pred, dist = fe.engine.recognizer.predict(fe.normalize(face))
    img = cv2.cvtColor(cv2.resize(face, (384, 384)), cv2.COLOR_GRAY2BGR)
    for i, line in enumerate([f"Actual: Subject {label}", f"Predicted: Subject {pred}", f"Distance: {dist:.1f}"]):
        cv2.putText(img, line, (8, 26 + 26 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
    out = os.path.join(fe.DATA_DIR, "sample_result.png")
    cv2.imwrite(out, img)
    print("Annotated sample saved to", out)
