"""Heart experiment B: a 50/50 BLEND of the current no-stress-test model and the combined model.

Why: the combined model (ml/heart_combined_experiment.py, trained on UCI + Iran) fixed the
Iranian patients, including typical angina, but it was slightly worse on the UCI patients,
so it failed its rule. The blend is the middle way:

    blend risk = 0.5 x risk of the UCI-only model + 0.5 x risk of the combined model

The UCI-only part keeps what the model learnt from the UCI hospitals; the combined part
adds what the Iranian patients teach (typical angina is a warning sign). The weight 0.5 is
fixed in advance: it is NOT tuned, because tuning it on these patients would make the
comparison unfair.

The blend's threshold is chosen like every other threshold in this project: the cut-off
with the best F1 on honest predictions of the TRAINING patients only (out-of-fold risks;
the Iranian training patients were never seen by the UCI-only model, so its normal risk
for them is honest too). Test patients are never used to choose anything.

    python -m ml.heart_blend_experiment --cv      the fair comparison, 25 rounds (~6 min)
    python -m ml.heart_blend_experiment --final   build the blend, check it on the test
                                                  patients and save it (~1 min)

Needs data/processed/external/iran_heart.csv (made by: python -m ml.outside_test --prepare).

THE RULE (fixed before running; the same rule as the combined experiment): the blend is a
candidate for the app only if, over the 25 rounds of --cv,
  1. on the Iranian patients it is significantly BETTER than the UCI-only model in
     ROC-AUC and in recall, and
  2. on the UCI patients it is NOT significantly WORSE than the UCI-only model in
     F1-score or in Brier score.
Significant = p < 0.05 in the corrected paired t-test (the same test as ml.repeated_cv).

Fresh splits: --cv uses the NEW seed CV_SEED = 2026 for its 25 rounds (the combined
experiment used 42), so the blend is not judged on the rounds that were already seen.
--final uses the same test patients as the combined experiment (the app's 184 UCI test
patients and the same 61 Iranian ones), so the current, combined and blend models can be
compared side by side. Those test patients were already looked at, so the decision rests
on --cv; --final is a check and the file to keep.

Nothing existing is changed: the API keeps serving the current reduced model. --final
saves the blend as ONE file under a new name in ml/models/registry/ (no row in
ml/model_registry.csv yet). Switching the app to it later would be one line in MODEL_FILES
of backend/app/main.py, plus the new colour-label cut-offs in the app. Reports (new names):
    ml/reports/layer2_heart_reduced_blend_cv.json
    ml/reports/layer2_heart_reduced_blend_final.json
"""
import argparse
import json
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.model_selection import RepeatedStratifiedKFold, train_test_split

from ml import config, registry
from ml.blended_model import BlendedModel
from ml.heart_combined_experiment import (IRAN, METRICS, READINGS, fit, load_both, load_iran,
                                          risk, scores, typical_angina)
from ml.outside_test import MODEL_FILES
from ml.repeated_cv import paired_test
from ml.stacking import best_threshold
from ml.train import layer2_split
from ml.train_tuned import paired_difference

CV_SEED = 2026                     # NEW seed for the --cv splits (the combined experiment used 42)
WEIGHT = 0.5                       # share of the UCI-only model; the combined model gets the rest
MODELS = ["uci_only", "combined", "blend"]


# ---------------------------------------------------------------- the blend
def blend_threshold(uci_only, combined, X_tr, y_tr, from_iran):
    """The blend's threshold, chosen on honest risks of the TRAINING patients only.

    X_tr, y_tr: every training patient (UCI first or mixed, any order);
    from_iran:  True for the training patients that come from Iran."""
    y_tr = np.asarray(y_tr).astype(int)

    # Combined model: its out-of-fold risk for every training patient (the same
    # numbers it used to choose its own threshold)
    p_combined = combined._oof_ensemble(combined.oof_meta_features_, y_tr)[:, 1]

    # UCI-only model: out-of-fold risk for the UCI training patients, and its normal
    # risk for the Iranian training patients (it never saw them, so that is honest)
    p_uci_only = np.empty(len(y_tr))
    uci_rows = ~from_iran
    p_uci_only[uci_rows] = uci_only._oof_ensemble(uci_only.oof_meta_features_, y_tr[uci_rows])[:, 1]
    p_uci_only[from_iran] = uci_only.predict_proba(X_tr[from_iran])[:, 1]

    p_blend = WEIGHT * p_uci_only + (1 - WEIGHT) * p_combined
    return best_threshold(y_tr, p_blend)


def make_blend(uci_only, combined, X_tr, y_tr, from_iran):
    """Put the two trained models together as one BlendedModel with its own threshold."""
    threshold = blend_threshold(uci_only, combined, X_tr, y_tr, from_iran)
    return BlendedModel([uci_only, combined], [WEIGHT, 1 - WEIGHT], threshold,
                        ["reduced heart model, UCI only", "reduced heart model, UCI + Iran"])


# ---------------------------------------------------------------- --cv: the fair comparison
def apply_rule(versus) -> dict:
    """THE RULE from the top of this file: the blend against the UCI-only model."""
    iran = versus[IRAN]
    uci = versus["UCI"]
    checks = {
        "Iran ROC-AUC significantly better": iran["roc_auc"]["verdict"] == "blend significantly better",
        "Iran recall significantly better": iran["recall"]["verdict"] == "blend significantly better",
        "UCI F1 not significantly worse": uci["f1"]["verdict"] != "blend significantly worse",
        "UCI Brier not significantly worse": uci["brier"]["verdict"] != "blend significantly worse",
    }
    if all(checks.values()):
        verdict = "candidate for the app (needs SV approval)"
    else:
        verdict = "keep the current model"
    return {"checks": checks, "verdict": verdict}


def run_cv(folds, repeats):
    """Every round: train the UCI-only model and the combined model on the SAME training
    patients (the UCI-only model leaves out the Iranian ones), build the blend from them,
    then score all three on the UCI test patients and on the Iranian test patients."""
    X, y, source = load_both()
    is_iran = source == IRAN
    print(f"Patients: {len(y)} ({(~is_iran).sum()} UCI, {is_iran.sum()} Iran), "
          f"{y.mean():.1%} with heart disease | {folds} folds x {repeats} repeats, seed {CV_SEED}")

    # Split on source + answer together (e.g. "Iran-1"), so every fold gets the same mix
    groups = pd.Series(source).astype(str) + "-" + pd.Series(y).astype(str)
    cv = RepeatedStratifiedKFold(n_splits=folds, n_repeats=repeats, random_state=CV_SEED)

    t0 = time.time()
    rounds = []
    total = folds * repeats
    for i, (tr, te) in enumerate(cv.split(X, groups), start=1):
        from_iran = is_iran[tr]
        train_uci = tr[~from_iran]               # the training patients from UCI only
        uci_only = fit(X.iloc[train_uci], y[train_uci])
        combined = fit(X.iloc[tr], y[tr])
        blend = make_blend(uci_only, combined, X.iloc[tr], y[tr], from_iran)
        models = {"uci_only": uci_only, "combined": combined, "blend": blend}

        this_round = {}
        for part, mask in [("UCI", ~is_iran[te]), (IRAN, is_iran[te])]:
            idx = te[mask]
            this_round[part] = {}
            for name in MODELS:
                p, threshold = risk(models[name], X.iloc[idx])
                this_round[part][name] = scores(y[idx], p, threshold)
                this_round[part][name]["typical_angina"] = typical_angina(X.iloc[idx], y[idx], p, threshold)
            this_round[part]["blend_threshold"] = blend.thresholds_["stacked_ensemble"]
        rounds.append(this_round)

        uci_f1 = [this_round["UCI"][n]["f1"] for n in ("uci_only", "blend")]
        iran_auc = [this_round[IRAN][n]["roc_auc"] for n in ("uci_only", "blend")]
        print(f"  round {i:2d}/{total}  UCI F1 {uci_f1[0]:.3f} -> {uci_f1[1]:.3f}   "
              f"Iran ROC-AUC {iran_auc[0]:.3f} -> {iran_auc[1]:.3f}  ({time.time() - t0:.0f}s)", flush=True)

    # Mean of each score, and the paired tests per part:
    #   blend vs UCI-only (THE RULE), plus two for information only
    n_test = len(y) // folds
    n_train = len(y) - n_test
    pairs = {"blend_vs_uci_only": ("blend", "uci_only"),
             "blend_vs_combined": ("blend", "combined"),
             "combined_vs_uci_only": ("combined", "uci_only")}
    summary = {}
    tests = {key: {} for key in pairs}
    for part in ("UCI", IRAN):
        summary[part] = {}
        for name in MODELS:
            summary[part][name] = {m: round(float(np.mean([r[part][name][m] for r in rounds])), 4)
                                   for m in METRICS}
            ta = [r[part][name]["typical_angina"] for r in rounds if r[part][name]["typical_angina"]["patients"]]
            summary[part][name]["typical_angina_mean_risk_pct"] = round(float(np.mean([t["mean_risk_pct"] for t in ta])), 1)
            summary[part][name]["typical_angina_caught_pct"] = round(float(np.mean([t["caught_pct"] for t in ta])), 1)
        for key, (a, b) in pairs.items():
            tests[key][part] = {}
            for m in METRICS:
                diffs = [r[part][a][m] - r[part][b][m] for r in rounds]
                tests[key][part][m] = paired_test(diffs, m, n_train, n_test, a)
    rule = apply_rule(tests["blend_vs_uci_only"])

    # Print the result in plain terms
    for part in ("UCI", IRAN):
        print(f"\n== {part} test patients (mean of {total} rounds)")
        print(f"   {'':10s}{'UCI-only':>10s}{'combined':>10s}{'blend':>10s}   blend vs UCI-only")
        for m in METRICS:
            cells = "".join(f"{summary[part][name][m]:>10.3f}" for name in MODELS)
            v = tests["blend_vs_uci_only"][part][m]
            print(f"   {m:10s}{cells}   {v['verdict']} (p = {v['p_value']})")
        risks = " / ".join(f"{summary[part][n]['typical_angina_mean_risk_pct']}%" for n in MODELS)
        caught = " / ".join(f"{summary[part][n]['typical_angina_caught_pct']}%" for n in MODELS)
        print(f"   typical angina with heart disease (UCI-only / combined / blend): "
              f"mean risk {risks}, caught {caught}")
    print("\nTHE RULE (blend against the UCI-only model):")
    for check, passed in rule["checks"].items():
        if passed:
            mark = "yes"
        else:
            mark = "NO "
        print(f"   [{mark}] {check}")
    print(f"   -> {rule['verdict']}")

    report = {
        "test": "repeated CV: reduced heart model, UCI only vs UCI + Iran vs their 50/50 blend",
        "readings": READINGS,
        "patients": {"UCI": int((~is_iran).sum()), "Iran": int(is_iran.sum())},
        "folds": folds,
        "repeats": repeats,
        "cv_seed": CV_SEED,
        "weight_uci_only": WEIGHT,
        "summary": summary,
        "tests": tests,
        "rule": rule,
        "rounds": rounds,
        "seconds": round(time.time() - t0),
    }
    dest = config.REPORTS / "layer2_heart_reduced_blend_cv.json"
    dest.write_text(json.dumps(report, indent=2))
    print(f"\nsaved {dest.relative_to(config.ROOT)}")


# ---------------------------------------------------------------- --final: the blend file
def run_final():
    """Build the blend from the CURRENT app model and a combined model trained on the
    training patients of both sources, check it on the test patients next to the
    current and combined models, and save it as one file under a new name."""
    t0 = time.time()

    # UCI: exactly the 80:20 split the current model was trained with
    X_tr_uci, X_te_uci, y_tr_uci, y_te_uci = layer2_split("heart")
    X_tr_uci = X_tr_uci[READINGS]
    X_te_uci = X_te_uci[READINGS]
    y_tr_uci = np.asarray(y_tr_uci).astype(int)
    y_te_uci = np.asarray(y_te_uci).astype(int)

    # Iran: the same 80:20 split as the combined experiment (stratified, seed 42)
    X_iran, y_iran = load_iran()
    X_tr_iran, X_te_iran, y_tr_iran, y_te_iran = train_test_split(
        X_iran, y_iran, test_size=config.TEST_SIZE, stratify=y_iran, random_state=config.RANDOM_STATE)

    X_tr = pd.concat([X_tr_uci, X_tr_iran], ignore_index=True)
    y_tr = np.concatenate([y_tr_uci, y_tr_iran])
    from_iran = np.concatenate([np.zeros(len(y_tr_uci), dtype=bool), np.ones(len(y_tr_iran), dtype=bool)])
    print(f"Training patients: {len(y_tr_uci)} UCI + {len(y_tr_iran)} Iran = {len(y_tr)} "
          f"({y_tr.mean():.1%} with heart disease)")
    print(f"Test patients:     {len(y_te_uci)} UCI + {len(y_te_iran)} Iran (never used for training)")

    # 1) The current app model (trained on UCI only). Check that its stored training
    #    predictions line up with these training patients: rebuilding its threshold
    #    from them must give the threshold it was saved with.
    current = joblib.load(config.MODELS / MODEL_FILES["layer2_heart_reduced"])
    saved = current.thresholds_["stacked_ensemble"]
    rebuilt = best_threshold(y_tr_uci, current._oof_ensemble(current.oof_meta_features_, y_tr_uci)[:, 1])
    if abs(rebuilt - saved) > 1e-9:
        raise SystemExit(f"the current model's training predictions do not line up "
                         f"(threshold {rebuilt:.4f} rebuilt vs {saved:.4f} saved): stopping")
    print(f"Check: the current model's threshold rebuilt from its training data = {rebuilt:.4f} (same as saved)")

    # 2) Train the combined model (the same recipe as ml.heart_combined_experiment --final)
    combined = fit(X_tr, y_tr)

    # 3) The blend of the two, with its threshold chosen on the training patients only
    blend = make_blend(current, combined, X_tr, y_tr, from_iran)
    threshold = blend.thresholds_["stacked_ensemble"]
    models = {"current": current, "combined": combined, "blend": blend}

    results = {}
    print(f"\n{'test patients':16s}{'model':10s}" + "".join(f"{m:>10s}" for m in METRICS))
    for part, X_te, y_te in [("UCI", X_te_uci, y_te_uci), (IRAN, X_te_iran, y_te_iran)]:
        results[part] = {"patients": int(len(y_te)), "with_disease": int(y_te.sum())}
        risks = {}
        for name, model in models.items():
            p, t = risk(model, X_te)
            risks[name] = (p, t)
            results[part][name] = scores(y_te, p, t)
            results[part][f"{name}_typical_angina"] = typical_angina(X_te, y_te, p, t)
            cells = "".join(f"{results[part][name][m]:>10.3f}" for m in METRICS)
            print(f"{part + f' ({len(y_te)})':16s}{name:10s}{cells}")

        # 95% interval of (blend minus current) on the same resampled patients.
        # The helper comes from ml.train_tuned, so its verdicts say "tuned": that is the blend.
        p_new, t_new = risks["blend"]
        p_old, t_old = risks["current"]
        diff = paired_difference(y_te, (np.column_stack([1 - p_new, p_new]), t_new),
                                 (np.column_stack([1 - p_old, p_old]), t_old),
                                 config.N_BOOTSTRAP, config.RANDOM_STATE)
        for m in diff:
            if isinstance(diff[m], dict):
                diff[m]["verdict"] = diff[m]["verdict"].replace("tuned", "blend")
        results[part]["blend_minus_current"] = diff

    print("\nBlend minus current (95% interval on the same test patients):")
    for part in ("UCI", IRAN):
        for m, d in results[part]["blend_minus_current"].items():
            if isinstance(d, dict):
                low, high = d["diff_ci"]
                print(f"   {part:5s} {m:10s} {low:+.3f} to {high:+.3f}   {d['verdict']}")

    print("\nTypical angina with heart disease:")
    for part in ("UCI", IRAN):
        for name in models:
            t = results[part][f"{name}_typical_angina"]
            if t["patients"]:
                print(f"   {part:5s} {name:9s} {t['patients']} patients, mean risk {t['mean_risk_pct']}%, "
                      f"caught {t['caught_pct']}%")

    # 4) The numbers the app would need for its colour labels (as in disease.dart)
    average = float(y_tr.mean())
    app = {
        "threshold": round(float(threshold), 4),
        "training_average": round(average, 4),
        "low_below_pct": round(min(average, threshold) * 100, 1),
        "high_from_pct": round(max(average, threshold) * 100, 1),
    }
    print(f"\nApp colour labels for the blend: low below {app['low_below_pct']}%, "
          f"high from {app['high_from_pct']}% (threshold {threshold:.3f}, average {average:.1%})")

    # 5) Save as ONE file under a NEW name; nothing that the API or the app uses is changed
    stamp = time.strftime("%Y%m%d-%H%M")
    path = registry.MODEL_DIR / f"layer2_heart_reduced-blend_{registry.ALGORITHM}_uci-iran-v1_{stamp}.joblib"
    if path.exists():
        raise SystemExit(f"{path} already exists: not overwriting it")
    joblib.dump(blend, path, compress=3)

    # Load it back, as the API would, and check it gives the same risks
    again = joblib.load(path)
    if not np.allclose(again.predict_proba(X_te_uci), blend.predict_proba(X_te_uci)):
        raise SystemExit(f"{path} does not give the same risks after loading")
    print(f"\nsaved {registry.rel(path)} (loads back correctly; "
          f"the API still uses {MODEL_FILES['layer2_heart_reduced']})")

    report = {
        "model": "layer2_heart reduced, 50/50 blend of the current model (UCI only) and a UCI + Iran model",
        "readings": READINGS,
        "weight_uci_only": WEIGHT,
        "training_patients": {"UCI": int(len(y_tr_uci)), "Iran": int(len(y_tr_iran))},
        "app_labels": app,
        "results": results,
        "current_model_file": MODEL_FILES["layer2_heart_reduced"],
        "new_model_file": registry.rel(path),
        "seconds": round(time.time() - t0),
    }
    dest = config.REPORTS / "layer2_heart_reduced_blend_final.json"
    dest.write_text(json.dumps(report, indent=2))
    print(f"saved {dest.relative_to(config.ROOT)} ({time.time() - t0:.0f}s)")


def main():
    """Read the command-line options and run the chosen part."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cv", action="store_true", help="the fair comparison (25 rounds)")
    ap.add_argument("--final", action="store_true", help="build, check and save the blend")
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
