"""No-lab prediabetes model, step 2: train it, compare it with its own base learners, test it.

    python -m ml.prediabetes_model --check     the whole pipeline on a small sample (~1 minute)
    python -m ml.prediabetes_model             the real run (the check prints how long it takes)

Run `python -m ml.prediabetes_data` first: it builds the two data files.

The same design as the deep-check models:
1. 80:20 split of the 2015-2020 file, stratified on the label, seed 42.
   The 20% test set is used once, at the end.
2. The ensemble (XGBoost + Random Forest + KNN -> LightGBM) is trained on the 80%.
   Its threshold, and each base learner's threshold, come from the training
   out-of-fold predictions only (best F1).
3. Test set: every model's scores with 95% bootstrap intervals, and the calibration.
4. Outside test: the trained model scores the 2021-2023 round, which it has never seen.
5. Repeated cross-validation on the whole 2015-2020 file (5 folds x 5 repeats):
   the ensemble against each of its own base learners, with the corrected paired
   t-test (ml.repeated_cv does the work, exactly as for the deep-check models).

No SMOTE-Tomek: a third of the people are positive, already above the 30% target
ratio (config.MINORITY_RATIO), so SMOTE would not add any rows.

Saves ml/models/prediabetes_nolab.joblib (the API does not use it yet) and
ml/reports/prediabetes_nolab.json. --check saves *_check files instead, so a
check never overwrites a real run.
"""
import argparse
import json
import time

import joblib
from sklearn.model_selection import RepeatedStratifiedKFold, train_test_split

from ml import config
from ml import prediabetes_data as data
from ml.evaluate import bootstrap_ci, calibration_metrics, classification_metrics, print_ci
from ml.repeated_cv import one_round, print_summary, summarise
from ml.stacking import StackedEnsemble

NAME = "prediabetes_nolab"
SPEC = {"numeric": data.NUMERIC, "categorical": data.CATEGORICAL, "resample": False}
CHECK_TRAIN_ROWS = 1500     # --check: small stratified samples, just enough to run every step
CHECK_OUTSIDE_ROWS = 1000
SHOWN = ["f1", "recall", "precision", "roc_auc", "pr_auc", "brier", "mean_predicted"]


def sample(X, y, n):
    """A stratified random sample of n rows (used by --check only)."""
    Xs, _, ys, _ = train_test_split(X, y, train_size=n, stratify=y,
                                    random_state=config.RANDOM_STATE)
    return Xs, ys


def train(X_tr, y_tr) -> StackedEnsemble:
    """The ensemble with the config.py settings, trained on X_tr, y_tr."""
    model = StackedEnsemble(numeric=SPEC["numeric"], categorical=SPEC["categorical"],
                            use_resampling=SPEC["resample"], verbose=False)
    model.fit(X_tr, y_tr)
    return model


def score_all(model, X, y) -> dict:
    """Scores of the ensemble and of each base learner, each at its own threshold,
    plus how well each one's % matches reality (Brier, ECE, mean predicted vs rate)."""
    probas = {"stacked_ensemble": model.predict_proba(X)}
    probas.update(model.base_predict_proba(X))

    out = {}
    for name, proba in probas.items():
        m = classification_metrics(y, proba, model.thresholds_.get(name))
        cal = calibration_metrics(y, proba[:, 1])
        for k in ["rate", "mean_predicted", "brier", "brier_baseline", "ece"]:
            m[k] = cal[k]
        out[name] = m
    return out


def print_home_vs_outside(home: dict, outside: dict):
    """One line per model and score: test set (2015-2020) -> outside test (2021-2023)."""
    print(f"\n  test set (2015-2020) -> outside test (2021-2023)")
    for name in home:
        print(f"    {name}")
        for k in SHOWN:
            print(f"      {k:15s} {home[name][k]:.4f} -> {outside[name][k]:.4f}")
        print(f"      {'actual rate':15s} {home[name]['rate']:.4f} -> {outside[name]['rate']:.4f}")


def repeated_cv(X, y, folds, repeats) -> dict:
    """Ensemble vs its base learners over folds x repeats rounds (the ml.repeated_cv method)."""
    cv = RepeatedStratifiedKFold(n_splits=folds, n_repeats=repeats,
                                 random_state=config.RANDOM_STATE)
    total = folds * repeats
    t0 = time.time()
    rounds = []
    for i, (tr, te) in enumerate(cv.split(X, y), 1):
        rounds.append(one_round(SPEC, X.iloc[tr], y[tr], X.iloc[te], y[te]))
        e = rounds[-1]["stacked_ensemble"]
        print(f"    round {i:2d}/{total}  ensemble F1 {e['f1']:.3f}  AUC {e['roc_auc']:.3f}  "
              f"({time.time() - t0:.0f}s)", flush=True)

    n_test = len(y) // folds
    s = summarise(rounds, n_train=len(y) - n_test, n_test=n_test)
    print_summary(NAME, s)
    return {"rows": len(y), "folds": folds, "repeats": repeats,
            "models": s["models"], "ensemble_vs": s["ensemble_vs"], "rounds": rounds}


def save_report(report: dict, suffix: str):
    """Write the report as ml/reports/prediabetes_nolab<suffix>.json."""
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    dest = config.REPORTS / f"{NAME}{suffix}.json"
    dest.write_text(json.dumps(report, indent=2))
    print(f"  saved {dest.relative_to(config.ROOT)}")


def run(check: bool):
    """Train, test on the test set and the outside test, then the repeated CV; save everything."""
    t0 = time.time()
    X, y = data.load("train")
    X_out, y_out = data.load("outside")

    # --check: small samples, 2 CV rounds and 50 bootstrap draws; files get a _check suffix
    if check:
        X, y = sample(X, y, CHECK_TRAIN_ROWS)
        X_out, y_out = sample(X_out, y_out, CHECK_OUTSIDE_ROWS)
        folds, repeats, n_boot, suffix = 2, 1, 50, "_check"
    else:
        folds, repeats, n_boot, suffix = 5, 5, config.N_BOOTSTRAP, ""

    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=config.TEST_SIZE, stratify=y,
                                              random_state=config.RANDOM_STATE)
    print(f"\n=== {NAME}: train {len(X_tr):,} / test {len(X_te):,} / outside {len(X_out):,} | "
          f"HbA1c >= {data.HBA1C_CUTOFF}: {y.mean():.1%} (2015-2020), {y_out.mean():.1%} (2021-2023)")
    print(f"    inputs: {SPEC['numeric'] + SPEC['categorical']}")

    # 1-2) Train on the 80% and save the model at once
    t = time.time()
    model = train(X_tr, y_tr)
    fit_seconds = time.time() - t
    print(f"    trained in {fit_seconds:.0f}s; threshold {model.thresholds_['stacked_ensemble']:.4f}")
    config.MODELS.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, config.MODELS / f"{NAME}{suffix}.joblib", compress=3)

    # 3) The test set, once
    home = score_all(model, X_te, y_te)
    ci = bootstrap_ci(model, X_te, y_te, n_boot=n_boot)
    print_ci(f"{NAME} - test set", home, ci)
    home_calibration = calibration_metrics(y_te, model.predict_proba(X_te)[:, 1])

    # 4) The outside test (2021-2023), never seen in training
    outside = score_all(model, X_out, y_out)
    outside_calibration = calibration_metrics(y_out, model.predict_proba(X_out)[:, 1])
    print_home_vs_outside(home, outside)

    report = {
        "model": NAME,
        "label": f"HbA1c >= {data.HBA1C_CUTOFF}% in adults without diagnosed diabetes",
        "inputs": SPEC["numeric"] + SPEC["categorical"],
        "smote_tomek": SPEC["resample"],
        "train_rounds": data.TRAIN_ROUNDS,
        "outside_round": data.OUTSIDE_ROUND,
        "rows_train": len(X_tr),
        "rows_test": len(X_te),
        "rows_outside": len(X_out),
        "classes": model.classes_.tolist(),
        "thresholds": {k: round(float(v), 4) for k, v in model.thresholds_.items()},
        "test": {"results": home, "confidence_intervals": ci, "calibration": home_calibration},
        "outside": {"results": outside, "calibration": outside_calibration},
    }
    save_report(report, suffix)

    # 5) Repeated cross-validation on the whole 2015-2020 file
    print(f"\n  repeated cross-validation: {folds} folds x {repeats} repeats")
    report["repeated_cv"] = repeated_cv(X, y, folds, repeats)
    report["seconds"] = round(time.time() - t0)
    save_report(report, suffix)

    # The check also says how long the real run will take
    if check:
        t = time.time()
        X_full, y_full = data.load("train")
        X_full_tr, _, y_full_tr, _ = train_test_split(X_full, y_full, test_size=config.TEST_SIZE,
                                                      stratify=y_full, random_state=config.RANDOM_STATE)
        train(X_full_tr, y_full_tr)
        one_fit = time.time() - t
        # 1 final model + 25 CV rounds, each about one full-size fit
        print(f"\n  one full-size ensemble: {one_fit:.0f}s -> the real run takes about "
              f"{26 * one_fit / 60:.0f} minutes")
    print(f"\n  done in {time.time() - t0:.0f}s")


def main():
    """Read the command-line option and run."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="small samples and 2 CV rounds, saved as *_check files")
    args = parser.parse_args()
    run(args.check)


if __name__ == "__main__":
    main()
