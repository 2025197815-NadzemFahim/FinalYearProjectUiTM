"""M2: one summary of "is the ensemble better than a single model?" for every deep-check model.

No training: it only reads the repeated cross-validation reports that ml.repeated_cv
saved (ml/reports/layer2_<disease>_repeated_cv.json).

    python -m ml.repeated_cv --layer2 diabetes      (once, ~45-50 min; heart and stroke exist)
    python -m ml.compare

The single models are the ensemble's own base learners (XGBoost, Random Forest, KNN),
retrained in every round on the same rows with the same preprocessing and the same
threshold rule. So the only difference between them and the ensemble is the LightGBM
meta-learner on top.

Writes ml/reports/ensemble_vs_single.md (tables for Chapter 4) and
ml/reports/ensemble_vs_single.csv (one row per disease, single model and score).
"""
import csv
import json

from ml import config

DISEASES = ["heart", "stroke", "diabetes"]
SINGLE_MODELS = ["xgboost", "random_forest", "knn"]
MODEL_NAMES = {"stacked_ensemble": "Stacking ensemble", "xgboost": "XGBoost",
               "random_forest": "Random Forest", "knn": "KNN"}
SCORE_NAMES = {"f1": "F1", "recall": "Recall", "precision": "Precision",
               "roc_auc": "ROC-AUC", "pr_auc": "PR-AUC", "brier": "Brier"}
# Scores shown in the mean +/- SD table, and the scores that were tested
SHOWN = ["f1", "recall", "precision", "roc_auc", "pr_auc", "brier"]
TESTED = ["f1", "roc_auc", "pr_auc", "brier"]

MD_FILE = config.REPORTS / "ensemble_vs_single.md"
CSV_FILE = config.REPORTS / "ensemble_vs_single.csv"


def load_reports() -> dict:
    """The saved repeated-CV report of every deep-check model that has one."""
    reports = {}
    for disease in DISEASES:
        path = config.REPORTS / f"layer2_{disease}_repeated_cv.json"
        if path.exists():
            reports[disease] = json.loads(path.read_text())
        else:
            print(f"  (no {path.name} yet: run  python -m ml.repeated_cv --layer2 {disease})")
    return reports


def best_single(report, score) -> str:
    """The single model with the best mean score (the LOWEST for Brier, which is an error)."""
    means = {name: report["models"][name][score]["mean"] for name in SINGLE_MODELS}
    if score == "brier":
        return min(means, key=means.get)
    else:
        return max(means, key=means.get)


def comparison_rows(reports) -> list[dict]:
    """One row per disease, single model and tested score: the ensemble minus that model."""
    rows = []
    for disease, report in reports.items():
        ensemble = report["models"]["stacked_ensemble"]
        for name in SINGLE_MODELS:
            for score in TESTED:
                test = report["ensemble_vs"][name][score]
                # "yes" marks the single model the ensemble must beat for this score
                is_best = "yes" if name == best_single(report, score) else ""
                rows.append({
                    "disease": disease,
                    "single_model": name,
                    "best_single_for_score": is_best,
                    "score": score,
                    "ensemble_mean": ensemble[score]["mean"],
                    "single_mean": report["models"][name][score]["mean"],
                    "mean_diff": test["mean_diff"],
                    "ensemble_wins": test["ensemble_wins"],
                    "rounds": test["rounds"],
                    "p_value": test["p_value"],
                    "verdict": test["verdict"],
                })
    return rows


def best_rows(rows) -> list[dict]:
    """The rows against the best single model, in disease order, then score order."""
    best = [row for row in rows if row["best_single_for_score"] == "yes"]
    return sorted(best, key=lambda row: (DISEASES.index(row["disease"]), TESTED.index(row["score"])))


def p_text(p) -> str:
    """A p-value as written in the thesis: 3 decimals, or "< 0.001"."""
    if p < 0.001:
        return "< 0.001"
    else:
        return f"{p:.3f}"


def markdown(reports, rows) -> str:
    """The three tables for Chapter 4, as Markdown text."""
    first = next(iter(reports.values()))
    lines = [
        "# Stacking ensemble vs single models (M2)",
        "",
        f"Repeated stratified cross-validation on the whole dataset ({first['folds']} folds x "
        f"{first['repeats']} repeats = {first['folds'] * first['repeats']} rounds). "
        "The single models are the ensemble's own base learners, retrained in every round on "
        "the same rows. p = Nadeau-Bengio corrected resampled t-test; p < 0.05 = significant. "
        "Difference = ensemble minus single model (for Brier, negative = ensemble better).",
        "",
    ]

    # Table A: every model's scores
    lines.append("## A. Scores (mean ± SD over the rounds)")
    lines.append("")
    titles = [SCORE_NAMES[s] for s in SHOWN]
    lines.append("| Disease | Model | " + " | ".join(titles) + " |")
    lines.append("|---|---|" + "---|" * len(SHOWN))
    for disease, report in reports.items():
        for name in ["stacked_ensemble"] + SINGLE_MODELS:
            cells = []
            for score in SHOWN:
                s = report["models"][name][score]
                cells.append(f"{s['mean']:.3f} ± {s['sd']:.3f}")
            lines.append(f"| {disease} | {MODEL_NAMES[name]} | " + " | ".join(cells) + " |")
    lines.append("")

    # Table B: the Objective 3 question - the ensemble against the BEST single model per score
    lines.append("## B. Ensemble vs the best single model for each score")
    lines.append("")
    lines.append("| Disease | Score | Best single model | Ensemble | Best single | Difference "
                 "| Rounds won | p | Verdict |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for row in best_rows(rows):
        lines.append(f"| {row['disease']} | {SCORE_NAMES[row['score']]} "
                     f"| {MODEL_NAMES[row['single_model']]} | {row['ensemble_mean']:.3f} "
                     f"| {row['single_mean']:.3f} | {row['mean_diff']:+.3f} "
                     f"| {row['ensemble_wins']}/{row['rounds']} | {p_text(row['p_value'])} "
                     f"| {row['verdict']} |")
    lines.append("")

    # Table C: the ensemble against every single model
    lines.append("## C. Ensemble vs every single model")
    lines.append("")
    lines.append("| Disease | Single model | Score | Difference | Rounds won | p | Verdict |")
    lines.append("|---|---|---|---|---|---|---|")
    for row in rows:
        lines.append(f"| {row['disease']} | {MODEL_NAMES[row['single_model']]} "
                     f"| {SCORE_NAMES[row['score']]} | {row['mean_diff']:+.3f} "
                     f"| {row['ensemble_wins']}/{row['rounds']} | {p_text(row['p_value'])} "
                     f"| {row['verdict']} |")
    lines.append("")
    return "\n".join(lines)


def main():
    """Read the saved reports, write the Markdown and CSV summaries, print table B."""
    reports = load_reports()
    if not reports:
        raise SystemExit("no repeated-CV reports found; run ml.repeated_cv first")

    rows = comparison_rows(reports)

    # One CSV row per disease, single model and score
    with open(CSV_FILE, "w", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    MD_FILE.write_text(markdown(reports, rows), encoding="utf8")

    # Console: table B only (the question Objective 3 asks)
    print("\n  Ensemble vs the BEST single model for each score (corrected t-test)")
    for row in best_rows(rows):
        print(f"    {row['disease']:9s} {SCORE_NAMES[row['score']]:8s} best single "
              f"{MODEL_NAMES[row['single_model']]:14s} diff {row['mean_diff']:+.3f}  "
              f"won {row['ensemble_wins']:2d}/{row['rounds']}  p {p_text(row['p_value']):>7s}  "
              f"-> {row['verdict']}")
    print(f"\n  saved {MD_FILE.relative_to(config.ROOT)} and {CSV_FILE.relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
