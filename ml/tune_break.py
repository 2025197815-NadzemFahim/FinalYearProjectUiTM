"""B1 (experiment only): tune the deep-check ensembles AND their single models.

Semester-break goal: the stacking ensemble should be the best model on average.
The design stays the same (XGBoost + Random Forest + KNN -> LightGBM); only
settings change. Four ensembles are covered here (the deep checks):

    heart, heart_reduced, stroke, diabetes

Fairness: if only the ensemble were tuned, it could "win" because its single
models were left weak. So every single model is tuned for its OWN best F1 too,
and the ensemble is compared with those tuned single models (ml.tuned_ensemble).

Only the 80% TRAINING set is used (the same 80:20 split as ml.train). The 20%
test set stays locked away for the final check.

Stage 1 (search, 5 folds of the training set, seed 42 = the M3 folds)
    a) every setting of every base learner (grids below), with SMOTE-Tomek on/off
       where the disease uses it -> each learner's best version as a single model
    b) ensembles built from each learner's best candidates, with today's meta-learner
    c) the meta-learner settings tuned on the best ensemble
    Fast: each learner setting is trained once per fold, and its predictions are
    reused for every ensemble it takes part in (saved in ml/models/break_cache/).

Stage 2 (confirm, 25 FRESH splits of the training set: 5 folds x 5 repeats, seed 2028)
    the tuned ensemble, today's ensemble, the 3 tuned single models and plain
    LightGBM (reference only), trained for real with the classes in ml.tuned_ensemble.

Rules, fixed BEFORE running:
    SUCCESS (the break goal): the tuned ensemble has the highest mean F1 of the
        ensemble and the 3 tuned single models, AND it is not significantly worse
        than any tuned single model on F1 or on the Brier score.
    ADOPTION (as in M3): the tuned ensemble replaces today's ensemble only if its
        F1 is significantly better (p < 0.05) AND its Brier score is not
        significantly worse. Nothing switches automatically.

    python -m ml.tune_break --check                                   (~2 min, checks the code)
    python -m ml.tune_break --models heart heart_reduced stroke       (~1-2 h)
    python -m ml.tune_break --models diabetes                         (several hours: overnight)
    python -m ml.tune_break --models stroke --stage confirm           (Stage 2 again, from the saved Stage 1)

Nothing existing is changed. Saved models, ml/model_registry.csv and the API are not
touched. Results: ml/reports/break_b1_<model>.json (saved after every stage).
"""
import argparse
import itertools
import json
import time

import numpy as np
from sklearn.model_selection import RepeatedStratifiedKFold, StratifiedKFold, cross_val_predict

from ml import config
from ml.evaluate import calibration_metrics, classification_metrics
from ml.experiment import features
from ml.pass_experiment import ReadingsLightGBM
from ml.repeated_cv import METRICS, mean_sd, paired_test
from ml.stacking import StackedEnsemble, best_threshold
from ml.train import layer2_split
from ml.tuned_ensemble import (LEARNERS, SingleModel, TunedStackedEnsemble, fold_data,
                               make_learner, make_meta, train_rows)

SEARCH_SEED = config.RANDOM_STATE      # Stage 1 folds: the same as M3 Stage 1
CONFIRM_SEED = 2028                    # Stage 2 splits: fresh (M3 used 2027)
CACHE = config.MODELS / "break_cache"  # learner predictions, so a stopped run can resume

# The four deep-check ensembles: model name -> (dataset, reading list)
MODELS = {
    "heart": ("heart", "full"),
    "heart_reduced": ("heart", "reduced"),
    "stroke": ("stroke", "full"),
    "diabetes": ("diabetes", "full"),
}

# Settings tried for each base learner (all other settings stay as in config.py)
GRIDS = {
    "xgboost": {"max_depth": [2, 3, 4, 6], "n_estimators": [200, 400, 800],
                "min_child_weight": [1, 5]},
    "random_forest": {"min_samples_leaf": [1, 2, 5, 10, 20], "max_features": ["sqrt", 0.5]},
    "knn": {"n_neighbors": [15, 31, 51, 101, 201], "weights": ["distance", "uniform"]},
}
# The value each grid setting has today when config.py does not set it (library defaults)
LIBRARY_DEFAULTS = {"xgboost": {"min_child_weight": 1}, "random_forest": {"max_features": "sqrt"},
                    "knn": {}}
# Meta-learner settings tried on the best ensemble (today's values are included)
META_GRID = {"num_leaves": [4, 8, 15], "n_estimators": [50, 100, 200, 400],
             "min_child_samples": [10, 20, 50, 100]}

# Today's ensembles: SMOTE-Tomek switch and the settings that differ from config.py
CURRENT = {
    "heart": {"smote": False, "settings": {}},
    "heart_reduced": {"smote": False, "settings": {}},
    # M3 tuning, adopted at CP4 (ml/reports/layer2_stroke_m3_tuning.json)
    "stroke": {"smote": False, "settings": {"random_forest": {"min_samples_leaf": 10}}},
    "diabetes": {"smote": True, "settings": {}},
}

# Ensemble candidates per learner: its best singles by F1, by ROC-AUC, and today's version
TOP_BY_F1 = 3
TOP_BY_ROC = 1

SUCCESS_RULE = ("the tuned ensemble has the highest mean F1 of the ensemble and the 3 tuned "
                "single models, and is not significantly worse than any tuned single model "
                "on F1 or on the Brier score")
ADOPTION_RULE = ("the tuned ensemble replaces today's ensemble only if its F1 is significantly "
                 "better (p < 0.05) and its Brier score is not significantly worse")


# ---------------------------------------------------------------- the model
def model_info(model: str) -> dict:
    """Dataset, reading lists and SMOTE-Tomek choices of one of the four ensembles."""
    disease, role = MODELS[model]
    numeric, categorical = features(disease, role)
    if config.LAYER2[disease]["resample"]:
        smote_choices = [True, False]
    else:
        smote_choices = [False]          # heart: never resampled (about 55/45)
    return {"disease": disease, "role": role, "numeric": numeric,
            "categorical": categorical, "smote_choices": smote_choices}


def full_settings(learner: str, settings: dict) -> dict:
    """`settings` written out in full for every grid key (so names are comparable)."""
    defaults = {}
    params_in_config = {"xgboost": config.XGB_PARAMS, "random_forest": config.RF_PARAMS,
                        "knn": config.KNN_PARAMS}[learner]
    for key in GRIDS[learner]:
        if key in params_in_config:
            defaults[key] = params_in_config[key]
        else:
            defaults[key] = LIBRARY_DEFAULTS[learner][key]
    defaults.update(settings)
    return defaults


def spec_name(learner: str, spec: dict) -> str:
    """A readable, unique name, e.g. 'xgboost max_depth=3 n_estimators=800 min_child_weight=1 smote=off'."""
    settings = full_settings(learner, spec["settings"])
    parts = [learner] + [f"{k}={settings[k]}" for k in GRIDS[learner]]
    if spec["smote"]:
        parts.append("smote=on")
    else:
        parts.append("smote=off")
    return " ".join(parts)


def current_spec(model: str, learner: str) -> dict:
    """Today's spec of one base learner of one ensemble."""
    today = CURRENT[model]
    settings = full_settings(learner, today["settings"].get(learner, {}))
    return {"settings": settings, "smote": today["smote"]}


def all_specs(model: str, learner: str) -> list:
    """Every grid version of one learner (today's version included, listed first)."""
    info = model_info(model)
    keys = list(GRIDS[learner])
    specs = [current_spec(model, learner)]
    seen = {spec_name(learner, specs[0])}
    for values in itertools.product(*GRIDS[learner].values()):
        for smote in info["smote_choices"]:
            spec = {"settings": dict(zip(keys, values)), "smote": smote}
            name = spec_name(learner, spec)
            if name not in seen:
                seen.add(name)
                specs.append(spec)
    return specs


# ---------------------------------------------------------------- scoring
def scores(y_true, p, threshold) -> dict:
    """The usual scores (as in ml.repeated_cv) from P(disease) p at one threshold."""
    proba = np.column_stack([1 - p, p])
    m = classification_metrics(y_true, proba, threshold)
    m["brier"] = calibration_metrics(y_true, p)["brier"]
    return {k: m[k] for k in METRICS}


def summarise_folds(fold_scores: list) -> dict:
    """Mean and SD of every score over the folds."""
    summary = {}
    for m in METRICS:
        summary[m] = mean_sd([s[m] for s in fold_scores])
    return summary


def best_of(rows: list) -> int:
    """Index of the row with the highest mean F1 (a tie goes to the lower Brier score)."""
    best = 0
    for i, row in enumerate(rows):
        f1 = row["scores"]["f1"]["mean"]
        best_f1 = rows[best]["scores"]["f1"]["mean"]
        if f1 > best_f1:
            best = i
        elif f1 == best_f1:
            if row["scores"]["brier"]["mean"] < rows[best]["scores"]["brier"]["mean"]:
                best = i
    return best


# ---------------------------------------------------------------- stage 1: learner predictions
def prepare_outer_fold(info, X_ot, y_ot, X_ov) -> dict:
    """The preprocessed rows of one outer fold: its 5 inner folds and its full training part.

    The inner folds are the ones the ensemble itself uses for its OOF predictions
    (seed 42), with the same SMOTE-Tomek seeds, so the cached predictions equal
    what TunedStackedEnsemble and SingleModel would compute."""
    need_smote = True in info["smote_choices"]
    inner_cv = StratifiedKFold(n_splits=config.CV_FOLDS, shuffle=True,
                               random_state=config.RANDOM_STATE)
    inner = []
    for k, (tr, va) in enumerate(inner_cv.split(X_ot, y_ot), start=1):
        data = fold_data(X_ot.iloc[tr], y_ot[tr], X_ot.iloc[va], info["numeric"],
                         info["categorical"], need_smote, config.MINORITY_RATIO,
                         config.RANDOM_STATE + k)
        inner.append((va, data))
    full = fold_data(X_ot, y_ot, X_ov, info["numeric"], info["categorical"], need_smote,
                     config.MINORITY_RATIO, config.RANDOM_STATE)
    return {"inner": inner, "full": full, "n": len(y_ot)}


def learner_predictions(learner, spec, prepared) -> tuple:
    """One learner version on one outer fold: P(disease) out-of-fold on the outer
    training part, and P(disease) on the outer validation part."""
    oof = np.zeros(prepared["n"])
    for va, data in prepared["inner"]:
        X_rows, y_rows = train_rows(data, spec["smote"])
        model = make_learner(learner, spec["settings"])
        model.fit(X_rows, y_rows)
        oof[va] = model.predict_proba(data["valid"])[:, 1]

    X_rows, y_rows = train_rows(prepared["full"], spec["smote"])
    model = make_learner(learner, spec["settings"])
    model.fit(X_rows, y_rows)
    valid = model.predict_proba(prepared["full"]["valid"])[:, 1]
    return oof, valid


def cache_file(model, fold):
    """Where the predictions of one outer fold are kept."""
    return CACHE / model / f"fold{fold}.npz"


def load_cache(model, fold) -> dict:
    """The predictions already computed for this outer fold ({} if none yet)."""
    path = cache_file(model, fold)
    if not path.exists():
        return {}
    saved = np.load(path)
    return {key: saved[key] for key in saved.files}


def save_cache(model, fold, cache: dict):
    """Keep this outer fold's predictions on disk (a stopped run resumes from here)."""
    path = cache_file(model, fold)
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, **cache)


def compute_predictions(model, info, X, y, outer) -> list:
    """Predictions of every version of every learner, for every outer fold.

    Returns one dict per outer fold: {spec name: (oof, valid)}."""
    versions = []
    for learner in LEARNERS:
        for spec in all_specs(model, learner):
            versions.append((learner, spec))
    print(f"\n  Stage 1a: {len(versions)} learner versions x {len(outer)} folds", flush=True)

    t0 = time.time()
    per_fold = []
    for f, (tr, va) in enumerate(outer, start=1):
        cache = load_cache(model, f)
        missing = [(l, s) for l, s in versions if spec_name(l, s) + "|oof" not in cache]
        if missing:
            prepared = prepare_outer_fold(info, X.iloc[tr], y[tr], X.iloc[va])
            for i, (learner, spec) in enumerate(missing, start=1):
                oof, valid = learner_predictions(learner, spec, prepared)
                name = spec_name(learner, spec)
                cache[name + "|oof"] = oof
                cache[name + "|valid"] = valid
                # Save every few versions, so little is lost if the run stops
                if i % 10 == 0 or i == len(missing):
                    save_cache(model, f, cache)
                    print(f"    fold {f}: {i}/{len(missing)} versions  ({time.time() - t0:.0f}s)",
                          flush=True)
        else:
            print(f"    fold {f}: all versions already in the cache", flush=True)

        fold_preds = {}
        for learner, spec in versions:
            name = spec_name(learner, spec)
            fold_preds[name] = (cache[name + "|oof"], cache[name + "|valid"])
        per_fold.append(fold_preds)
    return per_fold


# ---------------------------------------------------------------- stage 1: search
def score_single(name, per_fold, y, outer) -> dict:
    """One learner version as a single model: threshold from its OOF predictions."""
    fold_scores = []
    for (tr, va), preds in zip(outer, per_fold):
        oof, valid = preds[name]
        threshold = best_threshold(y[tr], oof)
        fold_scores.append(scores(y[va], valid, threshold))
    return {"name": name, "scores": summarise_folds(fold_scores), "folds": fold_scores}


def score_ensemble(names, meta_settings, per_fold, y, outer) -> dict:
    """An ensemble of three learner versions with these meta-learner settings,
    built exactly as TunedStackedEnsemble builds it."""
    fold_scores = []
    for (tr, va), preds in zip(outer, per_fold):
        oof_table = np.column_stack([preds[n][0] for n in names])
        valid_table = np.column_stack([preds[n][1] for n in names])
        y_tr = y[tr]

        meta = make_meta(meta_settings, oof_table.shape[1], binary=True)
        meta.fit(oof_table, y_tr)
        # The ensemble's own OOF probabilities, only to choose its threshold
        meta_cv = StratifiedKFold(n_splits=config.CV_FOLDS, shuffle=True,
                                  random_state=config.RANDOM_STATE + 100)
        oof_meta = make_meta(meta_settings, oof_table.shape[1], binary=True)
        oof_ensemble = cross_val_predict(oof_meta, oof_table, y_tr, cv=meta_cv,
                                         method="predict_proba")
        threshold = best_threshold(y_tr, oof_ensemble[:, 1])
        p = meta.predict_proba(valid_table)[:, 1]
        fold_scores.append(scores(y[va], p, threshold))
    return {"names": list(names), "meta": meta_settings,
            "scores": summarise_folds(fold_scores), "folds": fold_scores}


def candidates(model, learner, singles) -> list:
    """The versions of one learner tried inside ensembles: best by F1, best by ROC-AUC
    and today's version."""
    rows = [r for r in singles if r["name"].startswith(learner + " ")]
    by_f1 = sorted(rows, key=lambda r: -r["scores"]["f1"]["mean"])
    by_roc = sorted(rows, key=lambda r: -r["scores"]["roc_auc"]["mean"])
    picked = [r["name"] for r in by_f1[:TOP_BY_F1]] + [r["name"] for r in by_roc[:TOP_BY_ROC]]
    picked.append(spec_name(learner, current_spec(model, learner)))
    unique = []
    for name in picked:
        if name not in unique:
            unique.append(name)
    return unique


def search(model, info, X, y) -> dict:
    """Stage 1: the best single model of each learner, then the best ensemble."""
    outer = list(StratifiedKFold(n_splits=config.CV_FOLDS, shuffle=True,
                                 random_state=SEARCH_SEED).split(X, y))
    per_fold = compute_predictions(model, info, X, y, outer)

    # a) every learner version as a single model
    names = list(per_fold[0])
    singles = [score_single(n, per_fold, y, outer) for n in names]
    best_singles = {}
    for learner in LEARNERS:
        rows = [r for r in singles if r["name"].startswith(learner + " ")]
        best_singles[learner] = rows[best_of(rows)]["name"]
    print_singles(model, singles, best_singles)

    # b) ensembles from each learner's candidates, with today's meta-learner
    pools = [candidates(model, learner, singles) for learner in LEARNERS]
    combos = list(itertools.product(*pools))
    print(f"\n  Stage 1b: {len(combos)} ensembles (today's meta-learner)", flush=True)
    t0 = time.time()
    ensembles = []
    for i, combo in enumerate(combos, start=1):
        ensembles.append(score_ensemble(combo, {}, per_fold, y, outer))
        if i % 25 == 0 or i == len(combos):
            print(f"    {i}/{len(combos)} ensembles  ({time.time() - t0:.0f}s)", flush=True)
    best_combo = ensembles[best_of(ensembles)]["names"]
    today_names = [spec_name(l, current_spec(model, l)) for l in LEARNERS]
    today = score_ensemble(today_names, {}, per_fold, y, outer)

    # c) the meta-learner settings, on the best ensemble
    keys = list(META_GRID)
    metas = []
    for values in itertools.product(*META_GRID.values()):
        metas.append(score_ensemble(best_combo, dict(zip(keys, values)), per_fold, y, outer))
    best_meta = metas[best_of(metas)]
    print_ensembles(ensembles, metas, today, best_meta)

    return {"folds": config.CV_FOLDS, "split_seed": SEARCH_SEED,
            "grids": GRIDS, "meta_grid": META_GRID,
            "singles": singles, "best_singles": best_singles,
            "ensembles": ensembles, "metas": metas, "today_ensemble": today,
            "picked": {"names": best_meta["names"], "meta": best_meta["meta"],
                       "scores": best_meta["scores"]}}


# ---------------------------------------------------------------- stage 1: printing
SHOWN = ["f1", "recall", "precision", "roc_auc", "pr_auc", "brier"]


def print_row(label, summary, mark=" "):
    """One table row: a label and the mean of each shown score."""
    cells = "".join(f"{summary[m]['mean']:>9.4f}" for m in SHOWN)
    print(f"  {mark} {label:72s}{cells}")


def print_singles(model, singles, best_singles):
    """The 5 best versions of each learner (* = its best, t = today's version)."""
    print("\n  Stage 1a - single models, mean over the folds"
          "   (* = best of its learner, t = today's version)")
    print("  " + " " * 74 + "".join(f"{m:>9s}" for m in SHOWN))
    for learner in LEARNERS:
        rows = [r for r in singles if r["name"].startswith(learner + " ")]
        rows = sorted(rows, key=lambda r: -r["scores"]["f1"]["mean"])
        today = spec_name(learner, current_spec(model, learner))
        shown_names = [r["name"] for r in rows[:5]]
        for r in rows:
            if r["name"] in shown_names or r["name"] == today:
                mark = " "
                if r["name"] == best_singles[learner]:
                    mark = "*"
                elif r["name"] == today:
                    mark = "t"
                print_row(r["name"], r["scores"], mark)


def print_ensembles(ensembles, metas, today, best_meta):
    """The 5 best ensembles, today's ensemble and the tuned meta-learner."""
    print("\n  Stage 1b - ensembles (today's meta-learner), best 5 by F1")
    for r in sorted(ensembles, key=lambda r: -r["scores"]["f1"]["mean"])[:5]:
        print_row(" + ".join(n.split(" smote")[0] for n in r["names"])[:72], r["scores"])
    print_row("today's ensemble", today["scores"], "t")
    print("\n  Stage 1c - meta-learner settings on the best ensemble, best 5 by F1")
    for r in sorted(metas, key=lambda r: -r["scores"]["f1"]["mean"])[:5]:
        mark = "*" if r is best_meta else " "
        print_row(str(r["meta"]), r["scores"], mark)


# ---------------------------------------------------------------- stage 2: confirm
def parse_spec(name: str) -> dict:
    """'xgboost max_depth=3 ... smote=off' -> {"settings": {...}, "smote": False}."""
    parts = name.split(" ")
    settings = {}
    smote = False
    for part in parts[1:]:
        key, _, raw = part.partition("=")
        if key == "smote":
            smote = raw == "on"
            continue
        # Numbers stay numbers; words such as "sqrt" or "uniform" stay text
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        settings[key] = value
    return {"settings": settings, "smote": smote}


def confirm(model, info, X, y, picked, best_singles, folds, repeats) -> dict:
    """Stage 2: every version trained for real on fresh splits of the training set."""
    tuned_specs = {}
    for learner, name in zip(LEARNERS, picked["names"]):
        tuned_specs[learner] = parse_spec(name)
    single_specs = {learner: parse_spec(best_singles[learner]) for learner in LEARNERS}
    today = CURRENT[model]
    reference_spec = {"numeric": info["numeric"], "categorical": info["categorical"]}

    cv = RepeatedStratifiedKFold(n_splits=folds, n_repeats=repeats, random_state=CONFIRM_SEED)
    total = folds * repeats
    t0 = time.time()
    rounds = []
    for i, (tr, va) in enumerate(cv.split(X, y), start=1):
        X_tr, y_tr, X_va, y_va = X.iloc[tr], y[tr], X.iloc[va], y[va]
        this_round = {}

        # The tuned ensemble
        tuned = TunedStackedEnsemble(numeric=info["numeric"], categorical=info["categorical"],
                                     learners=tuned_specs, meta=picked["meta"], verbose=False)
        tuned.fit(X_tr, y_tr)
        this_round["tuned_ensemble"] = scores(y_va, tuned.predict_proba(X_va)[:, 1],
                                              tuned.thresholds_["stacked_ensemble"])

        # Today's ensemble
        current = StackedEnsemble(numeric=info["numeric"], categorical=info["categorical"],
                                  use_resampling=today["smote"], verbose=False,
                                  params=today["settings"])
        current.fit(X_tr, y_tr)
        this_round["today_ensemble"] = scores(y_va, current.predict_proba(X_va)[:, 1],
                                              current.thresholds_["stacked_ensemble"])

        # The tuned single models (taken from the tuned ensemble when it uses the same version)
        base_probas = tuned.base_predict_proba(X_va)
        for learner in LEARNERS:
            if single_specs[learner] == tuned_specs[learner]:
                p = base_probas[learner][:, 1]
                threshold = tuned.thresholds_[learner]
            else:
                single = SingleModel(learner=learner, spec=single_specs[learner],
                                     numeric=info["numeric"], categorical=info["categorical"])
                single.fit(X_tr, y_tr)
                p = single.predict_proba(X_va)[:, 1]
                threshold = single.threshold_
            this_round[learner] = scores(y_va, p, threshold)

        # Reference only (not part of either rule): plain LightGBM on the readings
        plain = ReadingsLightGBM(reference_spec).fit(X_tr, y_tr)
        this_round["lightgbm"] = scores(y_va, plain.predict_proba(X_va)[:, 1], plain.threshold_)
        rounds.append(this_round)

        shown = [f"{v} {this_round[v]['f1']:.3f}" for v in this_round]
        print(f"    round {i:2d}/{total}  F1: {'  '.join(shown)}  ({time.time() - t0:.0f}s)",
              flush=True)

    # Mean and SD of every version, then the paired tests (first minus second)
    n_test = len(y) // folds
    n_train = len(y) - n_test
    out = {"models": {}, "pairs": {}}
    for v in rounds[0]:
        out["models"][v] = {}
        for m in METRICS:
            out["models"][v][m] = mean_sd([r[v][m] for r in rounds])
    pairs = [("tuned_ensemble", "today_ensemble")]
    for learner in LEARNERS + ["lightgbm"]:
        pairs.append(("tuned_ensemble", learner))
        pairs.append(("today_ensemble", learner))
    for a, b in pairs:
        key = f"{a}_vs_{b}"
        out["pairs"][key] = {}
        for m in METRICS:
            diffs = [r[a][m] - r[b][m] for r in rounds]
            out["pairs"][key][m] = paired_test(diffs, m, n_train, n_test, a)
    out["rounds"] = rounds
    out["tuned_specs"] = tuned_specs
    out["single_specs"] = single_specs
    return out


def success(s, ensemble) -> dict:
    """The break goal for one ensemble ('tuned_ensemble' or 'today_ensemble')."""
    f1 = {v: s["models"][v]["f1"]["mean"] for v in [ensemble] + LEARNERS}
    top = max(f1, key=f1.get)
    worse = []
    for learner in LEARNERS:
        for m in ["f1", "brier"]:
            verdict = s["pairs"][f"{ensemble}_vs_{learner}"][m]["verdict"]
            if verdict.endswith("significantly worse"):
                worse.append(f"{m} vs {learner}")
    met = top == ensemble and not worse
    return {"top_mean_f1": top, "significantly_worse": worse, "goal_met": met}


def adoption(s) -> dict:
    """The adoption rule: tuned vs today's ensemble."""
    pair = s["pairs"]["tuned_ensemble_vs_today_ensemble"]
    f1_better = pair["f1"]["verdict"] == "tuned_ensemble significantly better"
    brier_ok = pair["brier"]["verdict"] != "tuned_ensemble significantly worse"
    if f1_better and brier_ok:
        verdict = "candidate: tuned ensemble may replace today's"
    else:
        verdict = "keep today's ensemble"
    return {"f1_significantly_better": f1_better, "brier_not_significantly_worse": brier_ok,
            "verdict": verdict}


def print_confirm(s, rules):
    """Stage 2 table, the important paired tests and both rules."""
    print("\n  Stage 2 - mean +/- SD over the fresh rounds")
    print("  " + f"{'version':16s}" + "".join(f"{m:>17s}" for m in SHOWN))
    for v, ms in s["models"].items():
        cells = [f"{ms[m]['mean']:>10.4f} +/-{ms[m]['sd']:.3f}" for m in SHOWN]
        print("  " + f"{v:16s}" + "".join(cells))
    print("\n  paired tests on F1 and Brier   (difference, rounds won, corrected t-test p)")
    for key, ms in s["pairs"].items():
        first = key.split("_vs_")[0]
        for m in ["f1", "brier"]:
            d = ms[m]
            print(f"    {key:36s} {m:6s} {d['mean_diff']:+.4f}  won {d[first + '_wins']:2d}/"
                  f"{d['rounds']}  p={d['p_value']:.3f}  -> {d['verdict']}")
    print(f"\n  success rule: {SUCCESS_RULE}")
    print(f"    tuned ensemble: {rules['success_tuned']}")
    print(f"    today's ensemble: {rules['success_today']}")
    print(f"  adoption rule: {ADOPTION_RULE}")
    print(f"    {rules['adoption']}")


# ---------------------------------------------------------------- one model
def report_path(model):
    """The report of one model (a new name; no existing report is overwritten)."""
    return config.REPORTS / f"break_b1_{model}.json"


def save(model, out):
    """Write the report (after every stage)."""
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    report_path(model).write_text(json.dumps(out, indent=2))
    print(f"\n  saved {report_path(model).relative_to(config.ROOT)}", flush=True)


def run(model, stage, folds, repeats):
    """Stage 1 and/or Stage 2 for one model; the report is saved after each stage."""
    info = model_info(model)
    # The same 80:20 split as ml.train; the 20% test part is never used here
    X_tr, X_te, y_tr, y_te = layer2_split(info["disease"])
    print(f"\n=== {model}: training set {len(X_tr):,} rows ({y_tr.mean():.1%} positive); "
          f"test set of {len(X_te):,} rows stays locked", flush=True)

    out = {"model": model, "experiment": "B1: tune the ensemble and its single models",
           "success_rule": SUCCESS_RULE, "adoption_rule": ADOPTION_RULE,
           "today": CURRENT[model], "training_rows": len(y_tr)}
    if report_path(model).exists():
        out = json.loads(report_path(model).read_text())

    t0 = time.time()
    if stage in ("search", "both"):
        out["stage1"] = search(model, info, X_tr, y_tr)
        out["stage1"]["seconds"] = round(time.time() - t0)
        save(model, out)

    if stage in ("confirm", "both"):
        if "stage1" not in out:
            raise SystemExit(f"no Stage 1 results for {model}: run --stage search first")
        s1 = out["stage1"]
        print(f"\n  Stage 2: {folds} folds x {repeats} repeats (fresh seed {CONFIRM_SEED})",
              flush=True)
        t1 = time.time()
        s = confirm(model, info, X_tr, y_tr, s1["picked"], s1["best_singles"], folds, repeats)
        rules = {"success_tuned": success(s, "tuned_ensemble"),
                 "success_today": success(s, "today_ensemble"),
                 "adoption": adoption(s)}
        print_confirm(s, rules)
        s["seconds"] = round(time.time() - t1)
        s["folds"] = folds
        s["repeats"] = repeats
        s["split_seed"] = CONFIRM_SEED
        out["stage2"] = s
        out["rules"] = rules
        save(model, out)


# ---------------------------------------------------------------- self-check
def check():
    """Prove the fast Stage 1 shortcut equals the real classes (heart, then stroke
    with SMOTE-Tomek), and that TunedStackedEnsemble equals StackedEnsemble when
    it is given today's settings. Uses outer fold 1 only."""
    for model, smote in [("heart", False), ("stroke", True)]:
        info = model_info(model)
        X, X_te, y, y_te = layer2_split(info["disease"])
        outer = list(StratifiedKFold(n_splits=config.CV_FOLDS, shuffle=True,
                                     random_state=SEARCH_SEED).split(X, y))
        tr, va = outer[0]
        prepared = prepare_outer_fold(info, X.iloc[tr], y[tr], X.iloc[va])
        specs = {learner: {"settings": full_settings(learner, {}), "smote": smote}
                 for learner in LEARNERS}

        # 1) The shortcut vs SingleModel, learner by learner
        cached = {}
        for learner in LEARNERS:
            oof, valid = learner_predictions(learner, specs[learner], prepared)
            cached[learner] = (oof, valid)
            single = SingleModel(learner=learner, spec=specs[learner],
                                 numeric=info["numeric"], categorical=info["categorical"])
            single.fit(X.iloc[tr], y[tr])
            same = np.allclose(single.predict_proba(X.iloc[va])[:, 1], valid)
            same_oof = np.allclose(single.oof_proba_[:, 1], oof)
            print(f"  {model} {learner:13s} shortcut == SingleModel: valid {same}, oof {same_oof}")

        # 2) The shortcut ensemble vs TunedStackedEnsemble vs StackedEnsemble
        tuned = TunedStackedEnsemble(numeric=info["numeric"], categorical=info["categorical"],
                                     learners=specs, verbose=False).fit(X.iloc[tr], y[tr])
        old = StackedEnsemble(numeric=info["numeric"], categorical=info["categorical"],
                              use_resampling=smote, verbose=False).fit(X.iloc[tr], y[tr])
        oof_table = np.column_stack([cached[l][0] for l in LEARNERS])
        valid_table = np.column_stack([cached[l][1] for l in LEARNERS])
        meta = make_meta({}, 3, binary=True).fit(oof_table, y[tr])
        p_short = meta.predict_proba(valid_table)[:, 1]
        p_tuned = tuned.predict_proba(X.iloc[va])[:, 1]
        p_old = old.predict_proba(X.iloc[va])[:, 1]
        print(f"  {model} ensemble: shortcut == Tuned {np.allclose(p_short, p_tuned)}, "
              f"Tuned == StackedEnsemble {np.allclose(p_tuned, p_old)}, "
              f"thresholds {tuned.thresholds_['stacked_ensemble']:.4f} / "
              f"{old.thresholds_['stacked_ensemble']:.4f}")


def main():
    """Read the command-line options and run."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="+", choices=list(MODELS))
    ap.add_argument("--stage", choices=["search", "confirm", "both"], default="both")
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--repeats", type=int, default=5, help="Stage 2 repeats")
    ap.add_argument("--check", action="store_true", help="only check the code (~2 min)")
    args = ap.parse_args()

    if args.check:
        check()
        return
    if not args.models:
        raise SystemExit("give --models (or --check)")
    for model in args.models:
        run(model, args.stage, args.folds, args.repeats)


if __name__ == "__main__":
    np.random.seed(config.RANDOM_STATE)
    main()
