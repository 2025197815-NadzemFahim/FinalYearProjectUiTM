"""Heart calibration (experiment only): does Platt scaling make the heart risk % more accurate?

In Table 4.25 the two heart deep-check models are the least well calibrated
(ECE 0.064 and 0.079). On the test set the highest risks were too low (about
91-93% in groups where everyone had heart disease) and some middle-high risks were
too high. With only 18-19 patients per group this may be chance, so the question
is settled here on repeated cross-validation, not on the test set.

Three versions of the SAME trained ensemble are compared in every round:
    current       today's ensemble, unchanged
    platt         Platt scaling (ml.platt) learned from the meta-learner's
                  out-of-fold probabilities, which fit() already computes to
                  choose the threshold (no extra training)
    platt_nested  Platt scaling learned from out-of-fold probabilities of the
                  WHOLE ensemble: an inner 5-fold split of the round's training
                  part, with one full ensemble per inner fold (5 extra trainings).
                  This also covers the change that comes from refitting the base
                  learners on all the training rows.
The threshold is moved through the same curve, so all three versions flag exactly
the same people: F1, recall, precision, ROC-AUC and PR-AUC cannot change. Only the
percentages change, measured by the Brier score and the ECE.

Data: only the 80% TRAINING set (the same 80:20 split as ml.train), in 25 fresh
splits: 5 folds x 5 repeats, seed 2030 (B1 used 2028, the Stage B check 2029).
The 20% test set and the Iranian data stay locked for the final check.

Rule, fixed BEFORE running (for each heart model on its own):
    A Platt version is adopted only if its Brier score is significantly better than
    today's (p < 0.05, corrected paired t-test). If both versions pass, "platt" (no
    extra training) is chosen, unless "platt_nested" is significantly better than
    "platt". The ECE is reported but not used to decide: with about 147 patients
    per round it is noisy.

    python -m ml.heart_calibration_experiment --check          (~2 min, checks the code)
    python -m ml.heart_calibration_experiment                  (both heart models)

Nothing existing is changed. Saved models, ml/model_registry.csv and the API are not
touched. Results: ml/reports/heart_calibration_experiment.json (saved after each model).
"""
import argparse
import json
import time

import numpy as np
from sklearn.model_selection import RepeatedStratifiedKFold, StratifiedKFold

from ml import config
from ml.evaluate import calibration_metrics, classification_metrics
from ml.experiment import make_model
from ml.platt import PlattCalibrated, fit_platt
from ml.repeated_cv import mean_sd, paired_test
from ml.stacking import best_threshold
from ml.train import layer2_split

CONFIRM_SEED = 2030                    # fresh splits (B1 used 2028, Stage B 2029)
INNER_FOLDS = 5                        # inner split of "platt_nested"
MODELS = {"heart": "full", "heart_reduced": "reduced"}   # model name -> reading list
VERSIONS = ["current", "platt", "platt_nested"]
SHOWN = ["f1", "recall", "precision", "roc_auc", "pr_auc", "brier", "ece", "mean_predicted"]
REPORT = config.REPORTS / "heart_calibration_experiment.json"
RULE = ("a Platt version is adopted only if its Brier score is significantly better than "
        "today's (p < 0.05, corrected paired t-test); if both pass, 'platt' is chosen unless "
        "'platt_nested' is significantly better than 'platt'; the ECE is reported only")


# ---------------------------------------------------------------- the three versions
def train_ensemble(role, X, y):
    """Today's heart ensemble for this reading list (config.py settings), trained on X, y."""
    model = make_model("heart", role, params=None)
    model.fit(X, y)
    return model


def meta_oof(model, y) -> np.ndarray:
    """The meta-learner's out-of-fold P(disease) on the training rows, as fit() computes it."""
    return model._oof_ensemble(model.oof_meta_features_, y)[:, 1]


def nested_oof(role, X, y, folds=INNER_FOLDS) -> np.ndarray:
    """Out-of-fold P(disease) of the WHOLE ensemble on the training rows (inner split)."""
    p = np.zeros(len(y))
    inner = StratifiedKFold(n_splits=folds, shuffle=True, random_state=CONFIRM_SEED)
    for tr, va in inner.split(X, y):
        model = train_ensemble(role, X.iloc[tr], y[tr])
        p[va] = model.predict_proba(X.iloc[va])[:, 1]
    return p


def score(y_true, p, threshold) -> dict:
    """Yes/no scores at the threshold, and the calibration scores of p = P(disease)."""
    proba = np.column_stack([1 - p, p])
    m = classification_metrics(y_true, proba, threshold)
    c = calibration_metrics(y_true, p)
    out = {k: m[k] for k in ["f1", "recall", "precision", "roc_auc", "pr_auc"]}
    # The Brier score is computed here unrounded: the differences can be small
    out["brier"] = float(np.mean((p - y_true) ** 2))
    out["ece"] = c["ece"]
    out["mean_predicted"] = c["mean_predicted"]
    out["rate"] = c["rate"]
    return out


def one_round(role, X_tr, y_tr, X_te, y_te, inner_folds=INNER_FOLDS) -> dict:
    """Train today's ensemble once, put the two Platt versions on top, and score all three."""
    model = train_ensemble(role, X_tr, y_tr)

    # The two Platt versions differ only in where their out-of-fold probabilities come from
    curves = {"platt": fit_platt(meta_oof(model, y_tr), y_tr),
              "platt_nested": fit_platt(nested_oof(role, X_tr, y_tr, inner_folds), y_tr)}

    versions = {"current": model}
    for name, (slope, intercept) in curves.items():
        versions[name] = PlattCalibrated(model, slope, intercept)

    out = {}
    flagged_today = model.predict(X_te)
    for name, version in versions.items():
        p = version.predict_proba(X_te)[:, 1]
        out[name] = score(y_te, p, version.thresholds_["stacked_ensemble"])
        # Moving the threshold through the curve must flag the same people
        out[name]["changed_decisions"] = int((version.predict(X_te) != flagged_today).sum())

    for name, (slope, intercept) in curves.items():
        out[name]["slope"] = round(slope, 4)
        out[name]["intercept"] = round(intercept, 4)
    return out


# ---------------------------------------------------------------- summary and rule
def summarise(rounds, n_train, n_test) -> dict:
    """Mean/SD of every score per version, and the paired tests on the Brier score and ECE."""
    s = {"versions": {}, "tests": {}}
    for v in VERSIONS:
        s["versions"][v] = {}
        for m in SHOWN:
            s["versions"][v][m] = mean_sd([r[v][m] for r in rounds])
    for v in ["platt", "platt_nested"]:
        for key in ["slope", "intercept"]:
            s["versions"][v][key] = mean_sd([r[v][key] for r in rounds])
    s["changed_decisions"] = sum(r[v]["changed_decisions"] for r in rounds for v in VERSIONS)

    pairs = [("platt", "current"), ("platt_nested", "current"), ("platt_nested", "platt")]
    for a, b in pairs:
        key = f"{a}_vs_{b}"
        s["tests"][key] = {}
        for m in ["brier", "ece"]:
            diffs = [r[a][m] - r[b][m] for r in rounds]
            # The ECE is an error like the Brier score (lower is better), so it is tested the same way
            s["tests"][key][m] = paired_test(diffs, "brier", n_train, n_test, a)
    return s


def decide(s) -> dict:
    """Apply the rule fixed in the docstring."""
    passed = []
    for v in ["platt", "platt_nested"]:
        if s["tests"][f"{v}_vs_current"]["brier"]["verdict"] == f"{v} significantly better":
            passed.append(v)

    if not passed:
        choice = "current"
    elif len(passed) == 2:
        nested_better = (s["tests"]["platt_nested_vs_platt"]["brier"]["verdict"]
                         == "platt_nested significantly better")
        if nested_better:
            choice = "platt_nested"
        else:
            choice = "platt"
    else:
        choice = passed[0]
    return {"rule": RULE, "passed": passed, "choice": choice}


def print_summary(name, s, d, rounds):
    """Print the mean +/- SD table, the paired tests and the decision."""
    f1 = s["versions"]["current"]["f1"]["mean"]
    print(f"\n  layer2_{name} - mean +/- SD over {rounds} rounds "
          f"(all versions flag the same people: F1 {f1:.3f}, changed decisions "
          f"{s['changed_decisions']})")
    print(f"  {'version':14s}{'Brier':>18s}{'ECE':>18s}{'mean predicted':>18s}{'slope':>10s}")
    for v in VERSIONS:
        ms = s["versions"][v]
        cells = [f"{ms[m]['mean']:>10.4f} +/-{ms[m]['sd']:.3f}" for m in ["brier", "ece",
                                                                        "mean_predicted"]]
        slope = ms.get("slope", {}).get("mean")
        if slope is None:
            slope_text = "-"
        else:
            slope_text = f"{slope:.2f}"
        print(f"  {v:14s}" + "".join(cells) + f"{slope_text:>10s}")

    print("\n  tests (mean difference, rounds won, corrected t-test p)")
    for key, ms in s["tests"].items():
        a = key.split("_vs_")[0]
        for m in ["brier", "ece"]:
            t = ms[m]
            print(f"    {key:24s} {m:6s} {t['mean_diff']:+.4f}  won {t[a + '_wins']:2d}/"
                  f"{t['rounds']}  p={t['p_value']:.3f}  -> {t['verdict']}")
    print(f"\n  decision: {d['choice']}  (passed: {d['passed'] or 'none'})")


# ---------------------------------------------------------------- run
def run(name, folds, repeats) -> dict:
    """Repeated cross-validation of one heart model on the training set; returns the report."""
    role = MODELS[name]
    X_train, _, y_train, _ = layer2_split("heart")
    cv = RepeatedStratifiedKFold(n_splits=folds, n_repeats=repeats, random_state=CONFIRM_SEED)
    total = folds * repeats
    print(f"\n=== layer2_{name} ({role} readings): {len(y_train):,} training rows, "
          f"{y_train.mean():.1%} with heart disease | {folds} folds x {repeats} repeats = "
          f"{total} rounds, seed {CONFIRM_SEED}")

    t0 = time.time()
    rounds = []
    for i, (tr, te) in enumerate(cv.split(X_train, y_train), 1):
        r = one_round(role, X_train.iloc[tr], y_train[tr], X_train.iloc[te], y_train[te])
        rounds.append(r)
        print(f"    round {i:2d}/{total}  Brier current {r['current']['brier']:.4f}  "
              f"platt {r['platt']['brier']:.4f}  nested {r['platt_nested']['brier']:.4f}  "
              f"slope {r['platt']['slope']:.2f}/{r['platt_nested']['slope']:.2f}  "
              f"({time.time() - t0:.0f}s)", flush=True)

    n_test = len(y_train) // folds
    s = summarise(rounds, n_train=len(y_train) - n_test, n_test=n_test)
    d = decide(s)
    print_summary(name, s, d, total)
    return {"model": f"layer2_{name}", "role": role, "rows": len(y_train), "folds": folds,
            "repeats": repeats, "seed": CONFIRM_SEED, "summary": s, "decision": d,
            "rounds": rounds, "seconds": round(time.time() - t0)}


def save(name, out):
    """Write one model's report into the shared report file (other models are kept)."""
    report = {}
    if REPORT.exists():
        report = json.loads(REPORT.read_text())
    report[name] = out
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2))
    print(f"  saved {REPORT.relative_to(config.ROOT)}")


def check():
    """Quick checks of the code on one split of the training set (writes nothing)."""
    X_train, _, y_train, _ = layer2_split("heart")
    tr, va = next(StratifiedKFold(n_splits=5, shuffle=True,
                                  random_state=CONFIRM_SEED).split(X_train, y_train))
    X_tr, y_tr = X_train.iloc[tr], y_train[tr]
    X_va, y_va = X_train.iloc[va], y_train[va]

    # 1) One ensemble, timed
    t = time.time()
    model = train_ensemble("full", X_tr, y_tr)
    seconds = time.time() - t
    print(f"  1) one heart ensemble trains in {seconds:.1f}s")

    # 2) The recomputed meta-learner OOF gives exactly the threshold that fit() chose
    p_oof = meta_oof(model, y_tr)
    assert best_threshold(y_tr, p_oof) == model.thresholds_["stacked_ensemble"]
    print("  2) meta-learner out-of-fold probabilities reproduce the saved threshold")

    # 3) slope 1, intercept 0 changes nothing
    same = PlattCalibrated(model, 1.0, 0.0)
    assert np.allclose(same.predict_proba(X_va), model.predict_proba(X_va), atol=1e-9)
    assert (same.predict(X_va) == model.predict(X_va)).all()
    print("  3) slope 1 and intercept 0 give the same probabilities and decisions")

    # 4) A real Platt curve: positive slope, same decisions, still probabilities
    slope, intercept = fit_platt(p_oof, y_tr)
    platt = PlattCalibrated(model, slope, intercept)
    q = platt.predict_proba(X_va)
    assert ((q >= 0) & (q <= 1)).all() and np.allclose(q.sum(axis=1), 1)
    assert (platt.predict(X_va) == model.predict(X_va)).all()
    print(f"  4) Platt slope {slope:.3f}, intercept {intercept:.3f}; same people flagged")

    # 5) A full round of the reduced model (inner split included), timed
    t = time.time()
    r = one_round("reduced", X_tr, y_tr, X_va, y_va)
    round_seconds = time.time() - t
    for v in VERSIONS:
        assert r[v]["changed_decisions"] == 0
        assert r[v]["f1"] == r["current"]["f1"] and r[v]["roc_auc"] == r["current"]["roc_auc"]
    briers = "  ".join(f"{v} {r[v]['brier']:.4f}" for v in VERSIONS)
    print(f"  5) one round of the reduced model in {round_seconds:.0f}s: {briers}")

    estimate = 2 * 25 * round_seconds / 60
    print(f"\n  all checks passed. Full run (2 models x 25 rounds): about {estimate:.0f} min")


def main():
    """Read the command-line options and run."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="+", choices=list(MODELS), default=list(MODELS))
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--check", action="store_true", help="only check the code (~2 min)")
    args = ap.parse_args()

    if args.check:
        check()
        return
    for name in args.models:
        out = run(name, args.folds, args.repeats)
        save(name, out)


if __name__ == "__main__":
    np.random.seed(config.RANDOM_STATE)
    main()
