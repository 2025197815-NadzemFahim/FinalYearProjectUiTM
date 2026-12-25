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

from backend.app import db, explain, peers
from backend.app.auth import optional_uid, required_uid
from backend.app.conversion import quick_to_brfss, quick_to_nhanes
from backend.app.risk_factors import (DEEP_RISK_FACTORS, QUICK_RISK_FACTORS, diabetes_factors,
                                      heart_factors, quick_factors, stroke_factors)
from backend.app.schemas import (DiabetesInput, HeartInput, HeartReducedInput,
                                 QuickPredictionInput, StrokeInput)
from ml import config, prediabetes_data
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
# Semester break (2026-12-24) approved a smaller Model 1 (ml/train_general_small.py):
#   layer1_general        one tuned ensemble per disease (ml/general_model.py), 100 MB
#                         instead of 570 MB. The older ml/models/layer1_general.joblib is
#                         kept, so switching back is a one-line change here.
# Semester break (2026-12-25) added a no-lab prediabetes model (ml/prediabetes_model.py):
#   prediabetes_nolab     the chance that HbA1c is 5.7% or above, from 9 quick-check
#                         answers (NHANES 2015-2020). Shown with the quick diabetes result;
#                         if the file is missing the quick check still works without it.
MODEL_FILES = {
    "layer1_general": "layer1_general_small.joblib",
    "layer2_heart": "layer2_heart.joblib",
    "layer2_heart_reduced": ("registry/layer2_heart_reduced_stack-xgb-rf-knn-lgbm"
                             "_uci-v1_f1-0.817_20261119-2232.joblib"),
    "layer2_stroke": ("registry/layer2_stroke_full_stack-xgb-rf-knn-lgbm"
                      "_kaggle-v1_f1-0.263_20261125-2025.joblib"),
    "layer2_diabetes": "layer2_diabetes.joblib",
    "prediabetes_nolab": "prediabetes_nolab.joblib",
}

# The note sent with the HbA1c estimate, one for each side of the model's cut-off
HBA1C_HIGHER = ("Your answers suggest a higher chance that your HbA1c (average blood sugar) "
                "is 5.7% or above, where the prediabetes range starts. Only a blood test can "
                "confirm it, so consider asking for an HbA1c test.")
HBA1C_LOWER = ("Your answers suggest a lower chance that your HbA1c (average blood sugar) "
               "is 5.7% or above. This is an estimate from your answers, not a blood test.")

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
def _hba1c_estimate(body: QuickPredictionInput) -> dict | None:
    """The chance that the person's HbA1c is 5.7% or above (the prediabetes range or
    higher), from the quick-check answers alone. None when the model isn't loaded,
    so the quick check keeps working without it."""
    if "prediabetes_nolab" not in MODELS:
        return None
    model = MODELS["prediabetes_nolab"]

    # App answers -> the model's 9 NHANES inputs (conversion.py)
    row = quick_to_nhanes(body)
    frame = pd.DataFrame([row])
    X = prepare_features(frame, prediabetes_data.NUMERIC, prediabetes_data.CATEGORICAL)

    # Probability of class 1 (HbA1c 5.7% or above)
    proba = float(model.predict_proba(X)[0, 1])

    # The model's own cut-off (best F1 in training, 0.32): at or above it = higher chance
    cutoff = model.thresholds_["stacked_ensemble"]
    higher = bool(proba >= cutoff)          # bool(): a plain True/False for the JSON answer
    if higher:
        note = HBA1C_HIGHER
    else:
        note = HBA1C_LOWER
    return {"risk_percent": round(proba * 100, 1), "higher_chance": higher, "note": note}


@app.post("/predict/quick")
def predict_quick(body: QuickPredictionInput):
    """General screening across all three diseases (FR-06).

    The result is not stored (report section 3.5.1). Diseases are returned
    sorted from highest to lowest risk (report section 1.6). The diabetes result
    also carries an HbA1c estimate from the no-lab prediabetes model.
    """
    # App answers -> the 19 BRFSS columns
    brfss_row = quick_to_brfss(body)

    # Each disease's risk factors (risk_factors.py)
    factors = {}
    for target in config.BRFSS_TARGETS:
        disease = LAYER1_NAMES[target]
        factors[disease] = quick_factors(body, disease)

    # The factors that can change, once each (e.g. smoking counts for all three diseases
    # but needs only one what-if row)
    changeable = {}
    for disease_factors in factors.values():
        for factor in disease_factors:
            if factor.change:
                changeable[factor.id] = factor
    # Row 0 = the person's answers; row i = the same answers with factor i made healthy
    rows = explain.what_if_rows(brfss_row, list(changeable.values()))
    row_of = {factor_id: i + 1 for i, factor_id in enumerate(changeable)}
    frame = pd.DataFrame(rows)
    X = prepare_features(frame, config.BRFSS_FEATURES, [])

    # Model 1 is one multi-output model: a single call returns one
    # probability array per disease, in the order of config.BRFSS_TARGETS
    model = _model("layer1_general")
    outputs = model.predict_proba(X)

    # The HbA1c estimate (a second model), added to the diabetes result below
    hba1c = _hba1c_estimate(body)

    results = []
    for target, target_proba in zip(config.BRFSS_TARGETS, outputs):
        disease = LAYER1_NAMES[target]
        # The probability of each class for row 0 (the person's own answers)
        proba = target_proba[0]

        # Diabetes_012 is 3-class (0 none, 1 prediabetes, 2 diabetes):
        # risk = probability of anything other than "none"
        risks = [round(float(1 - p[0]) * 100, 1) for p in target_proba]  # every row, in %
        risk = risks[0]
        item = {"disease": disease, "risk_percent": risk}
        if target == "Diabetes_012":
            prediabetes = round(float(proba[1]) * 100, 1)
            diabetes = round(float(proba[2]) * 100, 1)
            item["breakdown"] = {"prediabetes": prediabetes, "diabetes": diabetes}
            item["hba1c_estimate"] = hba1c

        # What-if: this disease's risk with each of its changeable factors made healthy
        disease_factors = factors[disease]
        risks_if_healthy = [risks[row_of[f.id]] for f in disease_factors if f.change]
        present, notes = explain.explain(disease_factors, risk, risks_if_healthy)
        item["risk_factors"] = {"total": len(QUICK_RISK_FACTORS[disease]), "present": present}
        item["explanation"] = notes

        # How common the disease is among people of the same sex and age group
        item["peer"] = peers.peer_rate(disease, body.sex, body.age)
        results.append(item)

    # Highest risk first
    results.sort(key=lambda r: r["risk_percent"], reverse=True)
    return {"results": results, "disclaimer": DISCLAIMER}


# ------------------------------------------------------------ Layer 2
def _deep(name: str, row: dict, factors: list, body, uid: str | None, role: str = "full"):
    """Shared by the deep checks: predict, explain, and save for signed-in users.

    factors = the person's risk factors (risk_factors.py). role "full" uses all the
    disease's readings (model layer2_<name>); another role uses fewer readings
    (e.g. heart "reduced" -> model layer2_heart_reduced)."""
    # The readings and the model of this role
    if role == "full":
        spec = config.LAYER2[name]
        model_key = f"layer2_{name}"
        factor_list = name
    else:
        spec = config.LAYER2_ROLES[name][role]
        model_key = f"layer2_{name}_{role}"
        factor_list = f"{name}_{role}"

    # Row 0 = the person's readings; then one what-if row per factor that can change
    rows = explain.what_if_rows(row, factors)
    frame = pd.DataFrame(rows)
    X = prepare_features(frame, spec["numeric"], spec["categorical"])

    # Probability of class 1 ("has the disease") for every row, as a percentage
    model = _model(model_key)
    proba = model.predict_proba(X)
    risks = [round(float(p) * 100, 1) for p in proba[:, 1]]
    risk = risks[0]

    # Notes with the what-if results, the biggest effect first (explain.py)
    present, notes = explain.explain(factors, risk, risks[1:])

    # No risk factors: say so, instead of sending an empty list
    if not notes:
        explanation = ["No individual input is outside its usual range."]
    else:
        explanation = notes

    out = {"disease": name, "risk_percent": risk, "explanation": explanation,
           "disclaimer": DISCLAIMER, "result_id": None,
           "risk_factors": {"total": len(DEEP_RISK_FACTORS[factor_list]), "present": present}}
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

    # The risk factors this person has, with plain-language notes (risk_factors.py)
    factors = heart_factors(b, with_stress_test=True)
    return _deep("heart", row, factors, b, uid)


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

    # The risk factors this person has, without the stress-test ones (risk_factors.py)
    factors = heart_factors(b, with_stress_test=False)
    return _deep("heart", row, factors, b, uid, role="reduced")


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

    # The risk factors this person has, with plain-language notes (risk_factors.py)
    factors = stroke_factors(b)
    return _deep("stroke", row, factors, b, uid)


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

    # The risk factors this person has, with plain-language notes (risk_factors.py)
    factors = diabetes_factors(b)
    return _deep("diabetes", row, factors, b, uid)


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
