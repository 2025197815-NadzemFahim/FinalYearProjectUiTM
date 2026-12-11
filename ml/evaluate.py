"""Scores for the trained models: test-set metrics, bootstrap confidence
intervals, and calibration (can the predicted % be trusted?)."""
import numpy as np
from sklearn.metrics import (accuracy_score, average_precision_score,
                             balanced_accuracy_score, confusion_matrix,
                             f1_score, precision_score, recall_score,
                             roc_auc_score)

from ml import config


def decide(proba: np.ndarray, threshold=None, class_weights=None) -> np.ndarray:
    """Turn probabilities into class predictions.

    Binary: tuned threshold. Multi-class: tuned per-class weights.
    Models without either (older saves) fall back to argmax.
    """
    binary = proba.shape[1] == 2
    if binary and threshold is not None:
        return (proba[:, 1] >= threshold).astype(int)
    if not binary and class_weights is not None:
        weighted = proba * np.asarray(class_weights)
        return weighted.argmax(axis=1)
    return proba.argmax(axis=1)


def classification_metrics(y_true, proba: np.ndarray, threshold=None, class_weights=None) -> dict:
    """All test-set scores of one model, with decimals rounded to 4 places."""
    y_true = np.asarray(y_true)
    binary = proba.shape[1] == 2
    y_pred = decide(proba, threshold, class_weights)
    # Binary: score the disease class. Multi-class: average over the classes.
    avg = "binary" if binary else "macro"

    # plain list: json.dumps can't save NumPy arrays
    if class_weights is None:
        weights_list = None
    else:
        weights_list = [round(float(v), 3) for v in class_weights]

    m = {
        "threshold": threshold,
        "class_weights": weights_list,
        "accuracy": accuracy_score(y_true, y_pred),
        "balanced_accuracy": balanced_accuracy_score(y_true, y_pred),
        "precision": precision_score(y_true, y_pred, average=avg, zero_division=0),
        "recall": recall_score(y_true, y_pred, average=avg, zero_division=0),
        "f1": f1_score(y_true, y_pred, average=avg, zero_division=0),
        "recall_per_class": recall_score(y_true, y_pred, average=None, zero_division=0).tolist(),
        "confusion_matrix": confusion_matrix(y_true, y_pred).tolist(),
    }
    # ROC-AUC and PR-AUC use the probabilities, not the yes/no predictions
    if binary:
        m["roc_auc"] = roc_auc_score(y_true, proba[:, 1])
        m["pr_auc"] = average_precision_score(y_true, proba[:, 1])
    else:
        m["roc_auc"] = roc_auc_score(y_true, proba, multi_class="ovr", average="macro")

    # Round every decimal score to 4 places; lists and None stay as they are
    rounded = {}
    for k, v in m.items():
        if isinstance(v, (float, np.floating)):
            rounded[k] = round(float(v), 4)
        else:
            rounded[k] = v
    return rounded


def compare_models(model, X_test, y_test) -> dict:
    """Test-set scores of the ensemble and of each of its three base learners."""
    # Every model is judged at its own threshold / class weights, all chosen
    # the same way from training out-of-fold predictions -> a fair comparison
    th = getattr(model, "thresholds_", {})
    cw = getattr(model, "class_weights_", {})

    results = {}
    ensemble_proba = model.predict_proba(X_test)
    results["stacked_ensemble"] = classification_metrics(
        y_test, ensemble_proba, th.get("stacked_ensemble"), cw.get("stacked_ensemble"))

    base_probas = model.base_predict_proba(X_test)
    for name, proba in base_probas.items():
        results[name] = classification_metrics(y_test, proba, th.get(name), cw.get(name))
    return results


# ---------------------------------------------------------------- confidence intervals
CI_METRICS = ["f1", "recall", "roc_auc", "pr_auc"]


def _core_metrics(y, proba, y_pred, binary) -> dict:
    """The few scores the bootstrap repeats each round (F1, recall, ROC-AUC, PR-AUC)."""
    avg = "binary" if binary else "macro"
    m = {"f1": f1_score(y, y_pred, average=avg, zero_division=0),
         "recall": recall_score(y, y_pred, average=avg, zero_division=0)}
    if binary:
        m["roc_auc"] = roc_auc_score(y, proba[:, 1])
        m["pr_auc"] = average_precision_score(y, proba[:, 1])
    else:
        m["roc_auc"] = roc_auc_score(y, proba, multi_class="ovr", average="macro")
    return m


def _ci(values) -> list:
    """95% percentile interval."""
    low = round(float(np.percentile(values, 2.5)), 4)
    high = round(float(np.percentile(values, 97.5)), 4)
    return [low, high]


def bootstrap_ci(model, X_test, y_test, n_boot=None, seed=None) -> dict:
    """95% confidence intervals by bootstrapping the held-out test set.

    The test set is resampled with replacement n_boot times and every metric
    is recomputed each time. The SAME resampled rows are used for all four
    models in each round (a paired bootstrap), so "ensemble minus XGBoost"
    is measured on identical patients. If the 95% interval of that difference
    excludes 0, the difference is real; if it includes 0, it could be noise.

    Nothing is retrained: thresholds/class weights stay the ones learned
    from training data, only the test patients are resampled.
    """
    # No value given -> use the config.py setting
    if not n_boot:
        n_boot = config.N_BOOTSTRAP
    if seed is None:
        seed = config.RANDOM_STATE
    y = np.asarray(y_test)
    th = getattr(model, "thresholds_", {})
    cw = getattr(model, "class_weights_", {})

    # Probabilities and predictions of all four models, computed only once
    probas = {"stacked_ensemble": model.predict_proba(X_test)}
    probas.update(model.base_predict_proba(X_test))
    preds = {n: decide(p, th.get(n), cw.get(n)) for n, p in probas.items()}
    binary = probas["stacked_ensemble"].shape[1] == 2
    k = probas["stacked_ensemble"].shape[1]

    # Each round: draw len(y) test rows with replacement and score every model on them
    rng = np.random.default_rng(seed)
    draws = {n: [] for n in probas}
    for _ in range(n_boot):
        idx = rng.integers(0, len(y), len(y))
        if len(np.unique(y[idx])) < k:      # a class vanished from this sample: AUC undefined
            continue
        for n in probas:
            scores = _core_metrics(y[idx], probas[n][idx], preds[n][idx], binary)
            draws[n].append(scores)

    # Only the metrics this target has (multi-class has no PR-AUC)
    metrics = [m for m in CI_METRICS if m in draws["stacked_ensemble"][0]]

    # arr[model][metric] = that metric's value in every round, as an array
    arr = {}
    for n in draws:
        arr[n] = {}
        for m in metrics:
            arr[n][m] = np.array([d[m] for d in draws[n]])

    out = {"n_boot": len(draws["stacked_ensemble"]), "models": {}, "ensemble_minus": {}}

    # 95% interval of each model's score
    for n in arr:
        out["models"][n] = {}
        for m in metrics:
            out["models"][n][m] = _ci(arr[n][m])

    # 95% interval of (ensemble - base learner), round by round
    for n in arr:
        if n == "stacked_ensemble":
            continue
        out["ensemble_minus"][n] = {}
        for m in metrics:
            difference = arr["stacked_ensemble"][m] - arr[n][m]
            lo, hi = _ci(difference)
            if lo > 0:
                verdict = "ensemble better"
            elif hi < 0:
                verdict = "ensemble worse"
            else:
                verdict = "no clear difference"
            out["ensemble_minus"][n][m] = {"diff_ci": [lo, hi], "verdict": verdict}
    return out


def print_ci(title: str, results: dict, ci: dict):
    """Print the confidence-interval table and the ensemble-minus-model differences."""
    metrics = [m for m in CI_METRICS if m in ci["models"]["stacked_ensemble"]]
    print(f"\n  {title} - 95% confidence intervals ({ci['n_boot']} bootstrap samples)")
    header = f"{'model':18s}" + "".join(f"{m:>22s}" for m in metrics)
    print("  " + header)

    # One row per model: score [low-high]
    for n, mci in ci["models"].items():
        cells = [f"{results[n][m]:.3f} [{mci[m][0]:.3f}-{mci[m][1]:.3f}]" for m in metrics]
        row = f"{n:18s}" + "".join(f"{c:>22s}" for c in cells)
        print("  " + row)

    print("\n  ensemble minus ... (95% CI of the difference)")
    for n, diffs in ci["ensemble_minus"].items():
        parts = []
        for m, d in diffs.items():
            if m in ("f1", "roc_auc", "pr_auc"):
                low = d["diff_ci"][0]
                high = d["diff_ci"][1]
                parts.append(f"{m} {low:+.3f}..{high:+.3f} ({d['verdict']})")
        print(f"    vs {n:14s} " + " | ".join(parts))


def print_summary(title: str, results: dict):
    """Print the test-set scores of every model as a table."""
    keys = ["accuracy", "balanced_accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc"]
    print(f"\n  {title}")
    header = f"{'model':18s}" + "".join(f"{k[:9]:>10s}" for k in keys)
    print("  " + header)
    for name, m in results.items():
        # A missing score (e.g. PR-AUC for multi-class) shows as nan
        row = f"{name:18s}" + "".join(f"{m.get(k, float('nan')):10.4f}" for k in keys)
        print("  " + row)


# ---------------------------------------------------------------- calibration
def calibration_metrics(y_true, p, n_bins=10) -> dict:
    """Can the predicted % be read as a real-world chance? (binary, p = P(disease)).

    brier          mean squared error of the probability (lower is better)
    brier_baseline Brier of always predicting the dataset's disease rate;
                   a useful model must beat this
    ece            expected calibration error: average gap between predicted %
                   and actual % across equal-sized bins (0 = perfect)
    bins           the reliability table: each bin's mean predicted vs actual rate
    """
    y = np.asarray(y_true).astype(int)
    p = np.asarray(p, dtype=float)
    rate = y.mean()

    # Equal-count bins (deciles of the predictions); empty bins are skipped
    order = np.argsort(p, kind="stable")
    bins = []
    ece = 0.0
    for idx in np.array_split(order, n_bins):
        if len(idx) == 0:
            continue
        pred = p[idx].mean()
        actual = y[idx].mean()
        # The gap counts in proportion to how many people are in the bin
        ece += abs(pred - actual) * len(idx) / len(y)
        bins.append({"n": int(len(idx)), "predicted": round(float(pred), 4),
                     "actual": round(float(actual), 4)})

    return {
        "rate": round(float(rate), 4),
        "mean_predicted": round(float(p.mean()), 4),
        "brier": round(float(np.mean((p - y) ** 2)), 4),
        "brier_baseline": round(float(np.mean((rate - y) ** 2)), 4),
        "ece": round(float(ece), 4),
        "bins": bins,
    }
