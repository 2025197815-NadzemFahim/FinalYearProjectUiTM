"""End-to-end API test. Run from the repo root:
    python -m backend.tests.test_api            (uses MODEL_SUFFIX, default _dev900)
"""
import os
import typing

import pandas as pd

os.environ.setdefault("MODEL_SUFFIX", "_dev900")

from fastapi.testclient import TestClient  # noqa: E402

from backend.app import schemas  # noqa: E402
from backend.app.conversion import quick_to_nhanes  # noqa: E402
from backend.app.main import MODELS, app  # noqa: E402
from ml import config, prediabetes_data  # noqa: E402
from ml.data import prepare_features  # noqa: E402

QUICK = dict(age=52, sex="male", weight_kg=88, height_cm=170, high_blood_pressure=True,
             high_cholesterol=True, cholesterol_checked_last_5_years=True,
             smoked_100_cigarettes=True, physically_active_last_30_days=False,
             eats_fruit_daily=False, eats_vegetables_daily=True, alcohol_drinks_per_week=3,
             has_health_coverage=True, skipped_doctor_due_to_cost=False, general_health=4,
             poor_mental_health_days=5, poor_physical_health_days=10, difficulty_walking=False,
             education_level=4, income_level=5)
HEART = dict(age=58, sex="male", chest_pain_type="asymptomatic", resting_bp=150, cholesterol=260,
             fasting_blood_sugar_over_120=True, resting_ecg="lv hypertrophy", max_heart_rate=120,
             exercise_induced_angina=True, st_depression=2.3)
# The heart check without a stress test: HEART minus the 3 stress-test readings
HEART_REDUCED = {k: v for k, v in HEART.items()
                 if k not in ("max_heart_rate", "exercise_induced_angina", "st_depression")}
STROKE = dict(age=67, sex="female", hypertension=True, heart_disease=False, ever_married=True,
              work_type="Private", residence_type="Urban", avg_glucose_level=180, bmi=31,
              smoking_status="formerly smoked")
DIABETES = dict(age=55, sex="female", hypertension=True, heart_disease=False,
                smoking_history="former", bmi=32, hba1c_level=6.8, blood_glucose_level=180)


def check_categories_match_models():
    """Every allowed API value must be a category the model saw in training.
    (The encoder silently ignores unseen values, so a typo would go unnoticed.)"""
    # For each deep-check model: dataset column -> the API field that fills it
    api_field = {"heart": {"cp": "chest_pain_type", "restecg": "resting_ecg"},
                 "heart_reduced": {"cp": "chest_pain_type", "restecg": "resting_ecg"},
                 "stroke": {"work_type": "work_type", "Residence_type": "residence_type",
                            "smoking_status": "smoking_status"},
                 "diabetes": {"smoking_history": "smoking_history"}}
    schema = {"heart": schemas.HeartInput, "heart_reduced": schemas.HeartReducedInput,
              "stroke": schemas.StrokeInput, "diabetes": schemas.DiabetesInput}
    for name, mapping in api_field.items():
        m = MODELS[f"layer2_{name}"]

        # The one-hot encoder inside the model remembers the categories seen in training
        categorical_steps = m.preprocessor_.named_transformers_["cat"]
        enc = categorical_steps.named_steps["onehot"]
        learned = {}
        for feature, categories in zip(m.categorical, enc.categories_):
            learned[feature] = set(categories)

        for feat, field in mapping.items():
            # The values the API accepts for this field (its Literal[...] list)
            field_type = schema[name].model_fields[field].annotation
            allowed = set(typing.get_args(field_type))
            assert allowed <= learned[feat], f"{name}.{field}: {allowed - learned[feat]} unseen"
    print("  OK  API enum values all match trained categories")


def check_risk_factors(answer: dict, name: str):
    """The risk factors: at most "total", each what-if lower than the risk, one note each."""
    factors = answer["risk_factors"]
    present = factors["present"]
    assert 0 < len(present) <= factors["total"], (name, factors)
    for factor in present:
        after = factor["risk_if_healthy"]
        assert after is None or after < answer["risk_percent"], (name, factor)
    assert len(answer["explanation"]) == len(present), name


def check_quick_extras(results: list):
    """Every quick result has risk factors, notes and a same-age comparison."""
    for item in results:
        check_risk_factors(item, item["disease"])
        peer = item["peer"]
        assert peer["sex"] == QUICK["sex"] and peer["age_group"] == "50-54", peer
        assert 0 <= peer["percent"] <= 100, peer
    print("  OK  /predict/quick risk factors, notes and same-age comparison")


def check_hba1c_estimate(c, results: list):
    """The diabetes result carries the HbA1c estimate: the model's own answer for the
    mapped inputs, and every value the app can send is one the model saw in training."""
    model = MODELS["prediabetes_nolab"]

    # Only the diabetes result has it
    estimate = None
    for item in results:
        if item["disease"] == "diabetes":
            estimate = item["hba1c_estimate"]
        else:
            assert "hba1c_estimate" not in item, item["disease"]

    # The same row the endpoint builds (conversion.py quick_to_nhanes)
    row = quick_to_nhanes(schemas.QuickPredictionInput(**QUICK))
    X = prepare_features(pd.DataFrame([row]), prediabetes_data.NUMERIC, prediabetes_data.CATEGORICAL)
    proba = float(model.predict_proba(X)[0, 1])
    assert estimate["risk_percent"] == round(proba * 100, 1), (estimate, proba)
    assert estimate["higher_chance"] == (proba >= model.thresholds_["stacked_ensemble"]), estimate
    assert estimate["note"], estimate

    # Every category the app can send must be one the model learned (sex, and 0/1 answers)
    categorical_steps = model.preprocessor_.named_transformers_["cat"]
    enc = categorical_steps.named_steps["onehot"]
    for feature, categories in zip(model.categorical, enc.categories_):
        if feature == "sex":
            allowed = set(typing.get_args(schemas.Sex))
        else:
            allowed = {"0", "1"}
        assert allowed <= set(categories), (feature, allowed - set(categories))
    # Every education level the API accepts (1-6) has an NHANES level
    assert set(prediabetes_data.APP_TO_NHANES_EDUCATION) == set(range(1, 7))

    # Ages over 80 are read as 80 (NHANES writes everyone older than 80 as 80)
    older = []
    for age in (80, 95):
        answer = c.post("/predict/quick", json=dict(QUICK, age=age)).json()
        for item in answer["results"]:
            if item["disease"] == "diabetes":
                older.append(item["hba1c_estimate"]["risk_percent"])
    assert older[0] == older[1], older

    if estimate["higher_chance"]:
        side = "higher chance"
    else:
        side = "lower chance"
    print(f"  OK  HbA1c estimate on the diabetes result -> {estimate['risk_percent']}% ({side})")


def check_same_risk_alone(c):
    """The heart risk from the API equals the model's risk for the readings alone."""
    answer = c.post("/predict/deep/heart", json=HEART).json()
    # The same row the endpoint builds (main.py predict_heart)
    row = {"age": 58, "sex": "Male", "cp": "asymptomatic", "trestbps": 150, "chol": 260,
           "fbs": True, "restecg": "lv hypertrophy", "thalch": 120, "exang": True, "oldpeak": 2.3}
    spec = config.LAYER2["heart"]
    X = prepare_features(pd.DataFrame([row]), spec["numeric"], spec["categorical"])
    alone = round(float(MODELS["layer2_heart"].predict_proba(X)[0, 1]) * 100, 1)
    assert answer["risk_percent"] == alone, (answer["risk_percent"], alone)
    print(f"  OK  what-if rows don't change the person's own risk ({alone}%)")


def main():
    """Call every endpoint once and check the answers."""
    with TestClient(app) as c:
        # Health: all six models are loaded (the reduced heart and prediabetes models
        # have no dev version, so they load their normal file even when MODEL_SUFFIX is set)
        h = c.get("/health").json()
        expected_models = ["layer1_general", "layer2_diabetes", "layer2_heart",
                           "layer2_heart_reduced", "layer2_stroke", "prediabetes_nolab"]
        assert h["models_loaded"] == expected_models, h
        print(f"  OK  /health -> {len(h['models_loaded'])} models")
        check_categories_match_models()

        # Quick check: works, and the diseases come back highest risk first
        r = c.post("/predict/quick", json=QUICK)
        assert r.status_code == 200, r.text
        res = r.json()["results"]
        risks = [x["risk_percent"] for x in res]
        assert risks == sorted(risks, reverse=True)
        pairs = [(x["disease"], x["risk_percent"]) for x in res]
        print("  OK  /predict/quick ->", pairs)
        check_quick_extras(res)
        check_hba1c_estimate(c, res)

        # Each deep check: works, and the risk is a percentage
        for path, body in [("heart", HEART), ("heart-reduced", HEART_REDUCED),
                           ("stroke", STROKE), ("diabetes", DIABETES)]:
            r = c.post(f"/predict/deep/{path}", json=body)
            assert r.status_code == 200, r.text
            j = r.json()
            assert 0 <= j["risk_percent"] <= 100
            check_risk_factors(j, path)
            print(f"  OK  /predict/deep/{path} -> {j['risk_percent']}% | {len(j['explanation'])} note(s)"
                  f" | {len(j['risk_factors']['present'])} of {j['risk_factors']['total']} risk factors")

        # The what-if rows are sent with the person's row, so check that row 0 still
        # gives exactly the risk the person's readings alone give
        check_same_risk_alone(c)

        # An impossible age is refused before it reaches the model
        bad = dict(QUICK, age=10)
        r = c.post("/predict/quick", json=bad)
        assert r.status_code == 422
        print("  OK  invalid input (age=10) rejected with 422")
    print("All API checks passed.")


if __name__ == "__main__":
    main()
