"""Experiment only: "pass" - should the meta-learner also see the patient's readings?

Today the LightGBM meta-learner sees ONLY the 3 base-learner probabilities (Chapter 3,
3.5.1.5). "pass" also gives it the readings themselves. Three versions are compared on
the same repeated-CV splits:
    stack       this project's ensemble, unchanged (the models the app uses)
    stack_pass  the SAME trained base learners, with a meta-learner that sees the
                3 probabilities + the readings
    lightgbm    the same LightGBM settings on the readings only, no base learners
                (answers "is the gain just LightGBM reading the data?")

    python -m ml.pass_experiment --layer2 stroke        (~5 min)
    python -m ml.pass_experiment --layer2 diabetes      (~1 h)

Fresh splits: the splitter seed is 2026, not 42. "pass" was first noticed on the M2
splits (seed 42), so re-testing it on the splits where it was found would favour it.

Decision rule, fixed BEFORE running (CV F1 + Brier check):
    pass is a candidate for CP4 only if
      1) stack_pass F1 is significantly better than stack (p < 0.05), and
      2) stack_pass Brier is not significantly worse than stack.
    If stack_pass is not also better than plain lightgbm, that is reported too:
    stacking would then add nothing beyond LightGBM reading the data.
Nothing switches automatically; the final decision is made at CP4.

Nothing existing is changed: ml/stacking.py and ml/repeated_cv.py are only imported.
Saved models and the API are not touched. Results go to a NEW name:
    ml/reports/layer2_<name>_pass_experiment_repeated_cv.json
"""
import argparse
import json
import time

import numpy as np
from lightgbm import LGBMClassifier
from sklearn.model_selection import RepeatedStratifiedKFold, StratifiedKFold, cross_val_predict

from ml import config
from ml.data import load_layer2
from ml.evaluate import calibration_metrics, classification_metrics
from ml.repeated_cv import METRICS, mean_sd, paired_test
from ml.stacking import StackedEnsemble, best_threshold, make_preprocessor

FRESH_SEED = 2026
VERSIONS = ["stack", "stack_pass", "lightgbm"]
# Pairs compared round by round (first minus second)
PAIRS = [("stack_pass", "stack"), ("stack_pass", "lightgbm"), ("stack", "lightgbm")]
DECISION_RULE = ("candidate for CP4 only if stack_pass F1 is significantly better than stack "
                 "(p < 0.05) AND stack_pass Brier is not significantly worse than stack")


def oof_threshold(model, table, y) -> float:
    """Decision threshold from out-of-fold predictions on the training rows only
    (chosen the same way StackedEnsemble chooses its own)."""
    cv = StratifiedKFold(n_splits=config.CV_FOLDS, shuffle=True,
                         random_state=config.RANDOM_STATE + 100)
    oof = cross_val_predict(model, table, y, cv=cv, method="predict_proba")
    return best_threshold(y, oof[:, 1])


class PassMeta:
    """A "pass" meta-learner on top of an ALREADY-TRAINED StackedEnsemble.

    It reuses that ensemble's base learners and out-of-fold table (nothing is
    retrained) and puts the patient's readings next to the 3 probabilities."""

    def __init__(self, stack):
        self.stack = stack

    def _readings(self, X):
        """The readings, preprocessed exactly as the base learners see them."""
        columns = list(self.stack.feature_names_in_)
        return self.stack.preprocessor_.transform(X[columns])

    def _make_meta(self, n_probs, n_readings):
        """Same LightGBM settings as the normal meta-learner. Monotone only on the
        probabilities: a reading (e.g. age) is allowed to raise or lower the risk."""
        params = dict(config.META_PARAMS)
        if config.META_MONOTONE:
            params["monotone_constraints"] = [1] * n_probs + [0] * n_readings
        return LGBMClassifier(**params)

    def fit(self, X, y):
        """Train the meta-learner on [out-of-fold probabilities | readings]."""
        y = np.asarray(y).astype(int)
        probs = self.stack.oof_meta_features_
        readings = self._readings(X)
        table = np.hstack([probs, readings])
        meta = self._make_meta(probs.shape[1], readings.shape[1])
        # Threshold from out-of-fold predictions, then the final fit on every training row
        self.threshold_ = oof_threshold(meta, table, y)
        meta.fit(table, y)
        self.meta_ = meta
        return self

    def predict_proba(self, X):
        """P(no disease), P(disease) for every person, one row each."""
        base = self.stack.base_predict_proba(X)
        # P(disease) of each base learner, in the same column order as the training table
        probs = np.column_stack([p[:, 1] for p in base.values()])
        table = np.hstack([probs, self._readings(X)])
        return self.meta_.predict_proba(table)


class ReadingsLightGBM:
    """Plain LightGBM on the readings only: the meta-learner's settings, no base
    learners. Trained like the meta-learner (real class ratio, no SMOTE-Tomek), so the
    only difference from stack_pass is the 3 base-learner probabilities."""

    def __init__(self, spec):
        self.spec = spec

    def fit(self, X, y):
        """Preprocess the readings, choose the threshold, then train on every row."""
        y = np.asarray(y).astype(int)
        self.preprocessor_ = make_preprocessor(self.spec["numeric"], self.spec["categorical"])
        table = self.preprocessor_.fit_transform(X)
        model = LGBMClassifier(**config.META_PARAMS)
        self.threshold_ = oof_threshold(model, table, y)
        model.fit(table, y)
        self.model_ = model
        return self

    def predict_proba(self, X):
        """P(no disease), P(disease) for every person, one row each."""
        return self.model_.predict_proba(self.preprocessor_.transform(X))


def one_round(spec, X_tr, y_tr, X_te, y_te) -> dict:
    """Train the three versions on one split and score each on that split's test part."""
    # 1) This project's ensemble, unchanged (its trained base learners are shared with pass)
    stack = StackedEnsemble(numeric=spec["numeric"], categorical=spec["categorical"],
                            use_resampling=spec["resample"], verbose=False)
    stack.fit(X_tr, y_tr)
    # 2) The pass meta-learner on top of the same base learners
    passed = PassMeta(stack).fit(X_tr, y_tr)
    # 3) LightGBM on the readings only
    plain = ReadingsLightGBM(spec).fit(X_tr, y_tr)

    outputs = {
        "stack": (stack.predict_proba(X_te), stack.thresholds_["stacked_ensemble"]),
        "stack_pass": (passed.predict_proba(X_te), passed.threshold_),
        "lightgbm": (plain.predict_proba(X_te), plain.threshold_),
    }
    out = {}
    for version, (proba, threshold) in outputs.items():
        m = classification_metrics(y_te, proba, threshold)
        m["brier"] = calibration_metrics(y_te, proba[:, 1])["brier"]
        out[version] = {k: m[k] for k in METRICS}
    return out


def summarise(rounds, n_train, n_test) -> dict:
    """Mean and SD of every version, and the paired tests in PAIRS."""
    summary = {"models": {}, "pairs": {}}
    for version in VERSIONS:
        summary["models"][version] = {}
        for m in METRICS:
            values = [r[version][m] for r in rounds]
            summary["models"][version][m] = mean_sd(values)

    # First minus second, round by round, with the corrected t-test from ml.repeated_cv
    for a, b in PAIRS:
        key = f"{a}_vs_{b}"
        summary["pairs"][key] = {}
        for m in METRICS:
            diffs = [r[a][m] - r[b][m] for r in rounds]
            summary["pairs"][key][m] = paired_test(diffs, m, n_train, n_test, a)
    return summary


def apply_rule(s) -> dict:
    """The decision rule fixed in the docstring, applied to the results."""
    vs_stack = s["pairs"]["stack_pass_vs_stack"]
    vs_plain = s["pairs"]["stack_pass_vs_lightgbm"]
    f1_better = vs_stack["f1"]["verdict"] == "stack_pass significantly better"
    brier_ok = vs_stack["brier"]["verdict"] != "stack_pass significantly worse"
    beats_plain = vs_plain["f1"]["verdict"] == "stack_pass significantly better"

    if f1_better and brier_ok:
        verdict = "candidate for CP4 review"
    else:
        verdict = "keep the current ensemble"
    return {"f1_significantly_better_than_stack": f1_better,
            "brier_not_significantly_worse_than_stack": brier_ok,
            "f1_significantly_better_than_plain_lightgbm": beats_plain,
            "verdict": verdict}


def print_result(title, s, rule):
    """Print the mean +/- SD table, the paired tests and the decision rule."""
    shown = ["f1", "recall", "roc_auc", "pr_auc", "brier"]
    print(f"\n  {title} - mean +/- SD over the rounds")
    print("  " + f"{'version':12s}" + "".join(f"{m:>17s}" for m in shown))
    for version in VERSIONS:
        ms = s["models"][version]
        cells = [f"{ms[m]['mean']:>10.3f} +/-{ms[m]['sd']:.3f}" for m in shown]
        print("  " + f"{version:12s}" + "".join(cells))

    print("\n  paired tests   (mean difference, rounds won, corrected t-test p)")
    for key, ms in s["pairs"].items():
        first = key.split("_vs_")[0]
        for m in shown:
            d = ms[m]
            print(f"    {key:24s} {m:8s} {d['mean_diff']:+.3f}  won {d[first + '_wins']:2d}/"
                  f"{d['rounds']}  p={d['p_value']:.3f}  -> {d['verdict']}")

    print(f"\n  decision rule: {DECISION_RULE}")
    for k, v in rule.items():
        print(f"    {k}: {v}")


def run(name, folds, repeats, seed):
    """The three versions on the same repeated-CV splits of one disease; saves the report."""
    spec = config.LAYER2[name]
    X, y = load_layer2(name)
    y = y.to_numpy()
    cv = RepeatedStratifiedKFold(n_splits=folds, n_repeats=repeats, random_state=seed)
    total = folds * repeats
    print(f"\n=== layer2_{name}, {' vs '.join(VERSIONS)}: {len(X):,} rows, {y.mean():.1%} "
          f"positive | {folds} folds x {repeats} repeats = {total} rounds, split seed {seed}")

    # Train and score the three versions in every round, on that round's split
    t0 = time.time()
    rounds = []
    for i, (tr, te) in enumerate(cv.split(X, y), 1):
        rounds.append(one_round(spec, X.iloc[tr], y[tr], X.iloc[te], y[te]))
        scores = [f"{v} F1 {rounds[-1][v]['f1']:.3f}" for v in VERSIONS]
        print(f"    round {i:2d}/{total}  {'  '.join(scores)}  ({time.time() - t0:.0f}s)",
              flush=True)

    n_test = len(y) // folds
    s = summarise(rounds, n_train=len(y) - n_test, n_test=n_test)
    rule = apply_rule(s)
    print_result(f"layer2_{name}", s, rule)

    out = {
        "model": f"layer2_{name}",
        "experiment": "pass: meta-learner also sees the readings",
        "versions": VERSIONS,
        "rows": len(y),
        "folds": folds,
        "repeats": repeats,
        "split_seed": seed,
        "smote_tomek": spec["resample"],
        "decision_rule": DECISION_RULE,
        "rule_result": rule,
        "models": s["models"],
        "pairs": s["pairs"],
        "rounds": rounds,
        "seconds": round(time.time() - t0),
    }
    # A NEW report name, so no existing report is ever overwritten
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    dest = config.REPORTS / f"layer2_{name}_pass_experiment_repeated_cv.json"
    dest.write_text(json.dumps(out, indent=2))
    print(f"\n  saved {dest.relative_to(config.ROOT)} ({time.time() - t0:.0f}s)")


def main():
    """Read the command-line options and run the chosen diseases."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--layer2", nargs="+", choices=list(config.LAYER2) + ["all"], required=True)
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--seed", type=int, default=FRESH_SEED,
                    help="splitter seed (default 2026 = fresh splits, not the M2 ones)")
    args = ap.parse_args()

    # "all" = every deep-check model in config.LAYER2
    names = list(config.LAYER2) if "all" in args.layer2 else args.layer2
    for name in names:
        run(name, args.folds, args.repeats, args.seed)


if __name__ == "__main__":
    # Fixed random seed, as in ml.repeated_cv
    np.random.seed(config.RANDOM_STATE)
    main()
