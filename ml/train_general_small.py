"""Train the SMALLER general model (Model 1) as a NEW file, and compare it with today's model.

B2 (ml/tune_general.py, report ml/reports/general_b2.json) picked smaller settings for the
three general ensembles. In cross-validation on the training set they kept F1 and gave a
significantly better Brier score for all three diseases. This script builds that model once,
on the full training set, and checks it on people it has never seen, the same way today's
model was checked in Chapter 4.

Today's model (ml/models/layer1_general.joblib, about 570 MB) is NOT retrained, changed or
replaced, and the API keeps using it. Switching needs approval.

Three steps, in this order (a step whose output already exists is skipped):

1. current   Today's model scores the home test set (the same 20% as ml.train) and the
             BRFSS 2023 outside sample (the same 50,000 people as ml.outside_test). Only its
             probabilities are saved (a few MB), so the big file is loaded just once.
             Needs about 5 GB of free memory: stop the backend (uvicorn) and close big apps first.
2. train     The smaller model is trained on the same 80% training set with the B2 picks
             and saved under a NEW name: ml/models/layer1_general_small.joblib.
3. compare   The smaller model gets the same checks as today's model in Chapter 4:
             a) test set: the ensemble and its own three base learners, with 95% bootstrap
                confidence intervals (as ml.train and ml.ci, Tables 4.19-4.24)
             b) calibration: Brier score, ECE and a reliability plot (as ml.calibration, 4.6.4)
             c) the BRFSS 2023 outside test, scored the way the app shows it (as ml.outside_test, 4.6.5)
             d) smaller minus today's on the SAME people (paired bootstrap), on both data sets
             e) file size, loading time, memory and the time for one check
             f) the numbers the app's colour cut-offs would need (mobile/lib/models/disease.dart)

    python -m ml.train_general_small --sample 20000    (dry run, a few minutes: the *_dev20000 files)
    python -m ml.train_general_small                   (all three steps: about 1 to 1.5 hours)
    python -m ml.train_general_small --step compare    (one step only: current, train or compare)

Results (new names; no existing file is overwritten):
    ml/models/layer1_general_small.joblib              the smaller model
    ml/reports/layer1_general_small.json               its own report (like layer1_general.json)
    ml/reports/layer1_general_small_vs_current.json    the side-by-side comparison
    ml/reports/figures/layer1_small_*_reliability.png  and layer1_small_vs_current_*_reliability.png
"""
import argparse
import gc
import json
import time

import joblib
import matplotlib
matplotlib.use("Agg")                    # draw to files, no window
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import psutil
from sklearn.metrics import average_precision_score, f1_score, recall_score, roc_auc_score

from ml import config
from ml.calibration import FIGURES
from ml.calibration import report as calibration_report
from ml.data import prepare_features
from ml.evaluate import calibration_metrics, classification_metrics, decide
from ml.general_model import GeneralModel
from ml.outside_test import PREPARED, score_with_app_colours
from ml.train import evaluate_with_ci, layer1_split
from ml.tune_general import parse_spec
from ml.tuned_ensemble import LEARNERS, TunedStackedEnsemble

TARGETS = config.BRFSS_TARGETS
B2_REPORT = config.REPORTS / "general_b2.json"
CACHE = config.MODELS / "general_cache" / "final"      # today's model's saved probabilities
DIFF_METRICS = ["f1", "recall", "roc_auc", "pr_auc", "brier"]
SHOWN = ["f1", "recall", "precision", "roc_auc", "pr_auc", "brier", "ece"]


# ---------------------------------------------------------------- small helpers
def paths(sample) -> dict:
    """Every file this script reads or writes; dry runs (--sample N) use the *_dev<N> names."""
    suffix = f"_dev{sample}" if sample else ""
    return {
        "suffix": suffix,
        "current": config.MODELS / f"layer1_general{suffix}.joblib",
        "current_report": config.REPORTS / f"layer1_general{suffix}.json",
        "current_cache": CACHE / f"current_predictions{suffix}.npz",
        "small": config.MODELS / f"layer1_general_small{suffix}.joblib",
        "report": config.REPORTS / f"layer1_general_small{suffix}.json",
        "compare": config.REPORTS / f"layer1_general_small_vs_current{suffix}.json",
    }


def rel(path) -> str:
    """A path relative to the repo, for printing."""
    return str(path.relative_to(config.ROOT))


def mb(path) -> float:
    """The size of a file in MB."""
    return round(path.stat().st_size / 1024 ** 2, 1)


def memory_gb() -> float:
    """The memory this Python process uses right now, in GB."""
    return psutil.Process().memory_info().rss / 1024 ** 3


def yes_no(ok: bool) -> str:
    """'yes' or 'NO' for a check that should pass."""
    if ok:
        return "yes"
    else:
        return "NO"


def seconds_per_check(model, X) -> float:
    """How long the model takes to score one person (the median of 20 tries)."""
    times = []
    for i in range(20):
        t = time.perf_counter()
        model.predict_proba(X.iloc[[i]])
        times.append(time.perf_counter() - t)
    return round(float(np.median(times)), 3)


def rule_of(est, name="stacked_ensemble") -> dict:
    """A model's own yes/no rule: a threshold (yes/no diseases) or class weights
    (Diabetes_012), both chosen from the training out-of-fold predictions."""
    threshold = getattr(est, "thresholds_", {}).get(name)
    weights = getattr(est, "class_weights_", {}).get(name)
    if threshold is not None:
        threshold = float(threshold)
    if weights is not None:
        weights = [float(w) for w in weights]
    return {"threshold": threshold, "class_weights": weights}


def load_data(sample) -> dict:
    """The home split (the same 80:20 as ml.train) and the BRFSS 2023 outside sample."""
    X_tr, X_te, Y_tr, Y_te = layer1_split(sample)
    outside = pd.read_csv(PREPARED / "brfss_2023.csv")
    X_out = prepare_features(outside, config.BRFSS_FEATURES, [])
    Y_out = outside[TARGETS].astype(int)
    return {"X_tr": X_tr, "Y_tr": Y_tr, "X_te": X_te, "Y_te": Y_te, "X_out": X_out, "Y_out": Y_out}


def read_picks() -> dict:
    """The B2 picks per disease; stops unless B2 finished and its size rule passed for every disease."""
    if not B2_REPORT.exists():
        raise SystemExit("no B2 report: run python -m ml.tune_general first")
    b2 = json.loads(B2_REPORT.read_text())
    if "stage2" not in b2:
        raise SystemExit("B2 Stage 2 has not finished: run python -m ml.tune_general --stage confirm")

    picks = {}
    for target in TARGETS:
        verdict = b2["stage2"]["targets"][target]["rules"]["size"]["verdict"]
        if not verdict.startswith("candidate"):
            raise SystemExit(f"{target}: B2 kept today's model ({verdict}), so there is nothing to train")
        picked = b2["stage1"]["targets"][target]["picked"]
        learners = {}
        for name in picked["names"]:
            learner, spec = parse_spec(name)
            learners[learner] = spec
        picks[target] = {"names": picked["names"], "learners": learners, "meta": picked["meta"]}
    return picks


# ---------------------------------------------------------------- scoring both models the same way
def home_view(y, proba, rule) -> dict:
    """A model's answers as Chapter 4 scores them: Diabetes_012 as 3 classes (macro F1),
    the others as yes/no. The Brier score is for the % the app shows: P(disease), and for
    Diabetes_012 P(prediabetes or diabetes) = 1 - P(none), as in Section 4.6.4."""
    y = np.asarray(y).astype(int)
    answer = decide(proba, rule["threshold"], rule["class_weights"])
    return {"y": y, "proba": proba, "answer": answer, "risk": 1 - proba[:, 0],
            "sick": (y > 0).astype(int), "multiclass": proba.shape[1] > 2}


def app_view(y, proba, rule) -> dict:
    """A model's answers as the app shows them (Section 4.6.5): every disease as yes/no.
    For Diabetes_012, 'likely' = the model picks prediabetes or diabetes."""
    y = (np.asarray(y) > 0).astype(int)
    answer = decide(proba, rule["threshold"], rule["class_weights"])
    answer = (answer != 0).astype(int)
    risk = 1 - proba[:, 0]
    return {"y": y, "proba": np.column_stack([1 - risk, risk]), "answer": answer, "risk": risk,
            "sick": y, "multiclass": False}


def view_scores(view, idx, metrics) -> dict:
    """The chosen scores of one view on the people idx (all people: idx = None)."""
    if idx is None:
        idx = np.arange(len(view["y"]))
    y = view["y"][idx]
    answer = view["answer"][idx]
    risk = view["risk"][idx]
    average = "macro" if view["multiclass"] else "binary"

    out = {}
    if "f1" in metrics:
        out["f1"] = f1_score(y, answer, average=average, zero_division=0)
    if "recall" in metrics:
        out["recall"] = recall_score(y, answer, average=average, zero_division=0)
    if "roc_auc" in metrics:
        if view["multiclass"]:
            out["roc_auc"] = roc_auc_score(y, view["proba"][idx], multi_class="ovr", average="macro")
        else:
            out["roc_auc"] = roc_auc_score(y, risk)
    # PR-AUC only for yes/no answers (Chapter 4 has none for 3-class Diabetes_012)
    if "pr_auc" in metrics and not view["multiclass"]:
        out["pr_auc"] = average_precision_score(y, risk)
    if "brier" in metrics:
        out["brier"] = float(np.mean((risk - view["sick"][idx]) ** 2))
    return out


def paired_difference(a, b, label_a, metrics=DIFF_METRICS, n_boot=config.N_BOOTSTRAP,
                      seed=config.RANDOM_STATE) -> dict:
    """95% interval of (a minus b) on the SAME resampled people (a paired bootstrap, as in
    ml.train_tuned). If the interval excludes 0 the difference is real; if it includes 0
    it could be noise. Brier is an error, so for Brier a negative difference is better."""
    rng = np.random.default_rng(seed)
    classes = len(np.unique(a["y"]))
    point_a = view_scores(a, None, metrics)
    point_b = view_scores(b, None, metrics)
    diffs = {m: [] for m in point_a}
    kept = 0

    for _ in range(n_boot):
        idx = rng.integers(0, len(a["y"]), len(a["y"]))
        # A class vanished from this resample: its ROC-AUC is undefined, so skip it
        if len(np.unique(a["y"][idx])) < classes:
            continue
        score_a = view_scores(a, idx, metrics)
        score_b = view_scores(b, idx, metrics)
        for m in diffs:
            diffs[m].append(score_a[m] - score_b[m])
        kept += 1

    out = {}
    for m, values in diffs.items():
        low = round(float(np.percentile(values, 2.5)), 4)
        high = round(float(np.percentile(values, 97.5)), 4)
        if m == "brier":
            better = high < 0
            worse = low > 0
        else:
            better = low > 0
            worse = high < 0

        if better:
            verdict = f"{label_a} better"
        elif worse:
            verdict = f"{label_a} worse"
        else:
            verdict = "no clear difference"
        out[m] = {"a": round(point_a[m], 4), "b": round(point_b[m], 4),
                  "diff": round(point_a[m] - point_b[m], 4), "diff_ci": [low, high], "verdict": verdict}
    out["n_boot"] = kept
    return out


def app_numbers(rule, average) -> dict:
    """The numbers disease.dart (RiskCheck) would need for this model, in %: its 'likely'
    point, and the colour cut-offs = the smaller / bigger of the average and that point."""
    if rule["threshold"] is not None:
        threshold = 100 * rule["threshold"]
    else:
        # Diabetes_012: the class-weight rule 100 / (1 + weight of diabetes), as quickDiabetes
        threshold = 100 / (1 + rule["class_weights"][2])
    return {"average": average, "threshold": round(threshold, 2),
            "low_below": round(min(average, threshold), 1), "high_from": round(max(average, threshold), 1)}


def app_scores(y, proba, rule, low_below) -> dict:
    """The outside-test scores of ml.outside_test (quick check), from saved probabilities."""
    view = app_view(y, proba, rule)
    return score_with_app_colours(view["y"], view["risk"], view["answer"], low_below)


def plot_both(target, cal_current, cal_small, dest):
    """One reliability plot with today's and the smaller model on the same test people."""
    points = [b[k] for cal in (cal_current, cal_small) for b in cal["bins"] for k in ("predicted", "actual")]
    top = max(points) * 100 * 1.1

    fig, ax = plt.subplots(figsize=(4.8, 4.8))
    ax.plot([0, top], [0, top], ls="--", color="#B0B0B0", lw=1, label="perfect calibration")
    lines = [("today's model", cal_current, "#5B6770"), ("smaller model", cal_small, "#1FA672")]
    for label, cal, colour in lines:
        pred = [b["predicted"] * 100 for b in cal["bins"]]
        actual = [b["actual"] * 100 for b in cal["bins"]]
        ax.plot(pred, actual, marker="o", ms=5, lw=2, color=colour,
                label=f"{label}: ECE {cal['ece']:.3f}, Brier {cal['brier']:.4f}")
    ax.set(xlim=(0, top), ylim=(0, top), xlabel="Predicted risk (%)", ylabel="Actual rate (%)",
           title=f"Model 1 - {target}: today's vs smaller model")
    ax.title.set_fontsize(9)
    ax.legend(loc="upper left", fontsize=7)
    fig.tight_layout()
    fig.savefig(dest, dpi=150)
    plt.close(fig)


# ---------------------------------------------------------------- step 1: today's model
def step_current(p, data):
    """Step 1: today's model scores the home test set and BRFSS 2023; its probabilities are saved."""
    if p["current_cache"].exists():
        print(f"\n[1/3] today's model: already done ({rel(p['current_cache'])})")
        return

    print(f"\n[1/3] today's model ({p['current'].name}, {mb(p['current']):.0f} MB): loading "
          f"(about 4 GB in memory for the full model) ...", flush=True)
    before = memory_gb()
    t0 = time.time()
    model = joblib.load(p["current"])
    load_seconds = time.time() - t0
    used = memory_gb() - before
    print(f"  loaded in {load_seconds:.0f}s, using about {used:.1f} GB of memory", flush=True)

    arrays = {}
    rules = {}
    for target, est in zip(TARGETS, model.estimators_):
        t = time.time()
        arrays[f"home_{target}"] = est.predict_proba(data["X_te"])
        arrays[f"outside_{target}"] = est.predict_proba(data["X_out"])
        rules[target] = rule_of(est)
        print(f"  {target}: scored {len(data['X_te']):,} test + {len(data['X_out']):,} BRFSS 2023 "
              f"people ({time.time() - t:.0f}s)", flush=True)

    info = {"model_file": p["current"].name, "file_mb": mb(p["current"]),
            "load_seconds": round(load_seconds), "memory_gb": round(used, 2),
            "seconds_per_check": seconds_per_check(model, data["X_te"]), "rules": rules}
    CACHE.mkdir(parents=True, exist_ok=True)
    np.savez(p["current_cache"], info=json.dumps(info), **arrays)
    print(f"  saved {rel(p['current_cache'])} (today's model itself is not changed)")

    # Give the memory back before the next step
    del model
    gc.collect()


# ---------------------------------------------------------------- step 2: the smaller model
def step_train(p, data, picks):
    """Step 2: train the smaller model on the 80% training set and save it under a NEW name."""
    if p["small"].exists():
        print(f"\n[2/3] smaller model: already trained ({rel(p['small'])})")
        return

    print(f"\n[2/3] smaller model: training on {len(data['X_tr']):,} people "
          f"(the same 80% as today's model)")
    for target in TARGETS:
        print(f"  {target}: " + " + ".join(picks[target]["names"]) + f" -> LightGBM {picks[target]['meta']}")

    ensembles = []
    for target in TARGETS:
        ensemble = TunedStackedEnsemble(numeric=config.BRFSS_FEATURES, categorical=[],
                                        learners=picks[target]["learners"], meta=picks[target]["meta"])
        ensembles.append(ensemble)
    model = GeneralModel(ensembles, targets=TARGETS)

    t0 = time.time()
    model.fit(data["X_tr"], data["Y_tr"][TARGETS].to_numpy())
    model.train_seconds_ = round(time.time() - t0)

    joblib.dump(model, p["small"], compress=3)
    print(f"\n  saved {rel(p['small'])}: {mb(p['small']):.0f} MB "
          f"(training took {model.train_seconds_ / 60:.0f} min)")

    # The saved file must give exactly the same probabilities as the model in memory
    loaded = joblib.load(p["small"])
    rows = data["X_te"].iloc[:2000]
    same = all(np.array_equal(a, b) for a, b in zip(model.predict_proba(rows), loaded.predict_proba(rows)))
    print(f"  the saved file gives the same probabilities as the trained model: {yes_no(same)}")

    # The API reads one probability array per disease from one predict_proba call
    shapes = [proba.shape[1] for proba in loaded.predict_proba(rows.iloc[:1])]
    print(f"  one predict_proba call gives {len(shapes)} arrays with {shapes} classes "
          f"(the API expects [3, 2, 2]): {yes_no(shapes == [3, 2, 2])}")


# ---------------------------------------------------------------- step 3: the comparison
def check_current(p, target, scores_now):
    """Today's saved probabilities must reproduce its saved report (same split, same model)."""
    if not p["current_report"].exists():
        print(f"    (no {p['current_report'].name} to compare against)")
        return None
    saved = json.loads(p["current_report"].read_text())["results"][target]["stacked_ensemble"]["f1"]
    same = scores_now["f1"] == saved
    print(f"    today's model reproduces its saved test-set F1 ({saved}): {yes_no(same)}")
    return same


def step_compare(p, data, picks):
    """Step 3: check the smaller model as Chapter 4 did, and compare it with today's model."""
    if not p["current_cache"].exists():
        raise SystemExit("today's probabilities are missing: run --step current first")
    if not p["small"].exists():
        raise SystemExit("the smaller model is missing: run --step train first")
    FIGURES.mkdir(parents=True, exist_ok=True)
    cache = np.load(p["current_cache"])
    current_info = json.loads(cache["info"].item())

    print(f"\n[3/3] comparison: loading {p['small'].name} ...", flush=True)
    before = memory_gb()
    t0 = time.time()
    model = joblib.load(p["small"])
    small_info = {"model_file": p["small"].name, "file_mb": mb(p["small"]),
                  "load_seconds": round(time.time() - t0), "memory_gb": round(memory_gb() - before, 2),
                  "seconds_per_check": seconds_per_check(model, data["X_te"]),
                  "train_seconds": getattr(model, "train_seconds_", None)}
    print(f"  loaded in {small_info['load_seconds']}s, using about {small_info['memory_gb']:.1f} GB of memory")

    own = {"results": {}, "confidence_intervals": {}, "brier_vs_own_learners": {}, "calibration": {},
           "outside_test": {}, "app_numbers": {}}
    side = {}
    for target, est in zip(TARGETS, model.estimators_):
        print(f"\n================================ {target} ================================", flush=True)
        y_te = data["Y_te"][target].to_numpy()
        y_out = data["Y_out"][target].to_numpy()
        small_rule = rule_of(est)
        current_rule = current_info["rules"][target]
        small_home = est.predict_proba(data["X_te"])
        current_home = cache[f"home_{target}"]

        # a) Test set: the ensemble and its own three base learners, 95% CIs (as ml.train)
        results, ci = evaluate_with_ci(f"layer1_general_small -> {target}", est, data["X_te"], y_te)
        own["results"][target] = results
        own["confidence_intervals"][target] = ci

        # Design B: the ensemble's Brier against each of its own base learners
        bases = est.base_predict_proba(data["X_te"])
        brier_vs_own = {}
        for name in LEARNERS:
            d = paired_difference(home_view(y_te, small_home, small_rule),
                                  home_view(y_te, bases[name], rule_of(est, name)), "ensemble", ["brier"])
            brier_vs_own[name] = d["brier"]
        own["brier_vs_own_learners"][target] = brier_vs_own
        print("\n  ensemble minus its own learner, Brier (95% CI):")
        for name, d in brier_vs_own.items():
            print(f"    vs {name:14s} {d['diff']:+.4f}  CI {d['diff_ci'][0]:+.4f}..{d['diff_ci'][1]:+.4f}  "
                  f"({d['verdict']})")

        # b) Calibration (as ml.calibration): the smaller model's plot, then both on one plot
        cal_small = calibration_report(f"layer1_small_{target}{p['suffix']}",
                                       f"Smaller Model 1 - {target}", y_te, small_home)
        cal_current = calibration_metrics((y_te > 0).astype(int), 1 - current_home[:, 0])
        both = FIGURES / f"layer1_small_vs_current_{target}{p['suffix']}_reliability.png"
        plot_both(target, cal_current, cal_small, both)
        print(f"    plot of both models: {rel(both)}")
        own["calibration"][target] = cal_small

        # Today's model on the same test people, from its saved probabilities
        current_scores = classification_metrics(y_te, current_home, current_rule["threshold"],
                                                current_rule["class_weights"])
        reproduced = check_current(p, target, current_scores)

        # c) Outside test, scored the way the app shows it (as ml.outside_test --quick)
        average = round(100 * float((data["Y_tr"][target] > 0).mean()), 2)
        numbers = {"current": app_numbers(current_rule, average), "small": app_numbers(small_rule, average)}
        small_out = est.predict_proba(data["X_out"])
        current_out = cache[f"outside_{target}"]
        outside = {}
        for label, home_p, out_p, rule in [("current", current_home, current_out, current_rule),
                                           ("small", small_home, small_out, small_rule)]:
            low_below = numbers[label]["low_below"]
            outside[label] = {"home": app_scores(y_te, home_p, rule, low_below),
                              "outside": app_scores(y_out, out_p, rule, low_below)}
        own["outside_test"][target] = {"source": "BRFSS 2023", **outside["small"]}
        own["app_numbers"][target] = numbers["small"]

        # d) Smaller minus today's on the SAME people (paired bootstrap)
        print("\n  smaller minus today's (paired bootstrap) ...", flush=True)
        diff_home = paired_difference(home_view(y_te, small_home, small_rule),
                                      home_view(y_te, current_home, current_rule), "smaller")
        diff_out = paired_difference(app_view(y_out, small_out, small_rule),
                                     app_view(y_out, current_out, current_rule), "smaller")

        small_scores = dict(results["stacked_ensemble"], brier=cal_small["brier"], ece=cal_small["ece"])
        current_scores.update(brier=cal_current["brier"], ece=cal_current["ece"])
        side[target] = {
            "test_set": {"current": current_scores, "small": small_scores,
                         "small_minus_current": diff_home,
                         "current_reproduces_saved_report": reproduced},
            "brfss_2023": {"current": outside["current"], "small": outside["small"],
                           "small_minus_current": diff_out},
            "calibration": {"current": cal_current, "small": cal_small},
            "app_numbers": numbers,
            "rules": {"current": current_rule, "small": small_rule},
        }
        print_target(target, side[target])

    # Save both reports (new names)
    report = {
        "model": "layer1_general_small",
        "built_from": f"B2 picks in {rel(B2_REPORT)}",
        "settings": {t: {"learners": picks[t]["learners"], "meta": picks[t]["meta"]} for t in TARGETS},
        "rows_train": len(data["X_tr"]),
        "rows_test": len(data["X_te"]),
        "rows_brfss_2023": len(data["X_out"]),
        "features": config.BRFSS_FEATURES,
        "targets": TARGETS,
        "classes": {t: e.classes_.tolist() for t, e in zip(TARGETS, model.estimators_)},
        **own,
        "file": small_info,
    }
    p["report"].write_text(json.dumps(report, indent=2, default=float))
    comparison = {"current": current_info, "small": small_info, "targets": side}
    p["compare"].write_text(json.dumps(comparison, indent=2, default=float))
    print_summary(current_info, small_info, side, own)
    print(f"\n  saved {rel(p['report'])}")
    print(f"  saved {rel(p['compare'])}")


# ---------------------------------------------------------------- printing
def print_target(target, s):
    """Today's vs the smaller model for one disease, on the test set and on BRFSS 2023."""
    print(f"\n  {target}: today's -> smaller (difference) on the same people; * = the 95% CI excludes 0")
    print(f"  {'':12s}" + "".join(f"{m:>30s}" for m in ["F1", "ROC-AUC", "PR-AUC", "Brier"]))
    for place, label in [("test_set", "test set"), ("brfss_2023", "BRFSS 2023")]:
        d = s[place]["small_minus_current"]
        cells = []
        for m in ["f1", "roc_auc", "pr_auc", "brier"]:
            if m not in d:
                cells.append(f"{'-':>30s}")
                continue
            star = "*" if d[m]["verdict"] != "no clear difference" else " "
            cells.append(f"{d[m]['b']:.4f} -> {d[m]['a']:.4f} ({d[m]['diff']:+.4f}){star}".rjust(30))
        print(f"  {label:12s}" + "".join(cells))


def print_summary(current_info, small_info, side, own):
    """The whole comparison in a few lines."""
    print("\n\n================================ SUMMARY ================================")
    print(f"  file      {current_info['file_mb']:.0f} MB -> {small_info['file_mb']:.0f} MB")
    print(f"  loading   {current_info['load_seconds']}s -> {small_info['load_seconds']}s, "
          f"memory {current_info['memory_gb']:.1f} GB -> {small_info['memory_gb']:.1f} GB")
    print(f"  one check {current_info['seconds_per_check']:.3f}s -> {small_info['seconds_per_check']:.3f}s")

    print("\n  smaller minus today's: verdicts (95% paired bootstrap)")
    for target, s in side.items():
        for place, label in [("test_set", "test set"), ("brfss_2023", "BRFSS 2023")]:
            d = s[place]["small_minus_current"]
            parts = [f"{m} {d[m]['diff']:+.4f} ({d[m]['verdict']})" for m in ["f1", "roc_auc", "brier"]]
            print(f"    {target:21s} {label:11s} " + " | ".join(parts))

    print("\n  design B on the test set (for information: the goal was judged on cross-validation)")
    for target in side:
        results = own["results"][target]
        f1 = {name: results[name]["f1"] for name in ["stacked_ensemble"] + LEARNERS}
        best = max(f1, key=f1.get)
        # The goal rule looks at F1 and Brier; ROC-AUC and PR-AUC are shown apart, as in Chapter 4.
        # Recall is left out: it only moves with each model's own threshold.
        worse_rule = []
        worse_other = []
        for name, diffs in own["confidence_intervals"][target]["ensemble_minus"].items():
            for m, d in diffs.items():
                if d["verdict"] != "ensemble worse":
                    continue
                if m == "f1":
                    worse_rule.append(f"F1 vs {name}")
                elif m in ("roc_auc", "pr_auc"):
                    worse_other.append(f"{m} vs {name}")
        for name, d in own["brier_vs_own_learners"][target].items():
            if d["verdict"] == "ensemble worse":
                worse_rule.append(f"Brier vs {name}")
        ranking = ", ".join(f"{n} {v:.4f}" for n, v in sorted(f1.items(), key=lambda kv: -kv[1]))
        print(f"    {target:21s} highest F1: {best} ({ranking})")
        print(f"    {'':21s} ensemble significantly worse on F1 or Brier: {', '.join(worse_rule) or 'nothing'}")
        print(f"    {'':21s} ... on ROC-AUC or PR-AUC: {', '.join(worse_other) or 'nothing'}")

    print("\n  the app's numbers (mobile/lib/models/disease.dart RiskCheck), today's -> smaller")
    dart = {"Diabetes_012": "quickDiabetes", "HeartDiseaseorAttack": "quickHeart", "Stroke": "quickStroke"}
    for target, s in side.items():
        a = s["app_numbers"]["current"]
        b = s["app_numbers"]["small"]
        print(f"    {dart[target]:14s} threshold {a['threshold']:6.2f} -> {b['threshold']:6.2f} | "
              f"green below {a['low_below']} -> {b['low_below']} | red from {a['high_from']} -> {b['high_from']}")


def main():
    """Read the command-line options and run the chosen steps."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--step", choices=["current", "train", "compare", "all"], default="all")
    ap.add_argument("--sample", type=int, default=None,
                    help="dry run with the *_dev<N> files (today's dev model must exist, e.g. 20000)")
    args = ap.parse_args()
    p = paths(args.sample)
    if not p["current"].exists():
        ap.error(f"{rel(p['current'])} does not exist")

    t0 = time.time()
    picks = read_picks()
    data = load_data(args.sample)
    print(f"\n=== smaller general model: train {len(data['X_tr']):,} / test {len(data['X_te']):,} / "
          f"BRFSS 2023 {len(data['X_out']):,} people")

    if args.step in ("current", "all"):
        step_current(p, data)
    if args.step in ("train", "all"):
        step_train(p, data, picks)
    if args.step in ("compare", "all"):
        step_compare(p, data, picks)
    print(f"\ndone in {(time.time() - t0) / 60:.0f} min")


if __name__ == "__main__":
    # Fixed random seed, as in ml.train
    np.random.seed(config.RANDOM_STATE)
    main()
