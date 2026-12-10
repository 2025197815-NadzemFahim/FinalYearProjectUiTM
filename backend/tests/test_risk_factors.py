"""Tests for the risk factors, the what-if explanations and the same-age comparison.
No models are needed. Run from the repo root:
    python -m backend.tests.test_risk_factors
"""
from backend.app import explain, peers
from backend.app.risk_factors import (DEEP_RISK_FACTORS, QUICK_RISK_FACTORS, Factor,
                                      diabetes_factors, heart_factors, quick_factors,
                                      stroke_factors)
from backend.app.schemas import (DiabetesInput, HeartInput, HeartReducedInput,
                                 QuickPredictionInput, StrokeInput)
from backend.tests.test_api import DIABETES, HEART, HEART_REDUCED, QUICK, STROKE

# A healthy 25-year-old: no risk factor for any disease
HEALTHY_QUICK = dict(QUICK, age=25, weight_kg=60, height_cm=170, high_blood_pressure=False,
                     high_cholesterol=False, smoked_100_cigarettes=False,
                     physically_active_last_30_days=True, eats_fruit_daily=True,
                     eats_vegetables_daily=True, alcohol_drinks_per_week=0)


def ids(factors) -> list[str]:
    """The ids of a list of factors, in order."""
    return [f.id for f in factors]


def check_quick():
    """The quick-check factors of the test person and of a healthy person."""
    q = QuickPredictionInput(**QUICK)
    # QUICK: 52-year-old man, BMI 30.4, high BP and cholesterol, smoked, not active, no daily
    # fruit. Age counts for diabetes and heart disease (45+) but not yet for stroke (55+).
    others = ["high_bp", "high_chol", "bmi", "smoking", "inactive", "diet"]
    expected = {"diabetes": ["age"] + others, "heart_disease": ["age"] + others,
                "stroke": others}
    for disease in QUICK_RISK_FACTORS:
        found = quick_factors(q, disease)
        assert ids(found) == expected[disease], (disease, ids(found))

    # Heavy drinking counts for heart disease and stroke, not for diabetes
    drinker = QuickPredictionInput(**dict(QUICK, alcohol_drinks_per_week=20))
    assert "alcohol" in ids(quick_factors(drinker, "stroke"))
    assert "alcohol" not in ids(quick_factors(drinker, "diabetes"))

    healthy = QuickPredictionInput(**HEALTHY_QUICK)
    for disease in QUICK_RISK_FACTORS:
        assert quick_factors(healthy, disease) == [], disease
    print("  OK  quick-check risk factors")


def check_age_limits():
    """Age counts from 45 for diabetes, 45/55 (men/women) for heart disease, 55 for stroke."""
    cases = [("diabetes", "female", 44, False), ("diabetes", "female", 45, True),
             ("heart_disease", "male", 45, True), ("heart_disease", "female", 54, False),
             ("heart_disease", "female", 55, True), ("stroke", "male", 54, False),
             ("stroke", "male", 55, True)]
    for disease, sex, age, counted in cases:
        q = QuickPredictionInput(**dict(HEALTHY_QUICK, age=age, sex=sex))
        found = "age" in ids(quick_factors(q, disease))
        assert found == counted, (disease, sex, age)
    print("  OK  age limits")


def check_cut_offs():
    """The guideline cut-offs: BMI 23 / 27.5, HbA1c 5.7 / 6.5, BP 140, glucose 140."""
    # BMI (Asian adults)
    for bmi, expected in [(22.9, None), (23.0, "overweight"), (27.4, "overweight"),
                          (27.5, "obese")]:
        d = DiabetesInput(**dict(DIABETES, bmi=bmi, hba1c_level=5.0, blood_glucose_level=90,
                                 hypertension=False, age=30))
        found = diabetes_factors(d)
        if expected is None:
            assert "bmi" not in ids(found), bmi
        else:
            note = found[ids(found).index("bmi")].note
            assert expected in note, (bmi, note)

    # HbA1c
    for hba1c, expected in [(5.6, None), (5.7, "prediabetes"), (6.4, "prediabetes"),
                            (6.5, "diabetes range")]:
        d = DiabetesInput(**dict(DIABETES, hba1c_level=hba1c))
        found = diabetes_factors(d)
        if expected is None:
            assert "hba1c" not in ids(found), hba1c
        else:
            note = found[ids(found).index("hba1c")].note
            assert expected in note, (hba1c, note)

    # Blood pressure and cholesterol (heart)
    h = HeartReducedInput(**dict(HEART_REDUCED, resting_bp=139, cholesterol=239))
    assert "high_bp" not in ids(heart_factors(h, with_stress_test=False))
    assert "high_chol" not in ids(heart_factors(h, with_stress_test=False))
    h = HeartReducedInput(**dict(HEART_REDUCED, resting_bp=140, cholesterol=240))
    assert {"high_bp", "high_chol"} <= set(ids(heart_factors(h, with_stress_test=False)))

    # Glucose (stroke)
    s = StrokeInput(**dict(STROKE, avg_glucose_level=139))
    assert "glucose" not in ids(stroke_factors(s))
    s = StrokeInput(**dict(STROKE, avg_glucose_level=140))
    assert "glucose" in ids(stroke_factors(s))
    print("  OK  guideline cut-offs")


def check_deep():
    """Every deep-check factor is in its check's list (the "N" in "3 of N")."""
    heart = heart_factors(HeartInput(**HEART), with_stress_test=True)
    reduced = heart_factors(HeartReducedInput(**HEART_REDUCED), with_stress_test=False)
    stroke = stroke_factors(StrokeInput(**STROKE))
    diabetes = diabetes_factors(DiabetesInput(**DIABETES))
    for name, found in [("heart", heart), ("heart_reduced", reduced), ("stroke", stroke),
                        ("diabetes", diabetes)]:
        assert set(ids(found)) <= set(DEEP_RISK_FACTORS[name]), (name, ids(found))
        assert len(set(ids(found))) == len(found), f"{name}: an id appears twice"

    # HEART: 58-year-old man, BP 150, cholesterol 260, fasting sugar high, LVH,
    # max heart rate 120 (expected 85% x 162 = 138), chest pain in the test, ST 2.3 mm
    assert ids(heart) == DEEP_RISK_FACTORS["heart"], ids(heart)
    # Without a stress test, the 3 stress-test factors are gone
    assert ids(reduced) == ["age", "high_bp", "high_chol", "high_sugar", "ecg"], ids(reduced)
    print("  OK  deep-check risk factors")


def check_what_if():
    """what_if_rows changes one factor per row; explain orders by effect."""
    row = {"a": 1, "b": 1, "c": 1}
    factors = [Factor("age", "Age 60", "age note"),
               Factor("x", "X", "x note", change={"a": 0}, if_healthy="Without X"),
               Factor("y", "Y", "y note", change={"b": 0, "c": 0}, if_healthy="Without Y"),
               Factor("z", "Z", "z note", change={"c": 5}, if_healthy="Without Z")]
    rows = explain.what_if_rows(row, factors)
    assert rows == [row, {"a": 0, "b": 1, "c": 1}, {"a": 1, "b": 0, "c": 0},
                    {"a": 1, "b": 1, "c": 5}], rows
    assert row == {"a": 1, "b": 1, "c": 1}, "the person's own row must not change"

    # Risk 40%: X -> 35 (drop 5), Y -> 20 (drop 20), Z -> 45 (would go UP: no what-if)
    present, notes = explain.explain(factors, 40.0, [35.0, 20.0, 45.0])
    assert [p["id"] for p in present] == ["y", "x", "age", "z"], present
    assert [p["risk_if_healthy"] for p in present] == [20.0, 35.0, None, None]
    assert notes[0] == "y note Without Y, the model's estimate would be 20% instead of 40%."
    assert notes[2] == "age note" and notes[3] == "z note"

    # A healthy value that brings the estimate to 0.0% is shown as "less than 0.1%"
    present, notes = explain.explain(factors[1:2], 100.0, [0.0])
    assert notes[0].endswith("would be less than 0.1% instead of 100%."), notes[0]
    print("  OK  what-if rows and ordering")


def check_peers():
    """The same-age comparison reads the right group."""
    young_woman = peers.peer_rate("stroke", "female", 22)
    assert young_woman["age_group"] == "18-24", young_woman
    older_man = peers.peer_rate("diabetes", "male", 52)
    assert older_man["age_group"] == "50-54", older_man
    oldest = peers.peer_rate("heart_disease", "female", 95)
    assert oldest["age_group"] == "80 and over", oldest
    # Every group has all three diseases as a % between 0 and 100
    for group in peers.PEER_RATES["groups"].values():
        for disease in QUICK_RISK_FACTORS:
            assert 0 <= group[disease] <= 100, group
    print("  OK  same-age comparison")


def main():
    """Run every check."""
    check_quick()
    check_age_limits()
    check_cut_offs()
    check_deep()
    check_what_if()
    check_peers()
    print("All risk-factor checks passed.")


if __name__ == "__main__":
    main()
