"""Model registry: never lose a trained model or a tuning result.

Every Layer 2 experiment is one row in ml/model_registry.csv (committed to git):
  kind = "trial"     one tuning try: settings + cross-validation score, no model file
  kind = "final"     a model fitted on the full training set and saved to ml/models/registry/
  kind = "baseline"  the models the API uses today (ml/models/layer2_*.joblib), for reference

Model files get a name that is never reused:
  layer2_{disease}_{role}_{algorithm}_{dataset-version}_f1-{cv F1}_{YYYYMMDD-HHMM}.joblib

"best" marks, per disease and role, the final model with the highest CROSS-VALIDATION F1.
The test score never picks the winner (that would be tuning to the test set).
Marking a model best does not change the API; switching the backend needs approval.

    python -m ml.registry list                  # every row
    python -m ml.registry list --disease heart  # one disease
    python -m ml.registry best                  # the best model per disease and role
    python -m ml.registry baselines             # register today's API models (once)
"""
import argparse
import csv
import hashlib
import json
import subprocess
import time
from pathlib import Path

import joblib

from ml import config

REGISTRY = config.ROOT / "ml" / "model_registry.csv"
MODEL_DIR = config.MODELS / "registry"
ALGORITHM = "stack-xgb-rf-knn-lgbm"
COLUMNS = ["timestamp", "kind", "disease", "role", "algorithm", "dataset_version", "dataset_md5",
           "seed", "git_commit", "cv_f1", "cv_f1_sd", "cv_roc_auc", "test_f1", "test_roc_auc",
           "test_pr_auc", "best", "name", "path", "params", "note"]


# ---------------------------------------------------------------- facts recorded in every row
def dataset_md5(disease: str) -> str:
    """Fingerprint of the raw data file: proves which data a model learned from."""
    path = Path(config.LAYER2[disease]["file"])
    data = path.read_bytes()
    digest = hashlib.md5(data).hexdigest()
    return digest[:12]


def git_commit() -> str:
    """Short code version; '+dirty' means there were uncommitted changes when it ran."""
    try:
        sha_result = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=config.ROOT,
                                    capture_output=True, text=True)
        sha = sha_result.stdout.strip()
        # Any uncommitted change inside ml/ makes the run "dirty"
        status_result = subprocess.run(["git", "status", "--porcelain", "ml/"], cwd=config.ROOT,
                                       capture_output=True, text=True)
        dirty = status_result.stdout.strip()
        if dirty:
            return sha + "+dirty"
        return sha
    except OSError:
        return "unknown"


def rel(path) -> str:
    """Path relative to the repo when inside it (portable), else absolute."""
    path = Path(path)
    if path.is_relative_to(config.ROOT):
        return str(path.relative_to(config.ROOT))
    return str(path)


def _r(v):
    """A score rounded to 4 decimals for the CSV; None becomes an empty cell."""
    if v is None:
        return ""
    return round(float(v), 4)


# ---------------------------------------------------------------- reading and writing the CSV
def read() -> list[dict]:
    """Every row of the registry, as dicts (an empty list if there is no file yet)."""
    if not REGISTRY.exists():
        return []
    with open(REGISTRY, newline="", encoding="utf8") as f:
        return list(csv.DictReader(f))


def _write(rows: list[dict]):
    """Rewrite the whole registry file with these rows."""
    with open(REGISTRY, "w", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)


def _append(row: dict):
    """Add one row at the end of the registry (the header too, if the file is new)."""
    new = not REGISTRY.exists()
    with open(REGISTRY, "a", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        if new:
            w.writeheader()
        # Columns this row doesn't have are left empty
        w.writerow({c: row.get(c, "") for c in COLUMNS})


def _base_row(kind, disease, role, params, seed, note) -> dict:
    """The columns every kind of row has: when, what, which data, which code."""
    # No settings or note given -> store {} and an empty note
    if not params:
        params = {}
    if not note:
        note = ""
    return {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "kind": kind,
        "disease": disease,
        "role": role,
        "algorithm": ALGORITHM,
        "dataset_version": config.DATASET_VERSIONS[disease],
        "dataset_md5": dataset_md5(disease),
        "seed": seed,
        "git_commit": git_commit(),
        "params": json.dumps(params, sort_keys=True),
        "note": note,
    }


# ---------------------------------------------------------------- the three things you call
def log_trial(disease, role, params, cv_f1, cv_f1_sd=None, cv_roc_auc=None,
              seed=config.RANDOM_STATE, note=""):
    """One tuning try (e.g. one Optuna trial): settings + CV score. No model file."""
    row = _base_row("trial", disease, role, params, seed, note)
    row.update(cv_f1=_r(cv_f1), cv_f1_sd=_r(cv_f1_sd), cv_roc_auc=_r(cv_roc_auc))
    _append(row)


def save_final(model, disease, role, params, cv_f1, cv_f1_sd=None, cv_roc_auc=None,
               test=None, seed=config.RANDOM_STATE, note="") -> Path:
    """Save a model fitted on the full training set under a never-reused name, then
    re-mark the best model for this disease and role. `test` = ensemble test metrics."""
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M")
    name = (f"layer2_{disease}_{role}_{ALGORITHM}_{config.DATASET_VERSIONS[disease]}"
            f"_f1-{cv_f1:.3f}_{stamp}")
    path = MODEL_DIR / f"{name}.joblib"

    # Never overwrite a file: add -2, -3, ... to the name until it is new
    k = 2
    while path.exists():                      # two saves in the same minute
        path = MODEL_DIR / f"{name}-{k}.joblib"
        k += 1
    joblib.dump(model, path, compress=3)

    if not test:
        test = {}
    row = _base_row("final", disease, role, params, seed, note)
    row.update(cv_f1=_r(cv_f1), cv_f1_sd=_r(cv_f1_sd), cv_roc_auc=_r(cv_roc_auc),
               test_f1=_r(test.get("f1")), test_roc_auc=_r(test.get("roc_auc")),
               test_pr_auc=_r(test.get("pr_auc")), name=path.stem,
               path=rel(path))
    _append(row)
    mark_best(disease, role)
    return path


def mark_best(disease, role):
    """Best = highest cross-validation F1 among the FINAL models of this disease and role."""
    rows = read()

    # The final models of this disease and role that have a CV F1
    finals = []
    for r in rows:
        if r["kind"] == "final" and r["disease"] == disease and r["role"] == role and r["cv_f1"]:
            finals.append(r)
    if not finals:
        return

    winner = max(finals, key=lambda r: float(r["cv_f1"]))
    for r in rows:
        if r["disease"] == disease and r["role"] == role and r["kind"] == "final":
            if r is winner:
                r["best"] = "yes"
            else:
                r["best"] = ""
    _write(rows)


def register_baselines():
    """Add today's API models (ml/models/layer2_*.joblib) once, with their saved test scores."""
    existing = {r["path"] for r in read() if r["kind"] == "baseline"}
    for disease in config.LAYER2:
        path = config.MODELS / f"layer2_{disease}.joblib"
        relpath = rel(path)
        # Skip models that don't exist or are already registered
        if not path.exists() or relpath in existing:
            continue

        report_path = config.REPORTS / f"layer2_{disease}.json"
        report = json.loads(report_path.read_text())
        ens = report["results"]["stacked_ensemble"]
        row = _base_row("baseline", disease, "full", {}, config.RANDOM_STATE,
                        "model the API uses today; config.py settings")
        row.update(test_f1=_r(ens["f1"]), test_roc_auc=_r(ens["roc_auc"]),
                   test_pr_auc=_r(ens.get("pr_auc")), name=path.stem, path=relpath)
        _append(row)
        print(f"  registered baseline {relpath}")


# ---------------------------------------------------------------- command line
def _cell(column, value):
    """One table cell: timestamp 16 characters wide, name in full, others 12 wide."""
    if column == "timestamp":
        return f"{str(value)[:16]:>16s}"
    elif column == "name":
        return value
    else:
        return f"{str(value)[:12]:>12s}"


def _show(rows):
    """Print the rows as a table."""
    cols = ["timestamp", "kind", "disease", "role", "cv_f1", "cv_roc_auc", "test_f1",
            "test_roc_auc", "best", "name"]
    header = [_cell(c, c) for c in cols]
    print("  ".join(header))
    for r in rows:
        cells = [_cell(c, r[c]) for c in cols]
        print("  ".join(cells))


def main():
    """Read the command-line options and list or register models."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["list", "best", "baselines"])
    ap.add_argument("--disease", choices=list(config.LAYER2))
    args = ap.parse_args()
    if args.action == "baselines":
        register_baselines()
        return

    # Keep only the rows asked for
    rows = [r for r in read() if not args.disease or r["disease"] == args.disease]
    if args.action == "best":
        rows = [r for r in rows if r["best"] == "yes"]
    if not rows:
        if not read():
            print("  registry is empty")
        else:
            print("  no matching rows")
        return
    _show(rows)


if __name__ == "__main__":
    main()
