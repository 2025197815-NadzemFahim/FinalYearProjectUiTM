"""Train the FINAL deep-check model with the settings M3 chose, and check it ONCE on the test set.

    python -m ml.train_tuned --layer2 stroke

Only for a disease whose M3 report (ml/reports/layer2_<name>_m3_tuning.json) ended with
"candidate for CP4 review", after CP4 approved the change (stroke: approved 2026-11-25).

What happens:
1. The same 80:20 split as ml.train (seed 42). The 20% test set was never used by M3.
2. The ensemble is fitted on the 80% training set with the tuned settings
   (stroke: Random Forest min_samples_leaf 10, SMOTE-Tomek off).
3. It is scored ONCE on the test set, with 95% bootstrap confidence intervals (as ml.train).
4. The model the API uses today (ml/models/layer2_<name>.joblib) is scored on the SAME
   test patients, and the difference (tuned minus current) is bootstrapped with the
   same resampled patients for both models (a paired bootstrap).
5. The tuned model is saved in the registry under a NEW name (ml/models/registry/ and
   one row in ml/model_registry.csv).

Nothing existing is changed: ml/models/layer2_<name>.joblib (the API model) is NOT
replaced, because switching the backend needs approval. Report (new name):
    ml/reports/layer2_<name>_tuned_final.json
"""
import argparse
import json
import time

import joblib
import numpy as np
from sklearn.metrics import average_precision_score, f1_score, recall_score, roc_auc_score

from ml import config, registry
from ml.evaluate import calibration_metrics, classification_metrics
from ml.stacking import StackedEnsemble
from ml.train import evaluate_with_ci, layer2_split

SHOWN = ["precision", "recall", "f1", "roc_auc", "pr_auc", "brier"]
DIFF_METRICS = ["f1", "recall", "roc_auc", "pr_auc", "brier"]


def read_m3(name) -> dict:
    """The M3 report of this disease; stops unless M3 made the tuned settings a CP4 candidate."""
    path = config.REPORTS / f"layer2_{name}_m3_tuning.json"
    if not path.exists():
        raise SystemExit(f"no M3 report for {name}: run python -m ml.tune_experiment --layer2 {name}")
    m3 = json.loads(path.read_text())
    if m3["rule_result"]["verdict"] != "candidate for CP4 review":
        raise SystemExit(f"{name}: M3 kept the current settings, so there is nothing to train")
    return m3


def test_scores(y, proba, threshold) -> dict:
    """Every test-set score of one model at its own threshold, plus the Brier score."""
    m = classification_metrics(y, proba, threshold)
    m["brier"] = calibration_metrics(y, proba[:, 1])["brier"]
    return m


def one_draw(y, proba, threshold) -> dict:
    """The scores the paired bootstrap recomputes on one resample of the test patients."""
    p = proba[:, 1]
    y_pred = (p >= threshold).astype(int)
    return {"f1": f1_score(y, y_pred, zero_division=0),
            "recall": recall_score(y, y_pred, zero_division=0),
            "roc_auc": roc_auc_score(y, p),
            "pr_auc": average_precision_score(y, p),
            "brier": float(np.mean((p - y) ** 2))}


def paired_difference(y, tuned, current, n_boot, seed) -> dict:
    """95% interval of (tuned minus current) on the SAME resampled test patients.

    tuned / current = (probabilities, threshold). If the interval excludes 0 the
    difference is real; if it includes 0 it could be noise (the test set is small)."""
    rng = np.random.default_rng(seed)
    diffs = {m: [] for m in DIFF_METRICS}
    for _ in range(n_boot):
        idx = rng.integers(0, len(y), len(y))
        # A sample without any stroke case has no ROC-AUC: skip it
        if len(np.unique(y[idx])) < 2:
            continue
        a = one_draw(y[idx], tuned[0][idx], tuned[1])
        b = one_draw(y[idx], current[0][idx], current[1])
        for m in DIFF_METRICS:
            diffs[m].append(a[m] - b[m])

    out = {}
    for m in DIFF_METRICS:
        low = round(float(np.percentile(diffs[m], 2.5)), 4)
        high = round(float(np.percentile(diffs[m], 97.5)), 4)
        # Brier is an error: lower is better, so "better" means a negative difference
        if m == "brier":
            better = high < 0
            worse = low > 0
        else:
            better = low > 0
            worse = high < 0

        if better:
            verdict = "tuned better"
        elif worse:
            verdict = "tuned worse"
        else:
            verdict = "no clear difference"
        out[m] = {"diff_ci": [low, high], "verdict": verdict}
    out["n_boot"] = len(diffs["f1"])
    return out


def run(name):
    """Train the tuned model of one disease, check it once on the test set and save it."""
    t0 = time.time()
    spec = config.LAYER2[name]
    m3 = read_m3(name)
    params = m3["tuned_params"]
    smote = m3["tuned_smote_tomek"]
    tuned_name = m3["stage2"]["tuned"]

    # The same 80:20 split as ml.train
    X_tr, X_te, y_tr, y_te = layer2_split(name)
    if smote:
        resampling = "on"
    else:
        resampling = "off"
    print(f"\n=== layer2_{name} FINAL tuned model: train {len(X_tr):,} / test {len(X_te):,} "
          f"({int(y_te.sum())} positive in the test set)")
    print(f"  settings from M3: {tuned_name} | SMOTE-Tomek {resampling} | overrides {params}")

    # 1) Fit on the whole training set (the training log is printed)
    model = StackedEnsemble(numeric=spec["numeric"], categorical=spec["categorical"],
                            use_resampling=smote, params=params)
    model.fit(X_tr, y_tr)

    # 2) The one test-set check, with confidence intervals (same as ml.train)
    results, ci = evaluate_with_ci(f"layer2_{name} (tuned)", model, X_te, y_te)

    # 3) Today's API model on the SAME test patients
    current = joblib.load(config.MODELS / f"layer2_{name}.joblib")
    p_tuned = model.predict_proba(X_te)
    p_current = current.predict_proba(X_te)
    t_tuned = model.thresholds_["stacked_ensemble"]
    t_current = current.thresholds_["stacked_ensemble"]
    side = {"current": test_scores(y_te, p_current, t_current),
            "tuned": test_scores(y_te, p_tuned, t_tuned)}

    print(f"\n  current (API) vs tuned on the same {len(y_te):,} test patients")
    print("  " + f"{'model':10s}{'threshold':>11s}" + "".join(f"{m:>11s}" for m in SHOWN))
    for label, threshold in [("current", t_current), ("tuned", t_tuned)]:
        cells = "".join(f"{side[label][m]:>11.4f}" for m in SHOWN)
        print(f"  {label:10s}{threshold:>11.4f}{cells}")

    # 4) Paired bootstrap of the difference
    diff = paired_difference(y_te, (p_tuned, t_tuned), (p_current, t_current),
                             config.N_BOOTSTRAP, config.RANDOM_STATE)
    print(f"\n  tuned minus current (95% CI, {diff['n_boot']} paired bootstrap samples)")
    for m in DIFF_METRICS:
        d = diff[m]
        print(f"    {m:8s} {side['tuned'][m] - side['current'][m]:+.4f}   "
              f"CI {d['diff_ci'][0]:+.4f} .. {d['diff_ci'][1]:+.4f}   -> {d['verdict']}")

    # 5) Save under a new name in the registry (the API model file is not touched).
    #    The CV columns use M3 Stage 1, the same 5-fold protocol as ml.experiment.
    stage1 = next(v for v in m3["stage1"]["versions"] if v["name"] == tuned_name)
    note = f"M3 tuned ({tuned_name}); SMOTE-Tomek {resampling}; approved at CP4 2026-11-25"
    path = registry.save_final(model, name, "full", params,
                               cv_f1=stage1["scores"]["f1"]["mean"],
                               cv_f1_sd=stage1["scores"]["f1"]["sd"],
                               cv_roc_auc=stage1["scores"]["roc_auc"]["mean"],
                               test=results["stacked_ensemble"], note=note)
    print(f"\n  saved {registry.rel(path)} (the API still uses ml/models/layer2_{name}.joblib)")

    report = {
        "model": f"layer2_{name}",
        "settings": tuned_name,
        "params": params,
        "smote_tomek": smote,
        "rows_train": len(X_tr),
        "rows_test": len(X_te),
        "threshold": t_tuned,
        "results": results,
        "confidence_intervals": ci,
        "calibration": calibration_metrics(y_te, p_tuned[:, 1]),
        "current_api_model": {"threshold": t_current, "scores": side["current"],
                              "calibration": calibration_metrics(y_te, p_current[:, 1])},
        "tuned_minus_current": diff,
        "registry_path": registry.rel(path),
        "seconds": round(time.time() - t0),
    }
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    dest = config.REPORTS / f"layer2_{name}_tuned_final.json"
    dest.write_text(json.dumps(report, indent=2))
    print(f"  saved {dest.relative_to(config.ROOT)} ({time.time() - t0:.0f}s)")


def main():
    """Read the command-line options and train the chosen diseases."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--layer2", nargs="+", choices=list(config.LAYER2), required=True)
    args = ap.parse_args()
    for name in args.layer2:
        run(name)


if __name__ == "__main__":
    # Fixed random seed, as in ml.train
    np.random.seed(config.RANDOM_STATE)
    main()
