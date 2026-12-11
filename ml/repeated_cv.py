"""Repeated cross-validation: a fairer ensemble-vs-single-model comparison on SMALL datasets.

The 80:20 split gives heart only 184 test patients and stroke only 50 stroke
cases, so one lucky or unlucky split can decide which model "wins". Here every
model is trained and tested 25 times (5 folds x 5 repeats), each time on a
different split of the WHOLE dataset, and we report mean +/- SD.

    python -m ml.repeated_cv --layer2 heart stroke      (~5 min)
    python -m ml.repeated_cv --layer2 all               (+ diabetes, ~45 min: ~2 min a round)

Inside every round the full pipeline runs exactly as in training (in-fold
SMOTE-Tomek, out-of-fold meta-features, thresholds chosen from that round's
training data only), so no test patient ever influences its own prediction.

"Is the ensemble really better?" uses the corrected resampled t-test
(Nadeau & Bengio, 2003). Ordinary t-tests on CV folds are over-confident
because the 25 training sets overlap; the correction accounts for that.
p < 0.05 -> the difference is unlikely to be chance.

Results: ml/reports/layer2_<name>_repeated_cv.json (summary + every round).
The saved models in ml/models/ are NOT touched.

--roles compares READING LISTS of the same disease instead (config.LAYER2_ROLES),
e.g. what the stress test adds to the heart model:

    python -m ml.repeated_cv --layer2 heart --roles full reduced     (~4 min)

Every round trains one ensemble per role on the SAME split, so each round gives a
paired difference (full minus reduced) for the same corrected t-test.
Results: ml/reports/layer2_<name>_<role>_vs_<role>_repeated_cv.json
"""
import argparse
import json
import time

import numpy as np
from scipy import stats
from sklearn.model_selection import RepeatedStratifiedKFold

from ml import config
from ml.data import load_layer2
from ml.evaluate import calibration_metrics, classification_metrics
from ml.experiment import features
from ml.stacking import StackedEnsemble

METRICS = ["f1", "recall", "precision", "balanced_accuracy", "roc_auc", "pr_auc", "brier"]
# Higher is better for every metric except the Brier score (an error)
HIGHER_IS_BETTER = {m: m != "brier" for m in METRICS}


def one_round(spec, X_tr, y_tr, X_te, y_te) -> dict:
    """Train the full ensemble on one fold and score it and its 3 base learners."""
    model = StackedEnsemble(numeric=spec["numeric"], categorical=spec["categorical"],
                            use_resampling=spec["resample"], verbose=False)
    model.fit(X_tr, y_tr)

    probas = {"stacked_ensemble": model.predict_proba(X_te)}
    probas.update(model.base_predict_proba(X_te))

    out = {}
    for name, proba in probas.items():
        m = classification_metrics(y_te, proba, model.thresholds_.get(name))
        m["brier"] = calibration_metrics(y_te, proba[:, 1])["brier"]
        out[name] = {k: m[k] for k in METRICS}
    return out


def corrected_ttest(diffs, n_train, n_test) -> float:
    """Two-sided p-value of the Nadeau-Bengio corrected resampled t-test."""
    d = np.asarray(diffs, dtype=float)
    var = d.var(ddof=1)
    # Every round gave the same difference: no spread to test
    if var == 0:
        if d.mean() == 0:
            return 1.0
        else:
            return 0.0

    # The n_test / n_train term widens the variance, because the training sets overlap
    corrected_var = (1 / len(d) + n_test / n_train) * var
    t = d.mean() / np.sqrt(corrected_var)
    return float(2 * stats.t.sf(abs(t), df=len(d) - 1))


def mean_sd(values) -> dict:
    """Mean and SD of one score over the rounds, rounded to 4 decimals."""
    return {"mean": round(float(np.mean(values)), 4),
            "sd": round(float(np.std(values, ddof=1)), 4)}


def paired_test(diffs, metric, n_train, n_test, label) -> dict:
    """Compare model A with model B from their per-round differences (A minus B).

    `label` names A in the result, e.g. "ensemble" -> "ensemble_wins" and
    "ensemble significantly better"."""
    p = corrected_ttest(diffs, n_train, n_test)
    mean = float(np.mean(diffs))

    # Did A win each round, and on average? (the Brier score is an error: lower is better)
    if HIGHER_IS_BETTER[metric]:
        better = [d > 0 for d in diffs]
        a_better = mean > 0
    else:
        better = [d < 0 for d in diffs]
        a_better = mean < 0

    if p >= 0.05:
        verdict = "no significant difference"
    elif a_better:
        verdict = f"{label} significantly better"
    else:
        verdict = f"{label} significantly worse"

    return {"mean_diff": round(mean, 4), f"{label}_wins": int(sum(better)),
            "rounds": len(diffs), "p_value": round(p, 4), "verdict": verdict}


def summarise(rounds, n_train, n_test) -> dict:
    """Mean and SD of every score, and the ensemble-vs-model tests."""
    models = list(rounds[0])
    summary = {"models": {}, "ensemble_vs": {}}

    # Mean and SD of each model's scores over the rounds
    for name in models:
        summary["models"][name] = {}
        for m in METRICS:
            values = [r[name][m] for r in rounds]
            summary["models"][name][m] = mean_sd(values)

    # The ensemble against each base learner (models[0] is the ensemble itself)
    for name in models[1:]:
        summary["ensemble_vs"][name] = {}
        for m in METRICS:
            diffs = [r["stacked_ensemble"][m] - r[name][m] for r in rounds]
            summary["ensemble_vs"][name][m] = paired_test(diffs, m, n_train, n_test, "ensemble")
    return summary


def summarise_roles(rounds, roles, n_train, n_test) -> dict:
    """Mean and SD of every model in every role, and the first role's ensemble
    against each other role's ensemble (e.g. full minus reduced)."""
    first = roles[0]
    summary = {"by_role": {}, "reference_role": first, "versus": {}}

    # Mean and SD of each role's models (the ensemble and its 3 base learners)
    for role in roles:
        summary["by_role"][role] = {}
        for name in rounds[0][role]:
            summary["by_role"][role][name] = {}
            for m in METRICS:
                values = [r[role][name][m] for r in rounds]
                summary["by_role"][role][name][m] = mean_sd(values)

    # The first role's ensemble against each other role's ensemble, round by round
    for role in roles[1:]:
        summary["versus"][role] = {}
        for m in METRICS:
            diffs = [r[first]["stacked_ensemble"][m] - r[role]["stacked_ensemble"][m]
                     for r in rounds]
            summary["versus"][role][m] = paired_test(diffs, m, n_train, n_test, first)
    return summary


def print_summary(title, s):
    """Print the mean +/- SD table and the ensemble-vs-model tests."""
    shown = ["f1", "recall", "roc_auc", "pr_auc", "brier"]
    print(f"\n  {title} - mean +/- SD over the rounds")
    header = f"{'model':18s}" + "".join(f"{m:>17s}" for m in shown)
    print("  " + header)
    for name, ms in s["models"].items():
        cells = [f"{ms[m]['mean']:>10.3f} +/-{ms[m]['sd']:.3f}" for m in shown]
        print("  " + f"{name:18s}" + "".join(cells))

    print("\n  ensemble vs ...   (mean difference, rounds won, corrected t-test p)")
    for name, ms in s["ensemble_vs"].items():
        for m in ["f1", "roc_auc", "pr_auc"]:
            d = ms[m]
            print(f"    vs {name:14s} {m:8s} {d['mean_diff']:+.3f}  won {d['ensemble_wins']:2d}/"
                  f"{d['rounds']}  p={d['p_value']:.3f}  -> {d['verdict']}")


def print_roles_summary(title, s, roles):
    """Print each role's ensemble scores and the first role against the others."""
    shown = ["f1", "recall", "roc_auc", "pr_auc", "brier"]
    print(f"\n  {title} - ensemble, mean +/- SD over the rounds")
    header = f"{'role':18s}" + "".join(f"{m:>17s}" for m in shown)
    print("  " + header)
    for role in roles:
        ms = s["by_role"][role]["stacked_ensemble"]
        cells = [f"{ms[m]['mean']:>10.3f} +/-{ms[m]['sd']:.3f}" for m in shown]
        print("  " + f"{role:18s}" + "".join(cells))

    first = roles[0]
    print(f"\n  {first} vs ...   (mean difference, rounds won, corrected t-test p)")
    for role, ms in s["versus"].items():
        for m in ["f1", "recall", "roc_auc", "pr_auc", "brier"]:
            d = ms[m]
            print(f"    vs {role:14s} {m:8s} {d['mean_diff']:+.3f}  won {d[first + '_wins']:2d}/"
                  f"{d['rounds']}  p={d['p_value']:.3f}  -> {d['verdict']}")


def run(name, folds, repeats):
    """Repeated cross-validation of one deep-check model; saves the report."""
    spec = config.LAYER2[name]
    X, y = load_layer2(name)
    y = y.to_numpy()
    cv = RepeatedStratifiedKFold(n_splits=folds, n_repeats=repeats,
                                 random_state=config.RANDOM_STATE)
    total = folds * repeats
    print(f"\n=== layer2_{name}: {len(X):,} rows, {y.mean():.1%} positive | "
          f"{folds} folds x {repeats} repeats = {total} rounds")

    # Train and score the models once per round
    t0 = time.time()
    rounds = []
    for i, (tr, te) in enumerate(cv.split(X, y), 1):
        rounds.append(one_round(spec, X.iloc[tr], y[tr], X.iloc[te], y[te]))
        e = rounds[-1]["stacked_ensemble"]
        print(f"    round {i:2d}/{total}  ensemble F1 {e['f1']:.3f}  AUC {e['roc_auc']:.3f}  "
              f"({time.time() - t0:.0f}s)", flush=True)

    n_test = len(y) // folds
    s = summarise(rounds, n_train=len(y) - n_test, n_test=n_test)
    print_summary(f"layer2_{name}", s)

    out = {
        "model": f"layer2_{name}",
        "rows": len(y),
        "folds": folds,
        "repeats": repeats,
        "smote_tomek": spec["resample"],
        "models": s["models"],
        "ensemble_vs": s["ensemble_vs"],
        "rounds": rounds,
        "seconds": round(time.time() - t0),
    }
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    dest = config.REPORTS / f"layer2_{name}_repeated_cv.json"
    dest.write_text(json.dumps(out, indent=2))
    print(f"\n  saved {dest.relative_to(config.ROOT)} ({time.time() - t0:.0f}s)")


def role_spec(name, role) -> dict:
    """The readings of one model role ("full" = config.LAYER2), with the disease's rebalancing."""
    numeric, categorical = features(name, role)
    return {"numeric": numeric, "categorical": categorical,
            "resample": config.LAYER2[name]["resample"]}


def compare_roles(name, roles, folds, repeats):
    """Repeated cross-validation of one disease with different reading lists; saves the report.

    Every round trains one ensemble per role on the SAME split, so the rounds are paired."""
    specs = {role: role_spec(name, role) for role in roles}
    X, y = load_layer2(name)
    y = y.to_numpy()
    cv = RepeatedStratifiedKFold(n_splits=folds, n_repeats=repeats,
                                 random_state=config.RANDOM_STATE)
    total = folds * repeats
    print(f"\n=== layer2_{name}, roles {' vs '.join(roles)}: {len(X):,} rows, "
          f"{y.mean():.1%} positive | {folds} folds x {repeats} repeats = {total} rounds")
    for role in roles:
        readings = specs[role]["numeric"] + specs[role]["categorical"]
        print(f"    {role}: {len(readings)} readings {readings}")

    # Train and score one model per role in every round, all on that round's split
    t0 = time.time()
    rounds = []
    for i, (tr, te) in enumerate(cv.split(X, y), 1):
        this_round = {}
        for role in roles:
            this_round[role] = one_round(specs[role], X.iloc[tr], y[tr], X.iloc[te], y[te])
        rounds.append(this_round)

        # Progress: each role's ensemble F1 in this round
        scores = [f"{role} F1 {this_round[role]['stacked_ensemble']['f1']:.3f}" for role in roles]
        print(f"    round {i:2d}/{total}  {'  '.join(scores)}  ({time.time() - t0:.0f}s)",
              flush=True)

    n_test = len(y) // folds
    s = summarise_roles(rounds, roles, n_train=len(y) - n_test, n_test=n_test)
    print_roles_summary(f"layer2_{name}", s, roles)

    out = {
        "model": f"layer2_{name}",
        "roles": roles,
        "readings": {role: specs[role]["numeric"] + specs[role]["categorical"] for role in roles},
        "rows": len(y),
        "folds": folds,
        "repeats": repeats,
        "smote_tomek": config.LAYER2[name]["resample"],
        "reference_role": s["reference_role"],
        "by_role": s["by_role"],
        "versus": s["versus"],
        "rounds": rounds,
        "seconds": round(time.time() - t0),
    }
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    dest = config.REPORTS / f"layer2_{name}_{'_vs_'.join(roles)}_repeated_cv.json"
    dest.write_text(json.dumps(out, indent=2))
    print(f"\n  saved {dest.relative_to(config.ROOT)} ({time.time() - t0:.0f}s)")


def main():
    """Read the command-line options and run the chosen models."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--layer2", nargs="+", choices=list(config.LAYER2) + ["all"], required=True)
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--roles", nargs="+", metavar="ROLE",
                    help="compare reading lists of the same disease, e.g. --roles full reduced")
    args = ap.parse_args()
    if args.roles and len(args.roles) < 2:
        raise SystemExit("--roles needs at least two roles, e.g. --roles full reduced")

    # "all" = every deep-check model in config.LAYER2
    names = list(config.LAYER2) if "all" in args.layer2 else args.layer2
    for name in names:
        if args.roles:
            compare_roles(name, args.roles, args.folds, args.repeats)
        else:
            run(name, args.folds, args.repeats)


if __name__ == "__main__":
    # Fixed random seed, so every run gives the same results
    np.random.seed(config.RANDOM_STATE)
    main()
