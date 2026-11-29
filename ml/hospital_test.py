"""Hospital test: does the heart model still work at a hospital it has never seen?

The UCI heart file comes from four hospitals (Cleveland, Hungary, Switzerland,
VA Long Beach). The normal 80:20 split mixes them, so the test patients come
from the same hospitals the model learned from. Here we "leave one hospital
out": train on three hospitals, test on the fourth, and repeat for each one.
This is the closest we can get to outside data: every other heart file with
the same readings that we found repeats these same 920 patients.

For a fair comparison, the same patients are also predicted by ordinary 5-fold
cross-validation with the hospitals mixed ("hospital seen"). Both ways give
exactly one prediction per patient, from a model that never saw that patient,
so the two can be compared hospital by hospital.

    python -m ml.hospital_test                  (full and reduced heart models, ~5 min)
    python -m ml.hospital_test --roles full     (only the full model)

Every model is trained exactly as in training (same settings, threshold chosen
from its own training part only).
Results: ml/reports/layer2_heart_hospital_test.json
The saved models in ml/models/ are NOT touched.
"""
import argparse
import json
import time

import numpy as np
import pandas as pd
from sklearn.metrics import f1_score, roc_auc_score
from sklearn.model_selection import StratifiedKFold

from ml import config
from ml.data import load_layer2
from ml.experiment import features, make_model

HOSPITAL_COLUMN = "dataset"   # the column of the raw heart file that names the hospital
SMALL_GROUP = 20              # fewer people than this in a class -> its scores are shaky


def load_heart_with_hospitals():
    """The cleaned heart data (X, y) plus the hospital of every patient."""
    X, y = load_layer2("heart")
    raw = pd.read_csv(config.LAYER2["heart"]["file"])

    # The heart cleaning keeps every row, so row i of X is row i of the raw file
    if len(raw) != len(X):
        raise SystemExit("the heart cleaning dropped rows: the hospitals no longer line up")
    hospital = raw[HOSPITAL_COLUMN].to_numpy()
    return X, y.to_numpy(), hospital


def predict_part(role, X_tr, y_tr, X_te):
    """Train one ensemble on the training part. For the test part, return
    P(disease), the yes/no answer at the model's own threshold, and that threshold."""
    model = make_model("heart", role, params=None)    # params=None -> config.py settings
    model.fit(X_tr, y_tr)

    p = model.predict_proba(X_te)[:, 1]
    threshold = model.thresholds_["stacked_ensemble"]
    answer = (p >= threshold).astype(int)
    return p, answer, threshold


def new_hospital_predictions(role, X, y, hospital):
    """Leave one hospital out: every patient is predicted by a model trained
    on the OTHER three hospitals only."""
    p = np.zeros(len(y))
    answer = np.zeros(len(y), dtype=int)
    thresholds = {}

    for name in np.unique(hospital):
        test = hospital == name      # True for this hospital's patients
        train = ~test                # True for everyone else
        p_test, answer_test, threshold = predict_part(role, X.loc[train], y[train], X.loc[test])
        p[test] = p_test
        answer[test] = answer_test
        thresholds[name] = round(float(threshold), 4)
        print(f"    new hospital  {name:14s} trained on {train.sum()} patients, "
              f"threshold {threshold:.3f}")
    return p, answer, thresholds


def seen_hospital_predictions(role, X, y, hospital):
    """Ordinary 5-fold cross-validation with the hospitals mixed: every patient is
    predicted by a model that saw OTHER patients from the same hospital."""
    p = np.zeros(len(y))
    answer = np.zeros(len(y), dtype=int)

    # Split on hospital + disease together (e.g. "Hungary-1"), so every fold
    # gets the same mix of hospitals and sick/healthy patients
    groups = pd.Series(hospital).astype(str) + "-" + pd.Series(y).astype(str)
    cv = StratifiedKFold(n_splits=config.CV_FOLDS, shuffle=True, random_state=config.RANDOM_STATE)

    for fold, (train, test) in enumerate(cv.split(X, groups), start=1):
        p_test, answer_test, threshold = predict_part(role, X.iloc[train], y[train], X.iloc[test])
        p[test] = p_test
        answer[test] = answer_test
        print(f"    hospital seen fold {fold}: threshold {threshold:.3f}")
    return p, answer


def pct(part, whole):
    """part as a % of whole, 1 decimal (None when whole is 0)."""
    return round(100 * float(part) / float(whole), 1) if whole else None


def scores(y, p, answer) -> dict:
    """The scores of one group of patients, in plain terms."""
    sick = y == 1
    healthy = y == 0
    caught = int((answer[sick] == 1).sum())            # sick and told "likely"
    false_alarms = int((answer[healthy] == 1).sum())   # healthy but told "likely"
    flagged = int(answer.sum())                        # everyone told "likely"

    out = {
        "patients": int(len(y)),
        "with_disease": int(sick.sum()),
        "without_disease": int(healthy.sum()),
        "caught": caught,
        "caught_pct": pct(caught, sick.sum()),                      # = recall
        "false_alarms": false_alarms,
        "false_alarm_pct": pct(false_alarms, healthy.sum()),
        "right_when_flagged_pct": pct(caught, flagged),              # = precision
        "f1": round(float(f1_score(y, answer, zero_division=0)), 4),
        "brier": round(float(np.mean((p - y) ** 2)), 4),            # error of the %; lower is better
    }

    # The ranking score (ROC-AUC) needs both sick and healthy patients
    if sick.any() and healthy.any():
        out["roc_auc"] = round(float(roc_auc_score(y, p)), 4)
    else:
        out["roc_auc"] = None

    # Mark groups with very few sick or healthy patients: their scores can swing a lot
    out["shaky"] = bool(min(sick.sum(), healthy.sum()) < SMALL_GROUP)
    return out


def print_table(role, n_readings, report):
    """One line per hospital: hospital seen -> new hospital, for the main scores."""
    print(f"\n== heart {role} model ({n_readings} readings): hospital seen -> new hospital")
    print(f"   {'hospital':14s} {'patients':>8s} {'sick':>5s} | {'caught %':>14s} | "
          f"{'false alarm %':>14s} | {'ranking (ROC)':>14s}")
    for name, both in report.items():
        seen = both["hospital_seen"]
        new = both["new_hospital"]
        star = " *" if new["shaky"] else ""
        print(f"   {name:14s} {new['patients']:8d} {new['with_disease']:5d} | "
              f"{seen['caught_pct']:5.1f} -> {new['caught_pct']:5.1f} | "
              f"{seen['false_alarm_pct']:5.1f} -> {new['false_alarm_pct']:5.1f} | "
              f"{seen['roc_auc']:.3f} -> {new['roc_auc']:.3f}{star}")
    print(f"   * fewer than {SMALL_GROUP} sick or healthy patients: these scores can swing a lot")


def run(role, X, y, hospital) -> dict:
    """Both ways of predicting for one role, scored per hospital and for everyone."""
    numeric, categorical = features("heart", role)
    t0 = time.time()
    print(f"\n-- heart {role} model ({len(numeric) + len(categorical)} readings)")

    p_new, answer_new, thresholds = new_hospital_predictions(role, X, y, hospital)
    p_seen, answer_seen = seen_hospital_predictions(role, X, y, hospital)

    # Score each hospital's patients under both ways
    per_hospital = {}
    for name in np.unique(hospital):
        mine = hospital == name
        per_hospital[name] = {
            "hospital_seen": scores(y[mine], p_seen[mine], answer_seen[mine]),
            "new_hospital": scores(y[mine], p_new[mine], answer_new[mine]),
            "new_hospital_threshold": thresholds[name],
        }
    # All 920 patients together. Note: the "new hospital" answers come from
    # four different models, each judged at its own threshold.
    per_hospital["ALL"] = {
        "hospital_seen": scores(y, p_seen, answer_seen),
        "new_hospital": scores(y, p_new, answer_new),
    }

    print_table(role, len(numeric) + len(categorical), per_hospital)
    print(f"   ({time.time() - t0:.0f}s)")
    return per_hospital


def main():
    """Read the command-line options, run the test and save the report."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--roles", nargs="+", default=["full", "reduced"],
                    help="heart models to test: full (10 readings) and/or reduced (7 readings)")
    args = ap.parse_args()

    X, y, hospital = load_heart_with_hospitals()
    print("Patients per hospital:", pd.Series(hospital).value_counts().to_dict())

    report = {
        "test": "leave one hospital out (new hospital) vs 5-fold CV with hospitals mixed (hospital seen)",
        "dataset": config.DATASET_VERSIONS["heart"],
        "roles": {},
    }
    for role in args.roles:
        report["roles"][role] = run(role, X, y, hospital)

    path = config.REPORTS / "layer2_heart_hospital_test.json"
    path.write_text(json.dumps(report, indent=2))
    print(f"\nsaved {path.relative_to(config.ROOT)}")


if __name__ == "__main__":
    # Fixed random seed, so every run gives the same results
    np.random.seed(config.RANDOM_STATE)
    main()
