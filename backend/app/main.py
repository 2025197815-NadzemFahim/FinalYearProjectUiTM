"""FastAPI backend: loads the trained models and serves predictions.

Run from the repo root with the venv active:
    uvicorn backend.app.main:app --reload
Then open http://127.0.0.1:8000/docs to try every endpoint in the browser.

Set MODEL_SUFFIX to load dev models, e.g. MODEL_SUFFIX=_dev900 (a model without a
dev version loads its normal file from MODEL_FILES).
Database: see docs/DATABASE.md (set FIRESTORE_EMULATOR_HOST to use the emulator).
"""
import os
from contextlib import asynccontextmanager
from typing import Literal

import joblib
import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from backend.app import db
from backend.app.auth import optional_uid, required_uid
from backend.app.conversion import quick_to_brfss
from backend.app.schemas import (DiabetesInput, HeartInput, HeartReducedInput,
                                 QuickPredictionInput, StrokeInput)
from ml import config
from ml.data import prepare_features

SUFFIX = os.getenv("MODEL_SUFFIX", "")
# App-facing disease name for each Model 1 output, in the order the model was trained
LAYER1_NAMES = {"Diabetes_012": "diabetes", "HeartDiseaseorAttack": "heart_disease", "Stroke": "stroke"}
DISCLAIMER = ("This is a screening estimate, not a medical diagnosis. "
              "Please consult a healthcare professional.")
MODELS: dict = {}

# Which file each model is loaded from, inside ml/models/.
# Checkpoint 4 (2026-11-25) approved two models from the model registry:
#   layer2_stroke         the tuned stroke model (M3: Random Forest min_samples_leaf 10,
#                         SMOTE-Tomek off). The older ml/models/layer2_stroke.joblib is
#                         kept, so switching back is a one-line change here.
#   layer2_heart_reduced  the heart model without the 3 stress-test readings (H1)
MODEL_FILES = {
    "layer1_general": "layer1_general.joblib",
    "layer2_heart": "layer2_heart.joblib",
    "layer2_heart_reduced": ("registry/layer2_heart_reduced_stack-xgb-rf-knn-lgbm"
                             "_uci-v1_f1-0.817_20261119-2232.joblib"),
    "layer2_stroke": ("registry/layer2_stroke_full_stack-xgb-rf-knn-lgbm"
                      "_kaggle-v1_f1-0.263_20261125-2025.joblib"),
    "layer2_diabetes": "layer2_diabetes.joblib",
}

# Note: endpoints and request bodies are described with # comments. A docstring
# would also appear as text on the /docs page (predict_quick's docstring does).


def model_path(name: str):
    """The file a model is loaded from: its MODEL_FILES entry, or its small dev
    version (e.g. layer2_heart_dev900.joblib) when MODEL_SUFFIX is set and one exists."""
    if SUFFIX:
        dev = config.MODELS / f"{name}{SUFFIX}.joblib"
        if dev.exists():
            return dev
    return config.MODELS / MODEL_FILES[name]


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs when the server starts (before `yield`) and when it stops (after `yield`)."""
    # Load every model once at startup, not on every request
    for name in MODEL_FILES:
        path = model_path(name)
        # A model that isn't trained yet is skipped (its endpoint then answers 503)
        if path.exists():
            MODELS[name] = joblib.load(path)
            print(f"  {name:22s} <- {path.relative_to(config.MODELS)}")
    print(f"Loaded models: {sorted(MODELS)}")
    db.init_db()
    yield
    # Server is stopping: let go of the models
    MODELS.clear()


app = FastAPI(title="Chronic Disease Early Prediction API", lifespan=lifespan)


def _extra_origins() -> list[str]:
    """The web addresses listed in CORS_ORIGINS ("a,b,c"), spaces and blanks removed."""
    setting = os.getenv("CORS_ORIGINS", "")
    origins = []
    for origin in setting.split(","):
        cleaned = origin.strip()
        if cleaned:
            origins.append(cleaned)
    return origins


# CORS: a browser only lets a web page (the Flutter app in Chrome, served from
# e.g. http://localhost:5050) call this API (http://127.0.0.1:8000) if the API
# allows that page's address. The Android/iOS app is not a web page and is not
# affected. Allowed: any localhost / 127.0.0.1 port (development), plus any
# addresses listed in CORS_ORIGINS, comma separated, for a hosted web version.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_origins=_extra_origins(),
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)


def _model(name: str):
    """The loaded model with this name; 503 if it hasn't been trained yet."""
    if name not in MODELS:
        raise HTTPException(503, f"Model '{name}' is not trained yet.")
    return MODELS[name]


# Is the server up, which models are loaded, is the database connected?
@app.get("/health")
def health():
    return {
        "status": "ok",
        "models_loaded": sorted(MODELS),
        "database": db.enabled(),
    }


# ------------------------------------------------------------ Layer 1
@app.post("/predict/quick")
def predict_quick(body: QuickPredictionInput):
    """General screening across all three diseases (FR-06).

    The result is not stored (report section 3.5.1). Diseases are returned
    sorted from highest to lowest risk (report section 1.6).
    """
    # App answers -> the 19 BRFSS columns -> a one-row table for the model
    brfss_row = quick_to_brfss(body)
    frame = pd.DataFrame([brfss_row])
    X = prepare_features(frame, config.BRFSS_FEATURES, [])

    # Model 1 is one multi-output model: a single call returns one
    # probability array per disease, in the order of config.BRFSS_TARGETS
    model = _model("layer1_general")
    outputs = model.predict_proba(X)

    results = []
    for target, target_proba in zip(config.BRFSS_TARGETS, outputs):
        # One person was sent, so take row 0: the probability of each class
        proba = target_proba[0]

        # Diabetes_012 is 3-class (0 none, 1 prediabetes, 2 diabetes):
        # risk = probability of anything other than "none"
        risk = float(1 - proba[0])
        item = {"disease": LAYER1_NAMES[target], "risk_percent": round(risk * 100, 1)}
        if target == "Diabetes_012":
            prediabetes = round(float(proba[1]) * 100, 1)
            diabetes = round(float(proba[2]) * 100, 1)
            item["breakdown"] = {"prediabetes": prediabetes, "diabetes": diabetes}
        results.append(item)

    # Highest risk first
    results.sort(key=lambda r: r["risk_percent"], reverse=True)
    return {"results": results, "disclaimer": DISCLAIMER}


# ------------------------------------------------------------ Layer 2
def _deep(name: str, row: dict, notes: list, body, uid: str | None, role: str = "full"):
    """Shared by the deep checks: predict, explain, and save for signed-in users.

    role "full" uses all the disease's readings (model layer2_<name>); another role
    uses fewer readings (e.g. heart "reduced" -> model layer2_heart_reduced)."""
    # The readings and the model of this role
    if role == "full":
        spec = config.LAYER2[name]
        model_key = f"layer2_{name}"
    else:
        spec = config.LAYER2_ROLES[name][role]
        model_key = f"layer2_{name}_{role}"
    frame = pd.DataFrame([row])
    X = prepare_features(frame, spec["numeric"], spec["categorical"])

    # Probability of class 1 ("has the disease") for our one row, as a percentage
    model = _model(model_key)
    proba = model.predict_proba(X)
    risk_fraction = float(proba[0, 1])
    risk = round(risk_fraction * 100, 1)

    # No warning notes: say so, instead of sending an empty list
    if not notes:
        explanation = ["No individual input is outside its usual range."]
    else:
        explanation = notes

    out = {"disease": name, "risk_percent": risk, "explanation": explanation,
           "disclaimer": DISCLAIMER, "result_id": None}
    # Signed-in users get the result saved to their history (report 3.5.1:
    # deep-check results are persisted; quick predictions are not)
    if uid is not None:
        inputs = body.model_dump()
        # The exact model file that produced this risk (traceability, docs/DATABASE.md)
        model_name = model_path(model_key).stem
        out["result_id"] = db.save_deep_check(uid, name, inputs, risk, explanation, model_name)
    return out


# Heart deep check: app field names -> the column names of the heart dataset
@app.post("/predict/deep/heart")
def predict_heart(b: HeartInput, uid: str | None = Depends(optional_uid)):
    row = {
        "age": b.age,
        "sex": b.sex.capitalize(),                 # "Male" / "Female", as in the dataset
        "cp": b.chest_pain_type,                   # chest pain type
        "trestbps": b.resting_bp,                  # resting blood pressure
        "chol": b.cholesterol,
        "fbs": b.fasting_blood_sugar_over_120,     # fasting blood sugar > 120 mg/dL
        "restecg": b.resting_ecg,                  # resting ECG result
        "thalch": b.max_heart_rate,                # maximum heart rate reached
        "exang": b.exercise_induced_angina,        # chest pain during exercise
        "oldpeak": b.st_depression,                # ST depression
    }

    # Plain-language notes for readings outside their usual range
    notes = []
    if b.resting_bp >= 140:
        notes.append("Resting blood pressure is in the hypertensive range (>= 140 mmHg).")
    if b.cholesterol >= 240:
        notes.append("Total cholesterol is high (>= 240 mg/dL).")
    if b.exercise_induced_angina:
        notes.append("Chest pain during exercise is a recognised warning sign.")
    if b.st_depression >= 2:
        notes.append("ST depression of 2 or more is associated with higher risk.")
    return _deep("heart", row, notes, b, uid)


# Heart deep check WITHOUT an exercise stress test (reduced model, H1, approved at
# Checkpoint 4 on 2026-11-25): the 7 readings that need no hospital stress test.
# A separate path, so the full heart check above is unchanged.
@app.post("/predict/deep/heart-reduced")
def predict_heart_reduced(b: HeartReducedInput, uid: str | None = Depends(optional_uid)):
    row = {
        "age": b.age,
        "sex": b.sex.capitalize(),                 # "Male" / "Female", as in the dataset
        "cp": b.chest_pain_type,                   # chest pain type
        "trestbps": b.resting_bp,                  # resting blood pressure
        "chol": b.cholesterol,
        "fbs": b.fasting_blood_sugar_over_120,     # fasting blood sugar > 120 mg/dL
        "restecg": b.resting_ecg,                  # resting ECG result
    }

    # Plain-language notes for readings outside their usual range
    notes = []
    if b.resting_bp >= 140:
        notes.append("Resting blood pressure is in the hypertensive range (>= 140 mmHg).")
    if b.cholesterol >= 240:
        notes.append("Total cholesterol is high (>= 240 mg/dL).")
    return _deep("heart", row, notes, b, uid, role="reduced")


# Stroke deep check: app field names -> the column names of the stroke dataset
@app.post("/predict/deep/stroke")
def predict_stroke(b: StrokeInput, uid: str | None = Depends(optional_uid)):
    row = {
        "gender": b.sex.capitalize(),
        "age": b.age,
        "hypertension": b.hypertension,
        "heart_disease": b.heart_disease,
        "ever_married": "Yes" if b.ever_married else "No",
        "work_type": b.work_type,
        "Residence_type": b.residence_type,
        "avg_glucose_level": b.avg_glucose_level,
        "bmi": b.bmi,
        "smoking_status": b.smoking_status,
    }

    # Plain-language notes for readings outside their usual range
    notes = []
    if b.hypertension:
        notes.append("Hypertension is the strongest modifiable stroke risk factor.")
    if b.avg_glucose_level >= 140:
        notes.append("Average glucose level is elevated (>= 140 mg/dL).")
    if b.bmi >= 30:
        notes.append("BMI is in the obese range (>= 30).")
    if b.smoking_status == "smokes":
        notes.append("Current smoking increases stroke risk.")
    return _deep("stroke", row, notes, b, uid)


# Diabetes deep check: app field names -> the column names of the diabetes dataset
@app.post("/predict/deep/diabetes")
def predict_diabetes(b: DiabetesInput, uid: str | None = Depends(optional_uid)):
    row = {
        "gender": b.sex.capitalize(),
        "age": b.age,
        "hypertension": b.hypertension,
        "heart_disease": b.heart_disease,
        "smoking_history": b.smoking_history,
        "bmi": b.bmi,
        "HbA1c_level": b.hba1c_level,
        "blood_glucose_level": b.blood_glucose_level,
    }

    # Plain-language notes for readings outside their usual range
    notes = []
    if b.hba1c_level >= 6.5:
        notes.append("HbA1c is in the diabetic range (>= 6.5%).")
    elif b.hba1c_level >= 5.7:
        notes.append("HbA1c is in the prediabetic range (5.7-6.4%).")
    if b.blood_glucose_level >= 200:
        notes.append("Blood glucose is very high (>= 200 mg/dL).")
    if b.bmi >= 30:
        notes.append("BMI is in the obese range (>= 30).")
    return _deep("diabetes", row, notes, b, uid)


# ------------------------------------------------------------ History (FR-10)
# The Flutter app can also read history straight from Firestore (the security
# rules allow users to read their own results). These endpoints do the same
# through the API - handy for testing in /docs.

# The signed-in user's saved deep checks, newest first (optionally one disease)
@app.get("/history")
def history(uid: str = Depends(required_uid),
            disease: Literal["heart", "stroke", "diabetes"] | None = None,
            limit: int = Query(50, ge=1, le=200)):
    results = db.list_deep_checks(uid, disease, limit)
    return {"results": results}


# One saved result; 404 if it doesn't exist or belongs to someone else
@app.get("/history/{result_id}")
def history_item(result_id: str, uid: str = Depends(required_uid)):
    item = db.get_deep_check(uid, result_id)
    if item is None:
        raise HTTPException(404, "Result not found.")
    return item
