"""Heart experiment: train the NO-STRESS-TEST heart model on UCI + Iran together.

Why: the outside test (ml/outside_test.py) showed that the reduced heart model, trained
on the four UCI hospitals only, gives typical chest pain (typical angina) a LOW risk. In
the UCI data, patients with typical angina had heart disease less often (43.5%) than
patients without chest pain (79.0%). In the Iranian patients (Z-Alizadeh Sani, 303
people), 93.9% of those with typical angina had heart disease, but the model caught only
46.8% of them. Both datasets confirm heart disease the same way (angiography), so
training on both should teach the model that typical angina is a warning sign.

Only the reduced model (7 readings) can be trained this way, because the Iranian data
have no stress-test readings.

    python -m ml.heart_combined_experiment --cv      the fair comparison, 25 rounds (~5 min)
    python -m ml.heart_combined_experiment --final   train the new model, check it ONCE on
                                                     the test patients and save it (~1 min)

Needs data/processed/external/iran_heart.csv (made by: python -m ml.outside_test --prepare).

THE RULE (fixed before running): the combined model is a candidate for the app only if,
over the 25 rounds of --cv,
  1. on the Iranian patients it is significantly BETTER in ROC-AUC and in recall, and
  2. on the UCI patients it is NOT significantly WORSE in F1-score or in Brier score.
Significant = p < 0.05 in the corrected paired t-test (the same test as ml.repeated_cv).

Nothing existing is changed: the API keeps serving the current reduced model. --final
saves the new model under a new name in ml/models/registry/. It gets no row in
ml/model_registry.csv yet, because that file records one dataset per disease (uci-v1);
the row is added if the model is approved. Reports (new names):
    ml/reports/layer2_heart_reduced_combined_cv.json
    ml/reports/layer2_heart_reduced_combined_final.json
"""
import argparse
import json
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import (average_precision_score, f1_score, precision_score,
                             recall_score, roc_auc_score)
from sklearn.model_selection import RepeatedStratifiedKFold, train_test_split

from ml import config, registry
from ml.data import prepare_features
from ml.experiment import features, make_model
from ml.hospital_test import load_heart_with_hospitals
from ml.outside_test import MODEL_FILES, PREPARED
from ml.repeated_cv import paired_test
from ml.train import layer2_split
from ml.train_tuned import paired_difference

ROLE = "reduced"                              # the 7 readings without a stress test
NUMERIC, CATEGORICAL = features("heart", ROLE)
READINGS = NUMERIC + CATEGORICAL
IRAN = "Iran"                                 # the source name of the Iranian patients
METRICS = ["f1", "recall", "precision", "roc_auc", "pr_auc", "brier"]
TYPICAL = "typical angina"


# ---------------------------------------------------------------- the two data sources
def load_uci():
    """The 920 UCI patients: the 7 readings, the answer (1 = heart disease) and the hospital."""
    X, y, hospital = load_heart_with_hospitals()
    return X[READINGS].reset_index(drop=True), y, hospital


def load_iran():
    """The 303 Iranian patients, in the same codes as UCI (prepared by ml.outside_test)."""
    path = PREPARED / "iran_heart.csv"
    if not path.exists():
        raise SystemExit(f"{path} is missing: run  python -m ml.outside_test --prepare  first")
    df = pd.read_csv(path)
    X = prepare_features(df, NUMERIC, CATEGORICAL)
    y = df[config.LAYER2["heart"]["target"]].astype(int).to_numpy()
    return X.reset_index(drop=True), y


def load_both():
    """All 1,223 patients in one table, plus where each patient comes from."""
    X_uci, y_uci, hospital = load_uci()
    X_iran, y_iran = load_iran()
    X = pd.concat([X_uci, X_iran], ignore_index=True)
    y = np.concatenate([y_uci, y_iran])
    source = np.concatenate([hospital, np.full(len(y_iran), IRAN)])
    return X, y, source


# ---------------------------------------------------------------- scores
def scores(y, p, threshold) -> dict:
    """The scores of one model on one group of patients (p = predicted risk, 0 to 1)."""
    answer = (p >= threshold).astype(int)       # 1 = "heart disease likely"
    return {
        "f1": float(f1_score(y, answer, zero_division=0)),
        "recall": float(recall_score(y, answer, zero_division=0)),
        "precision": float(precision_score(y, answer, zero_division=0)),
        "roc_auc": float(roc_auc_score(y, p)),
        "pr_auc": float(average_precision_score(y, p)),
        "brier": float(np.mean((p - y) ** 2)),   # error of the %; lower is better
    }


def typical_angina(X, y, p, threshold) -> dict:
    """How the model treats the patients who have typical angina AND heart disease."""
    mine = (X["cp"] == TYPICAL).to_numpy() & (y == 1)
    if mine.sum() == 0:
        return {"patients": 0}
    return {
        "patients": int(mine.sum()),
        "mean_risk_pct": round(float(p[mine].mean()) * 100, 1),
        "caught_pct": round(float((p[mine] >= threshold).mean()) * 100, 1),
    }


def fit(X, y):
    """Train one reduced heart ensemble with the usual settings (config.py)."""
    model = make_model("heart", ROLE, params=None)
    model.fit(X, y)
    return model


def risk(model, X):
    """The predicted risk of heart disease (0 to 1) and the model's own threshold."""
    return model.predict_proba(X)[:, 1], model.thresholds_["stacked_ensemble"]


# ---------------------------------------------------------------- --cv: the fair comparison
def apply_rule(versus) -> dict:
    """THE RULE from the top of this file, applied to the repeated-CV results."""
    iran = versus["Iran"]
    uci = versus["UCI"]
    checks = {
        "Iran ROC-AUC significantly better": iran["roc_auc"]["verdict"] == "combined significantly better",
        "Iran recall significantly better": iran["recall"]["verdict"] == "combined significantly better",
        "UCI F1 not significantly worse": uci["f1"]["verdict"] != "combined significantly worse",
        "UCI Brier not significantly worse": uci["brier"]["verdict"] != "combined significantly worse",
    }
    if all(checks.values()):
        verdict = "candidate for the app (needs SV approval)"
    else:
        verdict = "keep the current model"
    return {"checks": checks, "verdict": verdict}


def run_cv(folds, repeats):
    """Every round: train the UCI-only model and the combined model on the SAME training
    patients (the UCI-only model simply leaves out the Iranian ones), then score both on
    the UCI test patients and on the Iranian test patients of that round."""
    X, y, source = load_both()
    is_iran = source == IRAN
    print(f"Patients: {len(y)} ({(~is_iran).sum()} UCI, {is_iran.sum()} Iran), "
          f"{y.mean():.1%} with heart disease | {folds} folds x {repeats} repeats")

    # Split on source + answer together (e.g. "Iran-1"), so every fold gets the same mix
    groups = pd.Series(source).astype(str) + "-" + pd.Series(y).astype(str)
    cv = RepeatedStratifiedKFold(n_splits=folds, n_repeats=repeats, random_state=config.RANDOM_STATE)

    t0 = time.time()
    rounds = []
    total = folds * repeats
    for i, (tr, te) in enumerate(cv.split(X, groups), start=1):
        train_uci = tr[~is_iran[tr]]             # the training patients from UCI only
        uci_only = fit(X.iloc[train_uci], y[train_uci])
        combined = fit(X.iloc[tr], y[tr])

        this_round = {}
        for part, mask in [("UCI", ~is_iran[te]), (IRAN, is_iran[te])]:
            idx = te[mask]
            this_round[part] = {}
            for name, model in [("uci_only", uci_only), ("combined", combined)]:
                p, threshold = risk(model, X.iloc[idx])
                this_round[part][name] = scores(y[idx], p, threshold)
                this_round[part][name]["typical_angina"] = typical_angina(X.iloc[idx], y[idx], p, threshold)
        rounds.append(this_round)

        iran_auc = [this_round[IRAN][n]["roc_auc"] for n in ("uci_only", "combined")]
        print(f"  round {i:2d}/{total}  Iran ROC-AUC {iran_auc[0]:.3f} -> {iran_auc[1]:.3f}  "
              f"({time.time() - t0:.0f}s)", flush=True)

    # Mean of each score, and the paired test of (combined minus UCI-only) per part
    n_test = len(y) // folds
    n_train = len(y) - n_test
    summary = {}
    versus = {}
    for part in ("UCI", IRAN):
        summary[part] = {}
        versus[part] = {}
        for name in ("uci_only", "combined"):
            summary[part][name] = {m: round(float(np.mean([r[part][name][m] for r in rounds])), 4)
                                   for m in METRICS}
            ta = [r[part][name]["typical_angina"] for r in rounds if r[part][name]["typical_angina"]["patients"]]
            summary[part][name]["typical_angina_mean_risk_pct"] = round(float(np.mean([t["mean_risk_pct"] for t in ta])), 1)
            summary[part][name]["typical_angina_caught_pct"] = round(float(np.mean([t["caught_pct"] for t in ta])), 1)
        for m in METRICS:
            diffs = [r[part]["combined"][m] - r[part]["uci_only"][m] for r in rounds]
            versus[part][m] = paired_test(diffs, m, n_train, n_test, "combined")
    rule = apply_rule(versus)

    # Print the result in plain terms
    for part in ("UCI", IRAN):
        print(f"\n== {part} test patients: UCI-only model -> combined model (mean of {total} rounds)")
        for m in METRICS:
            a = summary[part]["uci_only"][m]
            b = summary[part]["combined"][m]
            v = versus[part][m]
            print(f"   {m:10s} {a:.3f} -> {b:.3f}   {v['verdict']} (p = {v['p_value']})")
        a = summary[part]["uci_only"]
        b = summary[part]["combined"]
        print(f"   typical angina with heart disease: mean risk {a['typical_angina_mean_risk_pct']}% -> "
              f"{b['typical_angina_mean_risk_pct']}%, caught {a['typical_angina_caught_pct']}% -> "
              f"{b['typical_angina_caught_pct']}%")
    print("\nTHE RULE:")
    for check, passed in rule["checks"].items():
        if passed:
            mark = "yes"
        else:
            mark = "NO "
        print(f"   [{mark}] {check}")
    print(f"   -> {rule['verdict']}")

    report = {
        "test": "repeated CV: reduced heart model trained on UCI only vs on UCI + Iran",
        "readings": READINGS,
        "patients": {"UCI": int((~is_iran).sum()), "Iran": int(is_iran.sum())},
        "folds": folds,
        "repeats": repeats,
        "summary": summary,
        "combined_vs_uci_only": versus,
        "rule": rule,
        "rounds": rounds,
        "seconds": round(time.time() - t0),
    }
    dest = config.REPORTS / "layer2_heart_reduced_combined_cv.json"
    dest.write_text(json.dumps(report, indent=2))
    print(f"\nsaved {dest.relative_to(config.ROOT)}")


# ---------------------------------------------------------------- --final: the new model
def run_final():
    """Train the combined model on the training patients of both sources, check it ONCE
    on the test patients next to the current app model, and save it under a new name."""
    t0 = time.time()

    # UCI: exactly the 80:20 split the current model was trained with
    X_tr_uci, X_te_uci, y_tr_uci, y_te_uci = layer2_split("heart")
    X_tr_uci = X_tr_uci[READINGS]
    X_te_uci = X_te_uci[READINGS]

    # Iran: an 80:20 split of its own, made the same way (stratified, seed 42)
    X_iran, y_iran = load_iran()
    X_tr_iran, X_te_iran, y_tr_iran, y_te_iran = train_test_split(
        X_iran, y_iran, test_size=config.TEST_SIZE, stratify=y_iran, random_state=config.RANDOM_STATE)

    X_tr = pd.concat([X_tr_uci, X_tr_iran], ignore_index=True)
    y_tr = np.concatenate([y_tr_uci, y_tr_iran])
    print(f"Training patients: {len(y_tr_uci)} UCI + {len(y_tr_iran)} Iran = {len(y_tr)} "
          f"({y_tr.mean():.1%} with heart disease)")
    print(f"Test patients:     {len(y_te_uci)} UCI + {len(y_te_iran)} Iran (never used for training)")

    # 1) Train the combined model
    combined = fit(X_tr, y_tr)
    threshold = combined.thresholds_["stacked_ensemble"]

    # 2) The current app model (trained on UCI only) on the SAME test patients
    current = joblib.load(config.MODELS / MODEL_FILES["layer2_heart_reduced"])

    results = {}
    print(f"\n{'test patients':16s}{'model':10s}" + "".join(f"{m:>10s}" for m in METRICS))
    for part, X_te, y_te in [("UCI", X_te_uci, y_te_uci), (IRAN, X_te_iran, y_te_iran)]:
        p_new, t_new = risk(combined, X_te)
        p_old, t_old = risk(current, X_te)
        results[part] = {
            "patients": int(len(y_te)),
            "with_disease": int(y_te.sum()),
            "current": scores(y_te, p_old, t_old),
            "combined": scores(y_te, p_new, t_new),
            "current_typical_angina": typical_angina(X_te, y_te, p_old, t_old),
            "combined_typical_angina": typical_angina(X_te, y_te, p_new, t_new),
        }
        # 95% interval of (combined minus current) on the same resampled patients.
        # The helper comes from ml.train_tuned, so its verdicts say "tuned": that is the new model.
        diff = paired_difference(y_te, (np.column_stack([1 - p_new, p_new]), t_new),
                                 (np.column_stack([1 - p_old, p_old]), t_old),
                                 config.N_BOOTSTRAP, config.RANDOM_STATE)
        for m in diff:
            if isinstance(diff[m], dict):
                diff[m]["verdict"] = diff[m]["verdict"].replace("tuned", "combined")
        results[part]["combined_minus_current"] = diff
        for name in ("current", "combined"):
            cells = "".join(f"{results[part][name][m]:>10.3f}" for m in METRICS)
            print(f"{part + f' ({len(y_te)})':16s}{name:10s}{cells}")

    print("\nTypical angina with heart disease (Iranian test patients):")
    for name in ("current", "combined"):
        t = results[IRAN][f"{name}_typical_angina"]
        print(f"   {name:9s} {t['patients']} patients, mean risk {t['mean_risk_pct']}%, caught {t['caught_pct']}%")

    # 3) The numbers the app would need for its colour labels (as in disease.dart)
    average = float(y_tr.mean())
    app = {
        "threshold": round(float(threshold), 4),
        "training_average": round(average, 4),
        "low_below_pct": round(min(average, threshold) * 100, 1),
        "high_from_pct": round(max(average, threshold) * 100, 1),
    }
    print(f"\nApp colour labels for this model: low below {app['low_below_pct']}%, "
          f"high from {app['high_from_pct']}% (threshold {threshold:.3f}, average {average:.1%})")

    # 4) Save under a NEW name; nothing that the API or the app uses is changed
    stamp = time.strftime("%Y%m%d-%H%M")
    path = registry.MODEL_DIR / f"layer2_heart_reduced-combined_{registry.ALGORITHM}_uci-iran-v1_{stamp}.joblib"
    if path.exists():
        raise SystemExit(f"{path} already exists: not overwriting it")
    joblib.dump(combined, path, compress=3)
    print(f"\nsaved {registry.rel(path)} (the API still uses {MODEL_FILES['layer2_heart_reduced']})")

    report = {
        "model": "layer2_heart reduced, trained on UCI + Iran",
        "readings": READINGS,
        "training_patients": {"UCI": int(len(y_tr_uci)), "Iran": int(len(y_tr_iran))},
        "app_labels": app,
        "results": results,
        "current_model_file": MODEL_FILES["layer2_heart_reduced"],
        "new_model_file": registry.rel(path),
        "seconds": round(time.time() - t0),
    }
    dest = config.REPORTS / "layer2_heart_reduced_combined_final.json"
    dest.write_text(json.dumps(report, indent=2))
    print(f"saved {dest.relative_to(config.ROOT)} ({time.time() - t0:.0f}s)")


def main():
    """Read the command-line options and run the chosen part."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cv", action="store_true", help="the fair comparison (25 rounds)")
    ap.add_argument("--final", action="store_true", help="train, check once and save the new model")
    ap.add_argument("--folds", type=int, default=config.CV_FOLDS)
    ap.add_argument("--repeats", type=int, default=5)
    args = ap.parse_args()
    if not (args.cv or args.final):
        ap.error("choose --cv and/or --final")

    config.REPORTS.mkdir(parents=True, exist_ok=True)
    if args.cv:
        run_cv(args.folds, args.repeats)
    if args.final:
        run_final()


if __name__ == "__main__":
    # Fixed random seed, so every run gives the same results
    np.random.seed(config.RANDOM_STATE)
    main()
