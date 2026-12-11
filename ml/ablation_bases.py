"""Ablation study (experiment only): does Random Forest add anything to the stack?

Compares two ensembles on the SAME 25 splits as ml.repeated_cv (M2):
    xgb_rf_knn = this project's ensemble (XGBoost + Random Forest + KNN -> LightGBM)
    xgb_knn    = the Islam et al. (2025) stack (XGBoost + KNN -> LightGBM)

    python -m ml.ablation_bases --layer2 heart stroke      (~10 min)
    python -m ml.ablation_bases --layer2 diabetes          (~1.5 h)

Nothing existing is changed: ml/stacking.py and ml/repeated_cv.py are only
imported, never edited. The XGBoost + KNN version is a small subclass defined in
this file. Saved models and the API are not touched. Results go to a NEW name:
    ml/reports/layer2_<name>_xgb_rf_knn_vs_xgb_knn_repeated_cv.json
"""
import argparse
import json
import time

import numpy as np
from sklearn.base import clone
from sklearn.model_selection import RepeatedStratifiedKFold

from ml import config
from ml.data import load_layer2
from ml.evaluate import calibration_metrics, classification_metrics
from ml.repeated_cv import METRICS, summarise_roles
from ml.stacking import StackedEnsemble, best_threshold, make_base_learners

# The versions compared: name -> base learners (None = the unchanged StackedEnsemble)
VERSIONS = {
    "xgb_rf_knn": None,                  # this project's ensemble, exactly as trained
    "xgb_knn": ["xgboost", "knn"],       # Islam et al. (2025)
}


class SubsetEnsemble(StackedEnsemble):
    """StackedEnsemble with only some of its base learners (binary targets only).

    Everything else (in-fold SMOTE-Tomek, out-of-fold meta-features, the monotone
    LightGBM meta-learner, thresholds) is inherited unchanged from StackedEnsemble."""

    # scikit-learn rule: __init__ only stores the settings, under the same names
    def __init__(self, numeric=None, categorical=None, use_resampling=True,
                 minority_ratio=config.MINORITY_RATIO, cv_folds=config.CV_FOLDS,
                 random_state=config.RANDOM_STATE, verbose=True, params=None,
                 base_learners=("xgboost", "knn")):
        super().__init__(numeric=numeric, categorical=categorical,
                         use_resampling=use_resampling, minority_ratio=minority_ratio,
                         cv_folds=cv_folds, random_state=random_state, verbose=verbose,
                         params=params)
        self.base_learners = base_learners

    def _fit_bases(self, X, y):
        """Train a fresh copy of each CHOSEN base learner on X, y (same settings as usual)."""
        all_learners = make_base_learners(self._params())
        fitted = {}
        for name in self.base_learners:
            model = clone(all_learners[name])
            model.fit(X, y)
            fitted[name] = model
        return fitted

    def tune_thresholds(self, y, mode=None, min_recall=None, oof_ensemble=None):
        """Same as StackedEnsemble.tune_thresholds, but only for the chosen learners."""
        if len(self.classes_) != 2:
            raise ValueError("SubsetEnsemble is for binary targets only")
        oof = self.oof_meta_features_
        y = np.asarray(y).astype(int)
        if oof_ensemble is None:
            oof_ensemble = self._oof_ensemble(oof, y)

        self.thresholds_ = {}
        self.thresholds_["stacked_ensemble"] = best_threshold(y, oof_ensemble[:, 1], mode, min_recall)
        # OOF column i is chosen learner i's P(class 1)
        for i, name in enumerate(self.base_learners):
            self.thresholds_[name] = best_threshold(y, oof[:, i], mode, min_recall)
        return self


def make_model(spec, learners):
    """An untrained ensemble: the unchanged StackedEnsemble, or the subset version."""
    if learners is None:
        model = StackedEnsemble(numeric=spec["numeric"], categorical=spec["categorical"],
                                use_resampling=spec["resample"], verbose=False)
    else:
        model = SubsetEnsemble(numeric=spec["numeric"], categorical=spec["categorical"],
                               use_resampling=spec["resample"], verbose=False,
                               base_learners=learners)
    return model


def one_round(spec, learners, X_tr, y_tr, X_te, y_te) -> dict:
    """Train one version on one fold and score it and each of its base learners
    (the same scoring as ml.repeated_cv.one_round)."""
    model = make_model(spec, learners)
    model.fit(X_tr, y_tr)

    probas = {"stacked_ensemble": model.predict_proba(X_te)}
    probas.update(model.base_predict_proba(X_te))

    out = {}
    for name, proba in probas.items():
        m = classification_metrics(y_te, proba, model.thresholds_.get(name))
        m["brier"] = calibration_metrics(y_te, proba[:, 1])["brier"]
        out[name] = {k: m[k] for k in METRICS}
    return out


def print_result(title, s, versions):
    """Print each version's ensemble scores and the first version against the others."""
    shown = ["f1", "recall", "roc_auc", "pr_auc", "brier"]
    print(f"\n  {title} - ensemble, mean +/- SD over the rounds")
    header = f"{'version':18s}" + "".join(f"{m:>17s}" for m in shown)
    print("  " + header)
    for version in versions:
        ms = s["by_role"][version]["stacked_ensemble"]
        cells = [f"{ms[m]['mean']:>10.3f} +/-{ms[m]['sd']:.3f}" for m in shown]
        print("  " + f"{version:18s}" + "".join(cells))

    first = versions[0]
    print(f"\n  {first} vs ...   (mean difference, rounds won, corrected t-test p)")
    for version, ms in s["versus"].items():
        for m in shown:
            d = ms[m]
            print(f"    vs {version:10s} {m:8s} {d['mean_diff']:+.3f}  won {d[first + '_wins']:2d}/"
                  f"{d['rounds']}  p={d['p_value']:.3f}  -> {d['verdict']}")


def run(name, folds, repeats):
    """Both versions on the same repeated-CV splits of one disease; saves the report."""
    spec = config.LAYER2[name]
    versions = list(VERSIONS)
    X, y = load_layer2(name)
    y = y.to_numpy()
    # Same splitter and seed as ml.repeated_cv, so these are the M2 splits
    cv = RepeatedStratifiedKFold(n_splits=folds, n_repeats=repeats,
                                 random_state=config.RANDOM_STATE)
    total = folds * repeats
    print(f"\n=== layer2_{name}, {' vs '.join(versions)}: {len(X):,} rows, "
          f"{y.mean():.1%} positive | {folds} folds x {repeats} repeats = {total} rounds")

    # Train and score both versions in every round, on that round's split
    t0 = time.time()
    rounds = []
    for i, (tr, te) in enumerate(cv.split(X, y), 1):
        this_round = {}
        for version in versions:
            this_round[version] = one_round(spec, VERSIONS[version],
                                            X.iloc[tr], y[tr], X.iloc[te], y[te])
        rounds.append(this_round)

        # Progress: each version's ensemble F1 in this round
        scores = [f"{v} F1 {this_round[v]['stacked_ensemble']['f1']:.3f}" for v in versions]
        print(f"    round {i:2d}/{total}  {'  '.join(scores)}  ({time.time() - t0:.0f}s)",
              flush=True)

    # Paired comparison (first version minus the other), reusing ml.repeated_cv's maths
    n_test = len(y) // folds
    s = summarise_roles(rounds, versions, n_train=len(y) - n_test, n_test=n_test)
    print_result(f"layer2_{name}", s, versions)

    out = {
        "model": f"layer2_{name}",
        "experiment": "ablation: base-learner sets",
        "versions": {v: VERSIONS[v] or "xgboost, random_forest, knn" for v in versions},
        "rows": len(y),
        "folds": folds,
        "repeats": repeats,
        "smote_tomek": spec["resample"],
        "reference": s["reference_role"],
        "by_version": s["by_role"],
        "versus": s["versus"],
        "rounds": rounds,
        "seconds": round(time.time() - t0),
    }
    # A NEW report name, so the M2 reports (layer2_<name>_repeated_cv.json) are never overwritten
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    dest = config.REPORTS / f"layer2_{name}_{'_vs_'.join(versions)}_repeated_cv.json"
    dest.write_text(json.dumps(out, indent=2))
    print(f"\n  saved {dest.relative_to(config.ROOT)} ({time.time() - t0:.0f}s)")


def main():
    """Read the command-line options and run the chosen diseases."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--layer2", nargs="+", choices=list(config.LAYER2) + ["all"], required=True)
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--repeats", type=int, default=5)
    args = ap.parse_args()

    # "all" = every deep-check model in config.LAYER2
    names = list(config.LAYER2) if "all" in args.layer2 else args.layer2
    for name in names:
        run(name, args.folds, args.repeats)


if __name__ == "__main__":
    # Fixed random seed, as in ml.repeated_cv
    np.random.seed(config.RANDOM_STATE)
    main()
