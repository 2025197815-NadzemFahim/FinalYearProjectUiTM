"""M3 (experiment only): tune the deep-check ensembles with a small grid of settings.

Each disease's ensemble keeps its design (XGBoost + Random Forest + KNN -> LightGBM).
Only a few settings change, each one between its CURRENT value and ONE alternative:

    xgboost.max_depth               6 -> 3     smaller trees (the "xgb_small" idea)
    random_forest.min_samples_leaf  2 -> 10    bigger leaves, smoother probabilities
    knn.n_neighbors                15 -> 45    more neighbours, smoother probabilities
    SMOTE-Tomek                    on -> off   stroke and diabetes only (heart has none)

Heart: 2 x 2 x 2 = 8 versions. Stroke and diabetes: x 2 for SMOTE-Tomek = 16 versions.
The SMOTE-Tomek switch also tests why plain LightGBM ranked people better than the
ensemble in the "pass" experiment: LightGBM had no SMOTE-Tomek, the ensemble did.

    python -m ml.tune_experiment --layer2 heart stroke      (~20 min)
    python -m ml.tune_experiment --layer2 diabetes          (~2 h)

Only the 80% TRAINING set is used (the same 80:20 split as ml.train). The 20% test
set stays locked away, so it can still give an honest final check after CP4.

Two stages, because picking the best of 16 noisy scores always looks a bit too good:
    Stage 1 (search)   every version on the same 5 folds of the training set
                       -> the version with the highest mean F1 is picked
    Stage 2 (confirm)  the picked version against the current settings on 25 FRESH
                       splits of the training set (5 folds x 5 repeats, seed 2027),
                       with the corrected t-test from ml.repeated_cv.
                       Plain LightGBM on the readings is scored too, for reference.

Decision rule, fixed BEFORE running (CV F1 + Brier check):
    the tuned settings are a candidate for CP4 only if
      1) their F1 is significantly better than the current settings (p < 0.05), and
      2) their Brier score is not significantly worse.
    If Stage 1 picks the current settings, nothing is confirmed: keep them.
Nothing switches automatically; the final decision is made at CP4.

Nothing existing is changed: ml/stacking.py, ml/train.py, ml/repeated_cv.py and
ml/pass_experiment.py are only imported. Saved models, ml/model_registry.csv and the
API are not touched. Results go to a NEW name (saved after Stage 1, again after Stage 2):
    ml/reports/layer2_<name>_m3_tuning.json
"""
import argparse
import itertools
import json
import time

import numpy as np
from sklearn.model_selection import RepeatedStratifiedKFold, StratifiedKFold

from ml import config
from ml.evaluate import calibration_metrics, classification_metrics
from ml.pass_experiment import ReadingsLightGBM
from ml.repeated_cv import METRICS, mean_sd, paired_test
from ml.stacking import StackedEnsemble
from ml.train import layer2_split

CONFIRM_SEED = 2027      # Stage 2 splits: fresh, not the Stage 1 folds (seed 42)

# Each setting: the CURRENT value (read from config.py) first, then the one alternative
GRID = {
    ("xgboost", "max_depth"): [config.XGB_PARAMS["max_depth"], 3],
    ("random_forest", "min_samples_leaf"): [config.RF_PARAMS["min_samples_leaf"], 10],
    ("knn", "n_neighbors"): [config.KNN_PARAMS["n_neighbors"], 45],
}
SHORT_NAMES = {"max_depth": "xgb_depth", "min_samples_leaf": "rf_leaf", "n_neighbors": "knn_k"}

DECISION_RULE = ("candidate for CP4 only if the tuned F1 is significantly better than the "
                 "current settings (p < 0.05) AND the tuned Brier is not significantly worse")


# ---------------------------------------------------------------- the versions
def make_versions(spec) -> list:
    """Every combination of the GRID values (and SMOTE-Tomek on/off where the disease
    uses it). The first version is always the current settings."""
    if spec["resample"]:
        smote_choices = [True, False]          # current (on) first
    else:
        smote_choices = [False]                # heart: never resampled

    keys = list(GRID)
    versions = []
    for values in itertools.product(*GRID.values()):
        for smote in smote_choices:
            # {"xgboost": {"max_depth": 3}, "random_forest": {...}, "knn": {...}}
            params = {}
            for (learner, setting), value in zip(keys, values):
                if learner not in params:
                    params[learner] = {}
                params[learner][setting] = value

            # A readable name, e.g. "xgb_depth3 rf_leaf2 knn_k15 smote_off"
            parts = [f"{SHORT_NAMES[setting]}{value}" for (_, setting), value in zip(keys, values)]
            if spec["resample"]:
                if smote:
                    parts.append("smote_on")
                else:
                    parts.append("smote_off")
            versions.append({"name": " ".join(parts), "params": params, "resample": smote})

    # itertools.product starts with every first value, so version 0 is the current setup
    versions[0]["name"] = "current (" + versions[0]["name"] + ")"
    return versions


def make_model(spec, version) -> StackedEnsemble:
    """An untrained ensemble with this version's settings (everything else as usual)."""
    return StackedEnsemble(numeric=spec["numeric"], categorical=spec["categorical"],
                           use_resampling=version["resample"], verbose=False,
                           params=version["params"])


def scores(y_true, proba, threshold) -> dict:
    """The usual scores of one model on one validation part (same as ml.repeated_cv)."""
    m = classification_metrics(y_true, proba, threshold)
    m["brier"] = calibration_metrics(y_true, proba[:, 1])["brier"]
    return {k: m[k] for k in METRICS}


def fit_and_score(spec, version, X_tr, y_tr, X_va, y_va) -> dict:
    """Train one version on X_tr and score it on X_va, at its own tuned threshold."""
    model = make_model(spec, version)
    model.fit(X_tr, y_tr)
    return scores(y_va, model.predict_proba(X_va), model.thresholds_["stacked_ensemble"])


# ---------------------------------------------------------------- stage 1: search
def search(spec, versions, X, y, folds) -> list:
    """Every version on the SAME folds of the training set; returns one row per version."""
    cv = StratifiedKFold(n_splits=folds, shuffle=True, random_state=config.RANDOM_STATE)
    splits = list(cv.split(X, y))

    t0 = time.time()
    rows = []
    for i, version in enumerate(versions, 1):
        fold_scores = []
        for tr, va in splits:
            fold_scores.append(fit_and_score(spec, version, X.iloc[tr], y[tr], X.iloc[va], y[va]))

        # Mean and SD of every score over the folds
        summary = {}
        for m in METRICS:
            summary[m] = mean_sd([s[m] for s in fold_scores])
        rows.append({"name": version["name"], "params": version["params"],
                     "smote_tomek": version["resample"], "scores": summary, "folds": fold_scores})
        print(f"    {i:2d}/{len(versions)}  {version['name']:48s}  F1 {summary['f1']['mean']:.4f}  "
              f"Brier {summary['brier']['mean']:.4f}  ({time.time() - t0:.0f}s)", flush=True)
    return rows


def pick(rows) -> int:
    """Index of the version with the highest mean F1 (a tie goes to the lower Brier)."""
    best = 0
    for i, row in enumerate(rows):
        f1 = row["scores"]["f1"]["mean"]
        best_f1 = rows[best]["scores"]["f1"]["mean"]
        if f1 > best_f1:
            best = i
        elif f1 == best_f1 and row["scores"]["brier"]["mean"] < rows[best]["scores"]["brier"]["mean"]:
            best = i
    return best


def print_search(rows, best):
    """Stage 1 table, best F1 first."""
    shown = ["f1", "recall", "roc_auc", "pr_auc", "brier"]
    print("\n  Stage 1 - mean over the folds, best F1 first   (* = picked, current = today's settings)")
    print("  " + f"{'version':50s}" + "".join(f"{m:>9s}" for m in shown))
    order = sorted(range(len(rows)), key=lambda i: -rows[i]["scores"]["f1"]["mean"])
    for i in order:
        mark = "*" if i == best else " "
        cells = "".join(f"{rows[i]['scores'][m]['mean']:>9.4f}" for m in shown)
        print(f"  {mark} {rows[i]['name']:48s}{cells}")


# ---------------------------------------------------------------- stage 2: confirm
def confirm(spec, current, tuned, X, y, folds, repeats) -> dict:
    """The tuned version against the current one (and plain LightGBM, for reference)
    on fresh repeated-CV splits of the training set, round by round."""
    cv = RepeatedStratifiedKFold(n_splits=folds, n_repeats=repeats, random_state=CONFIRM_SEED)
    total = folds * repeats

    t0 = time.time()
    rounds = []
    for i, (tr, va) in enumerate(cv.split(X, y), 1):
        X_tr, y_tr, X_va, y_va = X.iloc[tr], y[tr], X.iloc[va], y[va]
        this_round = {
            "current": fit_and_score(spec, current, X_tr, y_tr, X_va, y_va),
            "tuned": fit_and_score(spec, tuned, X_tr, y_tr, X_va, y_va),
        }
        # Reference only (not part of the rule): LightGBM on the readings, no base learners
        plain = ReadingsLightGBM(spec).fit(X_tr, y_tr)
        this_round["lightgbm"] = scores(y_va, plain.predict_proba(X_va), plain.threshold_)
        rounds.append(this_round)

        shown = [f"{v} F1 {this_round[v]['f1']:.3f}" for v in this_round]
        print(f"    round {i:2d}/{total}  {'  '.join(shown)}  ({time.time() - t0:.0f}s)", flush=True)

    # Mean and SD of every version, then the paired tests (first minus second)
    n_test = len(y) // folds
    n_train = len(y) - n_test
    summary = {"models": {}, "pairs": {}}
    for v in rounds[0]:
        summary["models"][v] = {}
        for m in METRICS:
            summary["models"][v][m] = mean_sd([r[v][m] for r in rounds])
    for a, b in [("tuned", "current"), ("tuned", "lightgbm"), ("current", "lightgbm")]:
        key = f"{a}_vs_{b}"
        summary["pairs"][key] = {}
        for m in METRICS:
            diffs = [r[a][m] - r[b][m] for r in rounds]
            summary["pairs"][key][m] = paired_test(diffs, m, n_train, n_test, a)
    summary["rounds"] = rounds
    return summary


def apply_rule(s) -> dict:
    """The decision rule fixed in the docstring, applied to the Stage 2 results."""
    vs_current = s["pairs"]["tuned_vs_current"]
    f1_better = vs_current["f1"]["verdict"] == "tuned significantly better"
    brier_ok = vs_current["brier"]["verdict"] != "tuned significantly worse"

    if f1_better and brier_ok:
        verdict = "candidate for CP4 review"
    else:
        verdict = "keep the current settings"
    return {"f1_significantly_better_than_current": f1_better,
            "brier_not_significantly_worse_than_current": brier_ok,
            "verdict": verdict}


def print_confirm(s, rule):
    """Stage 2 table, the paired tests and the decision rule."""
    shown = ["f1", "recall", "roc_auc", "pr_auc", "brier"]
    print("\n  Stage 2 - mean +/- SD over the fresh rounds")
    print("  " + f"{'version':12s}" + "".join(f"{m:>17s}" for m in shown))
    for v, ms in s["models"].items():
        cells = [f"{ms[m]['mean']:>10.4f} +/-{ms[m]['sd']:.3f}" for m in shown]
        print("  " + f"{v:12s}" + "".join(cells))

    print("\n  paired tests   (mean difference, rounds won, corrected t-test p)")
    for key, ms in s["pairs"].items():
        first = key.split("_vs_")[0]
        for m in shown:
            d = ms[m]
            print(f"    {key:20s} {m:8s} {d['mean_diff']:+.4f}  won {d[first + '_wins']:2d}/"
                  f"{d['rounds']}  p={d['p_value']:.3f}  -> {d['verdict']}")

    print(f"\n  decision rule: {DECISION_RULE}")
    for k, v in rule.items():
        print(f"    {k}: {v}")


# ---------------------------------------------------------------- one disease
def save(name, out):
    """Write the report under its NEW name (no existing report is ever overwritten)."""
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    dest = config.REPORTS / f"layer2_{name}_m3_tuning.json"
    dest.write_text(json.dumps(out, indent=2))
    print(f"\n  saved {dest.relative_to(config.ROOT)}")


def run(name, folds, repeats):
    """Stage 1 and Stage 2 for one deep-check disease; saves the report after each stage."""
    spec = config.LAYER2[name]
    versions = make_versions(spec)

    # The same 80:20 split as ml.train; the 20% test part is never used here
    X_tr, X_te, y_tr, y_te = layer2_split(name)
    print(f"\n=== layer2_{name} M3 tuning: {len(versions)} versions | training set "
          f"{len(X_tr):,} rows ({y_tr.mean():.1%} positive); test set of {len(X_te):,} rows "
          f"stays locked")

    # Stage 1: search
    t0 = time.time()
    print(f"\n  Stage 1: every version on the same {folds} folds of the training set")
    rows = search(spec, versions, X_tr, y_tr, folds)
    best = pick(rows)
    print_search(rows, best)

    out = {
        "model": f"layer2_{name}",
        "experiment": "M3: small grid of settings, CV on the training set only",
        "grid": {f"{learner}.{setting}": values for (learner, setting), values in GRID.items()},
        "smote_tomek_tried": spec["resample"],
        "training_rows": len(y_tr),
        "decision_rule": DECISION_RULE,
        "stage1": {"folds": folds, "split_seed": config.RANDOM_STATE, "versions": rows,
                   "picked": rows[best]["name"]},
    }
    save(name, out)

    # Stage 1 picked today's settings: there is nothing to confirm
    if best == 0:
        print("\n  Stage 1 picked the current settings -> keep them (Stage 2 not needed)")
        out["rule_result"] = {"verdict": "keep the current settings",
                              "reason": "Stage 1 picked the current settings"}
        out["seconds"] = round(time.time() - t0)
        save(name, out)
        return

    # Stage 2: confirm the picked version on fresh splits
    print(f"\n  Stage 2: '{rows[best]['name']}' vs current on {folds} folds x {repeats} repeats "
          f"(fresh seed {CONFIRM_SEED})")
    s = confirm(spec, versions[0], versions[best], X_tr, y_tr, folds, repeats)
    rule = apply_rule(s)
    print_confirm(s, rule)

    out["stage2"] = {"folds": folds, "repeats": repeats, "split_seed": CONFIRM_SEED,
                     "tuned": rows[best]["name"], "models": s["models"], "pairs": s["pairs"],
                     "rounds": s["rounds"]}
    out["rule_result"] = rule
    # In the shape ml.experiment --params-file reads (SMOTE-Tomek is listed separately)
    out["tuned_params"] = versions[best]["params"]
    out["tuned_smote_tomek"] = versions[best]["resample"]
    out["seconds"] = round(time.time() - t0)
    save(name, out)


def main():
    """Read the command-line options and tune the chosen diseases."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--layer2", nargs="+", choices=list(config.LAYER2) + ["all"], required=True)
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--repeats", type=int, default=5, help="Stage 2 repeats")
    args = ap.parse_args()

    # "all" = every deep-check model in config.LAYER2
    names = list(config.LAYER2) if "all" in args.layer2 else args.layer2
    for name in names:
        run(name, args.folds, args.repeats)


if __name__ == "__main__":
    # Fixed random seed, as in ml.repeated_cv
    np.random.seed(config.RANDOM_STATE)
    main()
