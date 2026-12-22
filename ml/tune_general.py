"""B2 (experiment only): the general screening model (Layer 1, BRFSS 2015).

Two questions, answered in ONE run because both need the same slow step
(training the three general ensembles on about 200,000 rows):

1. SMALLER FILE. layer1_general.joblib is about 570 MB, and about 90% of it is the
   three Random Forests (min_samples_leaf=2 grows huge trees on 200,000 rows).
   Can a smaller model keep the same F1 and Brier score?
2. ENSEMBLE GOAL. Can each general ensemble get the highest mean F1 compared with
   its OWN base learners (design B: the single models are always the ensemble's own
   XGBoost, Random Forest and KNN, with the same settings)?

Only the 80% TRAINING set is used (the same 80:20 split as ml.train). The 20% test
set stays locked away for the final check.

Stage 1 (search, one split of the training set: 80% search-train / 20% validation, seed 42)
    a) every setting of every base learner (grids below), SMOTE-Tomek on or off,
       for each disease, with its estimated size in the saved file
    b) ensembles built from each learner's best candidates, with today's meta-learner
    c) the meta-learner settings tuned on the picked ensemble
    The pick is the ensemble with the best validation F1 whose estimated size fits
    the budget (SIZE_BUDGET_MB per disease -> about 100 MB for the whole file).

Stage 2 (confirm, FRESH splits of the training set: 5 folds, seed 2028)
    today's ensemble and the picked ensemble, each with its own three base learners,
    scored on every fold.

Rules, fixed BEFORE running:
    SIZE: the smaller ensemble may replace today's if it is NOT significantly worse
        than today's on F1 or on the Brier score (corrected t-test, p < 0.05).
    GOAL: the picked ensemble has the highest mean F1 of itself and its own three
        base learners, and is not significantly worse than any of them on F1 or Brier.
    Nothing switches automatically.

Diabetes_012 has three classes (none / prediabetes / diabetes): F1 is the macro F1 with
the tuned class weights, ROC-AUC is one-vs-rest, and the Brier score is for
P(prediabetes or diabetes) = 1 - P(none), as in Section 4.6.4. It has no PR-AUC.

    python -m ml.tune_general --check                     (~3 min: the shortcut equals the real classes)
    python -m ml.tune_general --sample 20000              (~10 min: a small dry run of both stages)
    python -m ml.tune_general                             (both stages: about 9 hours, overnight)
    python -m ml.tune_general --stage search              (Stage 1 only: about 5 hours)
    python -m ml.tune_general --stage confirm             (Stage 2 only, from the saved Stage 1: about 4 hours)

A stopped run can be started again with the same command: learner predictions are kept
in ml/models/general_cache/ and are not computed twice.

Nothing existing is changed. Saved models, ml/model_registry.csv and the API are not
touched. Results: ml/reports/general_b2.json (saved after every stage and every fold).
"""
import argparse
import itertools
import json
import time

import numpy as np
from sklearn.metrics import brier_score_loss
from sklearn.model_selection import (RepeatedStratifiedKFold, StratifiedKFold,
                                     cross_val_predict, train_test_split)

from ml import config
from ml.evaluate import classification_metrics
from ml.repeated_cv import METRICS, mean_sd, paired_test
from ml.stacking import StackedEnsemble, best_class_weights, best_threshold
from ml.train import layer1_split
from ml.tune_break import prepare_outer_fold
from ml.tuned_ensemble import TunedStackedEnsemble, make_learner, make_meta, train_rows

SEARCH_SEED = config.RANDOM_STATE        # Stage 1 split
CONFIRM_SEED = 2028                      # Stage 2 splits: fresh
TARGETS = config.BRFSS_TARGETS           # Diabetes_012, HeartDiseaseorAttack, Stroke
LEARNERS = ["xgboost", "random_forest", "knn"]

# Settings tried for each base learner (everything else stays as in config.py)
GRIDS = {
    "xgboost": {"max_depth": [4, 6, 8], "n_estimators": [400, 800]},
    "random_forest": {"min_samples_leaf": [2, 10, 25, 50, 100]},
    "knn": {"n_neighbors": [15, 51, 151]},
}
SMOTE_CHOICES = [True, False]
# Today's general model: config.py settings, every learner on SMOTE-Tomek rows
TODAY = {
    "xgboost": {"settings": {"max_depth": 6, "n_estimators": 400}, "smote": True},
    "random_forest": {"settings": {"min_samples_leaf": 2}, "smote": True},
    "knn": {"settings": {"n_neighbors": 15}, "smote": True},
}
# Meta-learner settings tried on the picked ensemble (today's values are included)
META_GRID = {"num_leaves": [7, 15, 31], "n_estimators": [100, 200, 400],
             "min_child_samples": [50, 200]}
# Ensemble candidates per learner: its best singles by F1, its best that fits the budget, today's
TOP_BY_F1 = 2

# File size. Measured on the saved dev model (layer1_general_dev20000.joblib, joblib compress=3):
# a Random Forest node takes about 18 bytes, a KNN training row about 28 bytes, an out-of-fold
# value about 6 bytes, and XGBoost about 0.35 of its raw size; each meta-learner < 0.5 MB.
RF_BYTES_PER_NODE = 18
KNN_BYTES_PER_ROW = 28
OOF_BYTES_PER_VALUE = 6
XGB_COMPRESSION = 0.35
META_MB = 0.5
SIZE_BUDGET_MB = 33                       # per disease: about 100 MB for the whole file

SIZE_RULE = ("the smaller ensemble may replace today's if it is not significantly worse "
             "than today's on F1 or on the Brier score")
GOAL_RULE = ("the picked ensemble has the highest mean F1 of itself and its own three base "
             "learners, and is not significantly worse than any of them on F1 or Brier")


# ---------------------------------------------------------------- learner versions
def spec_name(learner: str, spec: dict) -> str:
    """A readable, unique name, e.g. 'random_forest min_samples_leaf=25 smote=off'."""
    parts = [learner] + [f"{k}={spec['settings'][k]}" for k in GRIDS[learner]]
    if spec["smote"]:
        parts.append("smote=on")
    else:
        parts.append("smote=off")
    return " ".join(parts)


def parse_spec(name: str) -> tuple:
    """'random_forest min_samples_leaf=25 smote=off' -> ('random_forest', spec)."""
    parts = name.split(" ")
    settings = {}
    smote = False
    for part in parts[1:]:
        key, _, raw = part.partition("=")
        if key == "smote":
            smote = raw == "on"
        else:
            settings[key] = json.loads(raw)
    return parts[0], {"settings": settings, "smote": smote}


def all_versions() -> list:
    """Every (learner, spec) of the grids, today's versions included."""
    versions = []
    for learner in LEARNERS:
        keys = list(GRIDS[learner])
        for values in itertools.product(*GRIDS[learner].values()):
            for smote in SMOTE_CHOICES:
                versions.append((learner, {"settings": dict(zip(keys, values)), "smote": smote}))
    return versions


def today_names() -> list:
    """The names of today's three learner versions, in LEARNERS order."""
    return [spec_name(learner, TODAY[learner]) for learner in LEARNERS]


# ---------------------------------------------------------------- scoring
def is_multiclass(y) -> bool:
    """True for Diabetes_012 (three classes)."""
    return len(np.unique(y)) > 2


def metric_list(multiclass: bool) -> list:
    """The scores kept: as in ml.repeated_cv; Diabetes_012 has no PR-AUC."""
    if multiclass:
        return [m for m in METRICS if m != "pr_auc"]
    return list(METRICS)


def keep(proba: np.ndarray, multiclass: bool) -> np.ndarray:
    """What is stored of a learner's probabilities: P(disease) for a binary target,
    every class for Diabetes_012 (the same columns the meta-learner receives)."""
    if multiclass:
        return proba
    return proba[:, 1]


def decision_rule(y, oof, multiclass: bool):
    """The decision rule from training out-of-fold probabilities only:
    the best-F1 threshold (binary) or the best macro-F1 class weights (Diabetes_012)."""
    if multiclass:
        return best_class_weights(y, oof)
    return best_threshold(y, oof)


def scores(y, p, rule, multiclass: bool) -> dict:
    """The usual scores at the chosen rule. Brier: P(disease), or 1 - P(none) for Diabetes_012."""
    if multiclass:
        m = classification_metrics(y, p, None, rule)
        m["brier"] = round(float(brier_score_loss((y > 0).astype(int), 1 - p[:, 0])), 6)
    else:
        m = classification_metrics(y, np.column_stack([1 - p, p]), rule)
        m["brier"] = round(float(brier_score_loss(y, p)), 6)
    return {k: m[k] for k in metric_list(multiclass)}


def better(a: dict, b: dict) -> bool:
    """True when scores a beat scores b: higher F1, a tie goes to the lower Brier score."""
    if a["f1"] != b["f1"]:
        return a["f1"] > b["f1"]
    return a["brier"] < b["brier"]


# ---------------------------------------------------------------- learner predictions
def learner_size_mb(learner: str, model, scale: float) -> float:
    """Estimated MB of one fitted learner in the saved file, scaled from the search-train
    rows to the full training set (`scale`)."""
    if learner == "random_forest":
        nodes = sum(tree.tree_.node_count for tree in model.estimators_)
        return nodes * RF_BYTES_PER_NODE * scale / 1e6
    if learner == "knn":
        return model[-1].n_samples_fit_ * KNN_BYTES_PER_ROW * scale / 1e6
    # XGBoost: the size depends on the trees, not on the number of rows
    return len(model.get_booster().save_raw()) * XGB_COMPRESSION / 1e6


def learner_run(learner, spec, prepared, multiclass, scale) -> tuple:
    """One learner version on one split: out-of-fold probabilities on the training part
    (the ensemble's 5 inner folds), probabilities on the validation part, estimated MB."""
    oof = None
    for va, data in prepared["inner"]:
        X_rows, y_rows = train_rows(data, spec["smote"])
        model = make_learner(learner, spec["settings"])
        model.fit(X_rows, y_rows)
        p = keep(model.predict_proba(data["valid"]), multiclass)
        if oof is None:
            oof = np.zeros((prepared["n"],) + p.shape[1:])
        oof[va] = p

    # The learner refit on the whole training part, as in the ensemble
    X_rows, y_rows = train_rows(prepared["full"], spec["smote"])
    model = make_learner(learner, spec["settings"])
    model.fit(X_rows, y_rows)
    valid = keep(model.predict_proba(prepared["full"]["valid"]), multiclass)
    return oof, valid, learner_size_mb(learner, model, scale)


def load_cache(path) -> dict:
    """The predictions already computed for this split ({} if none yet)."""
    if not path.exists():
        return {}
    saved = np.load(path)
    return {key: saved[key] for key in saved.files}


def save_cache(path, cache: dict):
    """Keep the predictions of this split on disk (a stopped run resumes from here)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, **cache)


def predictions(names, X_tr, y_tr, X_va, cache_path, multiclass, scale, label) -> dict:
    """{name: (oof, valid, MB)} for these learner versions on one split, from the cache
    where possible. The SMOTE-Tomek folds are only built when something is missing."""
    cache = load_cache(cache_path)
    missing = [n for n in names if n + "|oof" not in cache]
    if missing:
        t0 = time.time()
        info = {"numeric": config.BRFSS_FEATURES, "categorical": [],
                "smote_choices": SMOTE_CHOICES}
        prepared = prepare_outer_fold(info, X_tr, y_tr, X_va)
        print(f"    {label}: folds ready ({time.time() - t0:.0f}s), "
              f"{len(missing)} learner versions to train", flush=True)
        for i, name in enumerate(missing, start=1):
            learner, spec = parse_spec(name)
            oof, valid, mb = learner_run(learner, spec, prepared, multiclass, scale)
            cache[name + "|oof"] = oof
            cache[name + "|valid"] = valid
            cache[name + "|mb"] = np.array(mb)
            save_cache(cache_path, cache)
            print(f"    {label}: {i}/{len(missing)} {name}  (~{mb:.0f} MB, "
                  f"{time.time() - t0:.0f}s)", flush=True)
    return {n: (cache[n + "|oof"], cache[n + "|valid"], float(cache[n + "|mb"])) for n in names}


# ---------------------------------------------------------------- ensembles from predictions
def ensemble_run(names, meta_settings, preds, y_tr, multiclass) -> tuple:
    """The ensemble of these learner versions, built exactly as TunedStackedEnsemble builds it:
    P(validation rows) and its decision rule."""
    oof_table = np.column_stack([preds[n][0] for n in names])
    valid_table = np.column_stack([preds[n][1] for n in names])
    binary = not multiclass

    meta = make_meta(meta_settings, oof_table.shape[1], binary)
    meta.fit(oof_table, y_tr)
    # The ensemble's own out-of-fold probabilities, only to choose its decision rule
    meta_cv = StratifiedKFold(n_splits=config.CV_FOLDS, shuffle=True,
                              random_state=config.RANDOM_STATE + 100)
    oof_meta = make_meta(meta_settings, oof_table.shape[1], binary)
    oof_ensemble = cross_val_predict(oof_meta, oof_table, y_tr, cv=meta_cv, method="predict_proba")
    p = keep(meta.predict_proba(valid_table), multiclass)
    rule = decision_rule(y_tr, keep(oof_ensemble, multiclass), multiclass)
    return p, rule


def ensemble_mb(names, preds, n_rows, multiclass, scale) -> float:
    """Estimated MB of one disease's ensemble in the saved file: learners, the stored
    out-of-fold table and the meta-learner."""
    width = 3 if multiclass else 1
    oof_mb = n_rows * len(names) * width * OOF_BYTES_PER_VALUE * scale / 1e6
    return sum(preds[n][2] for n in names) + oof_mb + META_MB


# ---------------------------------------------------------------- stage 1: search
def search_target(target, X_s, y_s, X_v, y_v, tag, scale) -> dict:
    """Stage 1 for one disease: singles, ensembles, meta-learner, and the pick."""
    multiclass = is_multiclass(y_s)
    names = [spec_name(l, s) for l, s in all_versions()]
    print(f"\n  --- {target}: {len(names)} learner versions", flush=True)
    preds = predictions(names, X_s, y_s, X_v, config.MODELS / "general_cache" / tag / "search"
                        / f"{target}.npz", multiclass, scale, target)

    # a) every learner version as a single model
    singles = {}
    for n in names:
        rule = decision_rule(y_s, preds[n][0], multiclass)
        singles[n] = {"scores": scores(y_v, preds[n][1], rule, multiclass), "mb": preds[n][2]}

    # b) ensembles from each learner's candidates, with today's meta-learner
    pools = []
    for learner in LEARNERS:
        own = [n for n in names if n.startswith(learner + " ")]
        ranked = sorted(own, key=lambda n: -singles[n]["scores"]["f1"])
        small = [n for n in ranked if singles[n]["mb"] <= SIZE_BUDGET_MB * 0.75]
        pool = ranked[:TOP_BY_F1] + small[:1] + [spec_name(learner, TODAY[learner])]
        pools.append(list(dict.fromkeys(pool)))      # drop repeats, keep the order
    combos = list(itertools.product(*pools))
    print(f"    {target}: {len(combos)} ensembles (today's meta-learner)", flush=True)
    t0 = time.time()
    ensembles = []
    for combo in combos:
        p, rule = ensemble_run(combo, {}, preds, y_s, multiclass)
        ensembles.append({"names": list(combo), "meta": {},
                          "scores": scores(y_v, p, rule, multiclass),
                          "mb": ensemble_mb(combo, preds, len(y_s), multiclass, scale)})
    print(f"    {target}: ensembles done ({time.time() - t0:.0f}s)", flush=True)

    # The pick: the best F1 within the size budget (the best overall is kept for the report)
    best_any = ensembles[0]
    best_small = None
    for e in ensembles:
        if better(e["scores"], best_any["scores"]):
            best_any = e
        if e["mb"] <= SIZE_BUDGET_MB:
            if best_small is None or better(e["scores"], best_small["scores"]):
                best_small = e
    if best_small is None:
        best_small = min(ensembles, key=lambda e: e["mb"])
    today = next(e for e in ensembles if e["names"] == today_names())

    # c) the meta-learner settings, on the picked ensemble
    keys = list(META_GRID)
    metas = []
    for values in itertools.product(*META_GRID.values()):
        settings = dict(zip(keys, values))
        p, rule = ensemble_run(best_small["names"], settings, preds, y_s, multiclass)
        metas.append({"meta": settings, "scores": scores(y_v, p, rule, multiclass)})
    picked_meta = metas[0]
    for m in metas:
        if better(m["scores"], picked_meta["scores"]):
            picked_meta = m
    picked = {"names": best_small["names"], "meta": picked_meta["meta"],
              "scores": picked_meta["scores"], "mb": best_small["mb"]}

    print_search(target, names, singles, ensembles, today, best_any, picked)
    return {"multiclass": multiclass, "singles": singles, "ensembles": ensembles,
            "metas": metas, "today": today, "best_any_size": best_any, "picked": picked}


SHOWN = ["f1", "recall", "precision", "roc_auc", "brier"]


def print_row(label, s, mb, mark=" "):
    """One table row: a label, the shown scores and the estimated size."""
    cells = "".join(f"{s[m]:>9.4f}" for m in SHOWN)
    print(f"  {mark} {label:66s}{cells}{mb:>8.0f}")


def print_search(target, names, singles, ensembles, today, best_any, picked):
    """The best 3 versions of each learner, the best ensembles, today's and the pick."""
    print(f"\n  Stage 1 - {target}, validation part   (t = today's version, MB = estimated size)")
    print("  " + " " * 68 + "".join(f"{m:>9s}" for m in SHOWN) + "      MB")
    for learner in LEARNERS:
        own = sorted([n for n in names if n.startswith(learner + " ")],
                     key=lambda n: -singles[n]["scores"]["f1"])
        today_name = spec_name(learner, TODAY[learner])
        for n in own:
            if n in own[:3] or n == today_name:
                mark = "t" if n == today_name else " "
                print_row(n, singles[n]["scores"], singles[n]["mb"], mark)
    print("  ensembles (today's meta-learner), best 3 by F1:")
    for e in sorted(ensembles, key=lambda e: -e["scores"]["f1"])[:3]:
        label = " + ".join(n.replace(" smote=", "/") for n in e["names"])
        print_row(label[:66], e["scores"], e["mb"])
    print_row("today's ensemble", today["scores"], today["mb"], "t")
    print_row("best ensemble of any size", best_any["scores"], best_any["mb"])
    print_row(f"PICKED (within {SIZE_BUDGET_MB} MB, tuned meta {picked['meta']})"[:66],
              picked["scores"], picked["mb"], "*")


def search(X, Y, key, tag, sample) -> dict:
    """Stage 1 for the three diseases on one split of the training set."""
    X_s, X_v, Y_s, Y_v = train_test_split(X, Y, test_size=0.2, stratify=key,
                                          random_state=SEARCH_SEED)
    scale = len(X) / len(X_s)          # search-train rows -> full training rows
    print(f"\n  Stage 1: search-train {len(X_s):,} rows / validation {len(X_v):,} rows", flush=True)
    out = {"split_seed": SEARCH_SEED, "grids": GRIDS, "meta_grid": META_GRID,
           "size_budget_mb": SIZE_BUDGET_MB, "targets": {}}
    for target in TARGETS:
        y_s = Y_s[target].to_numpy().astype(int)
        y_v = Y_v[target].to_numpy().astype(int)
        out["targets"][target] = search_target(target, X_s, y_s, X_v, y_v, tag, scale)
    today_mb = sum(out["targets"][t]["today"]["mb"] for t in TARGETS)
    picked_mb = sum(out["targets"][t]["picked"]["mb"] for t in TARGETS)
    print(f"\n  estimated file size: today's {today_mb:.0f} MB -> picked {picked_mb:.0f} MB "
          f"(today's real file: about 570 MB)")
    out["estimated_mb"] = {"today": round(today_mb), "picked": round(picked_mb)}
    return out


# ---------------------------------------------------------------- stage 2: confirm
def confirm(X, Y, key, picks, tag, folds, repeats, report, save_fn) -> dict:
    """Stage 2: today's and the picked ensemble, each with its own base learners, on fresh splits."""
    cv = RepeatedStratifiedKFold(n_splits=folds, n_repeats=repeats, random_state=CONFIRM_SEED)
    splits = list(cv.split(X, key))
    rounds = {t: [] for t in TARGETS}
    t0 = time.time()
    for i, (tr, va) in enumerate(splits, start=1):
        for target in TARGETS:
            y = Y[target].to_numpy().astype(int)
            multiclass = is_multiclass(y)
            today = today_names()
            tuned = picks[target]["names"]
            needed = list(dict.fromkeys(today + tuned))
            label = f"round {i}/{len(splits)} {target}"
            preds = predictions(needed, X.iloc[tr], y[tr], X.iloc[va],
                                config.MODELS / "general_cache" / tag / "confirm"
                                / f"round{i}_{target}.npz", multiclass, 1.0, label)
            y_tr, y_va = y[tr], y[va]

            this_round = {}
            for role, names, meta in [("today", today, {}),
                                      ("tuned", tuned, picks[target]["meta"])]:
                p, rule = ensemble_run(names, meta, preds, y_tr, multiclass)
                this_round[f"{role}_ensemble"] = scores(y_va, p, rule, multiclass)
                # The ensemble's own base learners, each at its own decision rule
                for learner, n in zip(LEARNERS, names):
                    rule = decision_rule(y_tr, preds[n][0], multiclass)
                    this_round[f"{role}/{learner}"] = scores(y_va, preds[n][1], rule, multiclass)
            rounds[target].append(this_round)
            shown = "  ".join(f"{k} {v['f1']:.4f}" for k, v in this_round.items())
            print(f"    {label}  F1: {shown}  ({time.time() - t0:.0f}s)", flush=True)

        # Save after every round, so a stopped run keeps what it has
        report["stage2_partial"] = {"rounds": rounds, "done": i}
        save_fn(report)

    n_test = len(splits[0][1])
    n_train = len(splits[0][0])
    out = {"folds": folds, "repeats": repeats, "split_seed": CONFIRM_SEED, "targets": {}}
    for target in TARGETS:
        out["targets"][target] = summarise(rounds[target], n_train, n_test)
    return out


def summarise(rounds, n_train, n_test) -> dict:
    """Mean and SD of every score, the paired tests, and both rules for one disease."""
    metrics = list(rounds[0]["today_ensemble"])
    models = {}
    for v in rounds[0]:
        models[v] = {m: mean_sd([r[v][m] for r in rounds]) for m in metrics}
    pairs = [("tuned_ensemble", "today_ensemble")]
    for learner in LEARNERS:
        pairs.append(("tuned_ensemble", f"tuned/{learner}"))
        pairs.append(("today_ensemble", f"today/{learner}"))
    tests = {}
    for a, b in pairs:
        tests[f"{a}_vs_{b}"] = {}
        for m in metrics:
            diffs = [r[a][m] - r[b][m] for r in rounds]
            tests[f"{a}_vs_{b}"][m] = paired_test(diffs, m, n_train, n_test, a)
    rules = {"goal_tuned": goal(models, tests, "tuned"), "goal_today": goal(models, tests, "today"),
             "size": size_rule(tests)}
    return {"models": models, "tests": tests, "rules": rules, "rounds": rounds}


def goal(models, tests, role) -> dict:
    """The break goal for one ensemble ('tuned' or 'today') against its own base learners."""
    ensemble = f"{role}_ensemble"
    group = [ensemble] + [f"{role}/{l}" for l in LEARNERS]
    top = max(group, key=lambda v: models[v]["f1"]["mean"])
    worse = []
    for learner in LEARNERS:
        for m in ["f1", "brier"]:
            verdict = tests[f"{ensemble}_vs_{role}/{learner}"][m]["verdict"]
            if verdict.endswith("significantly worse"):
                worse.append(f"{m} vs {learner}")
    return {"top_mean_f1": top, "significantly_worse": worse,
            "goal_met": top == ensemble and not worse}


def size_rule(tests) -> dict:
    """The size rule: the picked (smaller) ensemble vs today's."""
    pair = tests["tuned_ensemble_vs_today_ensemble"]
    worse = [m for m in ["f1", "brier"] if pair[m]["verdict"] == "tuned_ensemble significantly worse"]
    if worse:
        verdict = "keep today's model"
    else:
        verdict = "candidate: the smaller model may replace today's"
    return {"significantly_worse_on": worse, "verdict": verdict}


def print_confirm(s2):
    """Stage 2 tables, the paired tests on F1 and Brier, and both rules, per disease."""
    for target, s in s2["targets"].items():
        print(f"\n  Stage 2 - {target}: mean +/- SD over {len(s['rounds'])} fresh folds")
        print("  " + f"{'version':24s}" + "".join(f"{m:>17s}" for m in SHOWN))
        for v, ms in s["models"].items():
            cells = [f"{ms[m]['mean']:>10.4f} +/-{ms[m]['sd']:.3f}" for m in SHOWN]
            print("  " + f"{v:24s}" + "".join(cells))
        print("  paired tests   (difference, folds won, corrected t-test p)")
        for key, ms in s["tests"].items():
            first = key.split("_vs_")[0]
            for m in ["f1", "brier"]:
                d = ms[m]
                print(f"    {key:44s} {m:6s} {d['mean_diff']:+.4f}  won {d[first + '_wins']}/"
                      f"{d['rounds']}  p={d['p_value']:.3f}  -> {d['verdict']}")
        r = s["rules"]
        print(f"  goal ({GOAL_RULE}):")
        print(f"    picked ensemble: {r['goal_tuned']}")
        print(f"    today's ensemble: {r['goal_today']}")
        print(f"  size ({SIZE_RULE}): {r['size']}")


# ---------------------------------------------------------------- run
def report_path(tag):
    """The report (a new name; no existing report is overwritten)."""
    return config.REPORTS / f"general_b2{'' if tag == 'full' else '_' + tag}.json"


def run(stage, folds, repeats, sample):
    """Stage 1 and/or Stage 2; the report is saved after each stage."""
    tag = f"dev{sample}" if sample else "full"
    # The same 80:20 split as ml.train; the 20% test part is never used here
    X, X_te, Y, Y_te = layer1_split(sample)
    X = X[config.BRFSS_FEATURES]
    key = Y.astype(str).agg("-".join, axis=1)      # the three labels together, e.g. "2-1-0"
    print(f"\n=== general model: training set {len(X):,} rows; test set of {len(X_te):,} rows "
          f"stays locked", flush=True)

    path = report_path(tag)
    report = {"experiment": "B2: general model - smaller file and the ensemble goal",
              "size_rule": SIZE_RULE, "goal_rule": GOAL_RULE, "today": TODAY,
              "training_rows": len(X)}
    if path.exists():
        report = json.loads(path.read_text())

    def save_fn(rep):
        config.REPORTS.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rep, indent=2, default=float))

    t0 = time.time()
    if stage in ("search", "both"):
        report["stage1"] = search(X, Y, key, tag, sample)
        report["stage1"]["seconds"] = round(time.time() - t0)
        save_fn(report)
        print(f"\n  saved {path.relative_to(config.ROOT)}", flush=True)

    if stage in ("confirm", "both"):
        if "stage1" not in report:
            raise SystemExit("no Stage 1 results yet: run --stage search first")
        picks = {t: report["stage1"]["targets"][t]["picked"] for t in TARGETS}
        print(f"\n  Stage 2: {folds} folds x {repeats} repeat(s) (fresh seed {CONFIRM_SEED})",
              flush=True)
        t1 = time.time()
        s2 = confirm(X, Y, key, picks, tag, folds, repeats, report, save_fn)
        s2["seconds"] = round(time.time() - t1)
        report["stage2"] = s2
        report.pop("stage2_partial", None)
        save_fn(report)
        print_confirm(s2)
        print(f"\n  saved {path.relative_to(config.ROOT)}", flush=True)


# ---------------------------------------------------------------- self-check
def check(sample=15000):
    """Prove the shortcut equals the real classes on a small sample, for the 3-class and a
    binary target: today's settings (vs StackedEnsemble too) and a mixed version."""
    X, _, Y, _ = layer1_split(sample)
    X = X[config.BRFSS_FEATURES]
    key = Y.astype(str).agg("-".join, axis=1)
    X_s, X_v, Y_s, Y_v = train_test_split(X, Y, test_size=0.2, stratify=key,
                                          random_state=SEARCH_SEED)
    mixed = {"xgboost": {"settings": {"max_depth": 4, "n_estimators": 400}, "smote": False},
             "random_forest": {"settings": {"min_samples_leaf": 25}, "smote": False},
             "knn": {"settings": {"n_neighbors": 51}, "smote": True}}
    info = {"numeric": config.BRFSS_FEATURES, "categorical": [], "smote_choices": SMOTE_CHOICES}
    for target in ["Diabetes_012", "Stroke"]:
        y_s = Y_s[target].to_numpy().astype(int)
        multiclass = is_multiclass(y_s)
        prepared = prepare_outer_fold(info, X_s, y_s, X_v)
        for label, specs in [("today", TODAY), ("mixed", mixed)]:
            names = [spec_name(l, specs[l]) for l in LEARNERS]
            preds = {}
            for l, n in zip(LEARNERS, names):
                oof, valid, _ = learner_run(l, specs[l], prepared, multiclass, 1.0)
                preds[n] = (oof, valid, 0.0)
            p_short, rule_short = ensemble_run(names, {}, preds, y_s, multiclass)

            tuned = TunedStackedEnsemble(numeric=config.BRFSS_FEATURES, categorical=[],
                                         learners=specs, verbose=False).fit(X_s, y_s)
            p_tuned = keep(tuned.predict_proba(X_v), multiclass)
            bases = tuned.base_predict_proba(X_v)
            same_bases = all(np.allclose(keep(bases[l], multiclass), preds[n][1])
                             for l, n in zip(LEARNERS, names))
            if multiclass:
                rule_tuned = tuned.class_weights_["stacked_ensemble"]
            else:
                rule_tuned = tuned.thresholds_["stacked_ensemble"]
            line = (f"  {target:13s} {label}: ensemble {np.allclose(p_short, p_tuned)}, "
                    f"base learners {same_bases}, rule {np.allclose(rule_short, rule_tuned)}")
            if label == "today":
                old = StackedEnsemble(numeric=config.BRFSS_FEATURES, categorical=[],
                                      use_resampling=True, verbose=False).fit(X_s, y_s)
                line += f", Tuned == StackedEnsemble {np.allclose(old.predict_proba(X_v), tuned.predict_proba(X_v))}"
            print(line, flush=True)


def main():
    """Read the command-line options and run."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", choices=["search", "confirm", "both"], default="both")
    ap.add_argument("--folds", type=int, default=5, help="Stage 2 folds")
    ap.add_argument("--repeats", type=int, default=1, help="Stage 2 repeats")
    ap.add_argument("--sample", type=int, help="dry run on this many rows (separate report)")
    ap.add_argument("--check", action="store_true", help="only check the code (~3 min)")
    args = ap.parse_args()

    if args.check:
        check()
        return
    run(args.stage, args.folds, args.repeats, args.sample)


if __name__ == "__main__":
    np.random.seed(config.RANDOM_STATE)
    main()
