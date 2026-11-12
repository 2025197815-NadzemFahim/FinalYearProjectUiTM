"""The stacking ensemble (Figure 3.8): XGBoost + Random Forest + KNN -> LightGBM.

Also holds its helpers: the preprocessor, the base learners, SMOTE-Tomek
resampling, and the choice of decision thresholds / class weights.
"""
import time

import numpy as np
import pandas as pd
from imblearn.combine import SMOTETomek
from imblearn.over_sampling import SMOTE
from imblearn.under_sampling import TomekLinks
from lightgbm import LGBMClassifier
from sklearn.base import BaseEstimator, ClassifierMixin, clone
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import f1_score, precision_recall_curve
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBClassifier

from ml import config


# ---------------------------------------------------------------- decision rules
def best_threshold(y, p, mode=None, min_recall=None):
    """Pick a yes/no cut-off from probabilities p for true labels y (binary only).

    mode "f1":     the cut-off with the best F1.
    mode "recall": the most precise cut-off that still keeps recall >= min_recall.
    """
    # No value given -> use the config.py setting
    if not mode:
        mode = config.THRESHOLD_MODE
    if min_recall is None:
        min_recall = config.MIN_RECALL

    precision, recall, thresholds = precision_recall_curve(y, p)
    # precision/recall have one extra trailing value that has no threshold
    precision = precision[:-1]
    recall = recall[:-1]

    if mode == "f1":
        f1 = 2 * precision * recall / (precision + recall + 1e-12)
        i = int(np.argmax(f1))
    else:  # "recall"
        # Positions whose recall is high enough, then the most precise of those
        ok = np.where(recall >= min_recall)[0]
        most_precise = np.argmax(precision[ok])
        i = int(ok[most_precise])
    return float(thresholds[i])


def best_class_weights(y, proba, grid=None, passes=3):
    """Per-class multipliers for multi-class predictions, chosen to maximise macro-F1.

    Prediction becomes argmax(proba * weights). Binary targets use a threshold;
    multi-class targets (Diabetes_012) use these weights instead.
    """
    # Candidate weights: 40 values from 0.5 to 50, evenly spread on a log scale
    if grid is None:
        grid = np.geomspace(0.5, 50, 40)
    k = proba.shape[1]
    w = np.ones(k)

    # Macro-F1 of the predictions made with these weights
    def score(weights):
        weighted = proba * weights
        y_pred = weighted.argmax(axis=1)
        return f1_score(y, y_pred, average="macro", zero_division=0)

    best = score(w)
    # Try every grid value for every class, keep each improvement,
    # and repeat the whole search `passes` times
    for _ in range(passes):
        for c in range(1, k):            # class 0 stays at 1: only the ratios matter
            for v in grid:
                trial = w.copy()
                trial[c] = v
                s = score(trial)
                if s > best:
                    best = s
                    w = trial
    return w


# ---------------------------------------------------------------- building blocks
def make_preprocessor(numeric: list, categorical: list) -> ColumnTransformer:
    """Fill in missing values and one-hot encode the categories.

    Numeric columns:     missing -> the column's median.
    Categorical columns: missing -> the most common value, then one-hot encoding.
    Columns that are not listed are dropped.
    """
    parts = []
    if numeric:
        parts.append(("num", SimpleImputer(strategy="median"), numeric))
    if categorical:
        categorical_steps = Pipeline([
            ("impute", SimpleImputer(strategy="most_frequent")),
            ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
        ])
        parts.append(("cat", categorical_steps, categorical))
    return ColumnTransformer(parts, remainder="drop", verbose_feature_names_out=False)


def _merge_settings(defaults: dict, overrides: dict) -> dict:
    """A copy of `defaults` with `overrides` written on top (config.py is never changed)."""
    settings = dict(defaults)
    settings.update(overrides)
    return settings


def make_base_learners(params=None) -> dict:
    """The three base learners. `params` overrides config settings for tuning, e.g.
    {"xgboost": {"max_depth": 4}, "random_forest": {"min_samples_leaf": 5}, "knn": {"n_neighbors": 25}}.
    None = exactly the config.py settings."""
    if not params:
        params = {}

    # Each learner: its config.py settings, with any tuning overrides on top
    xgb_settings = _merge_settings(config.XGB_PARAMS, params.get("xgboost", {}))
    rf_settings = _merge_settings(config.RF_PARAMS, params.get("random_forest", {}))
    knn_settings = _merge_settings(config.KNN_PARAMS, params.get("knn", {}))

    return {
        "xgboost": XGBClassifier(**xgb_settings),
        "random_forest": RandomForestClassifier(**rf_settings),
        # KNN measures distances, so only KNN gets its inputs scaled first
        "knn": make_pipeline(StandardScaler(), KNeighborsClassifier(**knn_settings)),
    }


def minority_strategy(y: np.ndarray, ratio: float) -> dict:
    """How many rows each minority class should have after SMOTE.

    Every class smaller than the majority is raised to ratio x (majority size),
    e.g. ratio 0.3 with 10,000 majority rows -> 3,000 rows. Classes that are
    already that big are left alone. Returns {class: wanted number of rows}.
    """
    classes, counts = np.unique(y, return_counts=True)
    n_major = counts.max()
    target = {}
    for c, n in zip(classes, counts):
        want = int(ratio * n_major)
        if n < n_major and want > n:
            target[c] = want
    return target


def resample(X: np.ndarray, y: np.ndarray, ratio: float, seed: int):
    """SMOTE-Tomek: add synthetic minority rows (SMOTE), then remove borderline
    pairs (Tomek links). Only ever used on training data, never the test set."""
    strategy = minority_strategy(y, ratio)
    # Nothing to add (already balanced enough): return the data unchanged
    if not strategy:
        return X, y

    # SMOTE builds new rows from neighbours of the same class, so the smallest
    # class limits how many neighbours it can use (at most 5, at least 1)
    class_counts = np.bincount(y)
    smallest = min(class_counts[class_counts > 0])
    k_neighbors = max(1, min(5, smallest - 1))

    smote = SMOTE(sampling_strategy=strategy, k_neighbors=k_neighbors, random_state=seed)
    tomek = TomekLinks(n_jobs=-1)
    sampler = SMOTETomek(smote=smote, tomek=tomek, random_state=seed)
    return sampler.fit_resample(X, y)


# ---------------------------------------------------------------- the ensemble
class StackedEnsemble(ClassifierMixin, BaseEstimator):
    """XGBoost + Random Forest + KNN, combined by a LightGBM meta-learner.

    fit() works in three steps:
    1) out-of-fold predictions of the base learners (SMOTE-Tomek inside each fold),
    2) the LightGBM meta-learner trained on those out-of-fold predictions,
    3) the base learners refitted on the whole training set.
    Then it chooses the decision threshold (binary) or class weights (3 classes).
    """

    # scikit-learn rule: __init__ only stores the settings, under the same names
    def __init__(self, numeric=None, categorical=None, use_resampling=True,
                 minority_ratio=config.MINORITY_RATIO, cv_folds=config.CV_FOLDS,
                 random_state=config.RANDOM_STATE, verbose=True, params=None):
        self.numeric = numeric
        self.categorical = categorical
        self.use_resampling = use_resampling
        self.minority_ratio = minority_ratio
        self.cv_folds = cv_folds
        self.random_state = random_state
        self.verbose = verbose
        self.params = params        # tuning overrides; None = config.py settings

    # -- helpers -------------------------------------------------------------
    def _log(self, msg):
        """Print a progress line with the time (only when verbose)."""
        if self.verbose:
            print(f"    [{time.strftime('%H:%M:%S')}] {msg}", flush=True)

    def _fit_bases(self, X, y):
        """Train a fresh copy of each base learner on X, y."""
        fitted = {}
        learners = make_base_learners(self._params())
        for name, est in learners.items():
            t = time.time()
            model = clone(est)
            model.fit(X, y)
            fitted[name] = model
            self._log(f"  fitted {name:13s} ({time.time() - t:.0f}s)")
        return fitted

    def _meta_features(self, bases: dict, X: np.ndarray) -> np.ndarray:
        """The meta-learner's inputs: each base learner's probabilities, side by side."""
        cols = []
        for name in bases:
            p = bases[name].predict_proba(X)
            # Binary: the two columns sum to 1, keep only P(class 1)
            if p.shape[1] == 2:
                cols.append(p[:, 1:])
            else:
                cols.append(p)
        return np.hstack(cols)

    def _prepare_y(self, y):
        """Labels as whole numbers; remember the classes (they must be 0, 1, ..., k-1)."""
        y = np.asarray(y).astype(int)
        self.classes_ = np.unique(y)
        if not np.array_equal(self.classes_, np.arange(len(self.classes_))):
            raise ValueError("Labels must be 0..k-1 (required by XGBoost).")
        return y

    def _transform(self, X: pd.DataFrame) -> np.ndarray:
        """Keep the training columns, in the training order, and preprocess them."""
        columns = list(self.feature_names_in_)
        return self.preprocessor_.transform(X[columns])

    # -- sklearn API ---------------------------------------------------------
    def fit(self, X: pd.DataFrame, y):
        """Train the whole ensemble on the training set X, y (see the class docstring)."""
        y = self._prepare_y(y)

        # The feature lists (None means no columns of that kind)
        numeric = []
        if self.numeric:
            numeric = list(self.numeric)
        categorical = []
        if self.categorical:
            categorical = list(self.categorical)

        columns = numeric + categorical
        self.feature_names_in_ = np.array(columns, dtype=object)
        X = X[columns]

        # 1) Out-of-fold predictions for the meta-learner
        skf = StratifiedKFold(n_splits=self.cv_folds, shuffle=True,
                              random_state=self.random_state)
        oof = None
        for k, (tr, va) in enumerate(skf.split(X, y), start=1):
            self._log(f"fold {k}/{self.cv_folds}")
            X_fold_train = X.iloc[tr]
            X_fold_valid = X.iloc[va]

            # The imputer and encoder learn from this fold's training part only
            prep = make_preprocessor(numeric, categorical)
            prep.fit(X_fold_train)
            Xtr = prep.transform(X_fold_train)
            ytr = y[tr]

            # SMOTE-Tomek on the fold's training part only (never its validation part)
            if self.use_resampling:
                n0 = len(ytr)
                Xtr, ytr = resample(Xtr, ytr, self.minority_ratio, self.random_state + k)
                self._log(f"  SMOTE-Tomek {n0:,} -> {len(ytr):,} rows, "
                          f"classes {np.bincount(ytr).tolist()}")

            # Train the base learners, then predict the rows they did not see
            bases = self._fit_bases(Xtr, ytr)
            Xva = prep.transform(X_fold_valid)
            mf = self._meta_features(bases, Xva)

            # The first fold creates the out-of-fold table (now its width is known)
            if oof is None:
                oof = np.zeros((len(y), mf.shape[1]))
            oof[va] = mf

        # 2) Meta-learner trained on the honest OOF predictions.
        #    No class weighting: the base learners already saw balanced data,
        #    and the OOF rows keep the real class ratio, so the meta-learner
        #    also calibrates the probabilities back to realistic values.
        #    Recall is handled by the decision thresholds below instead.
        self._log("fitting LightGBM meta-learner")
        meta = self._make_meta(oof.shape[1])
        meta.fit(oof, y)
        self.meta_ = meta

        # 3) Final base learners refit on the full training set
        self._log("refitting base learners on full training set")
        preprocessor = make_preprocessor(numeric, categorical)
        preprocessor.fit(X)
        self.preprocessor_ = preprocessor
        Xall = self.preprocessor_.transform(X)
        yall = y
        if self.use_resampling:
            Xall, yall = resample(Xall, yall, self.minority_ratio, self.random_state)
        self.bases_ = self._fit_bases(Xall, yall)
        self.oof_meta_features_ = oof

        # Honest out-of-fold probabilities for the ensemble itself
        # (used only to choose its threshold, never for training)
        oof_ensemble = self._oof_ensemble(oof, y)
        self.tune_thresholds(y, oof_ensemble=oof_ensemble)

        # Multi-class targets: per-class weights instead of a threshold.
        # For k classes each base learner contributes k OOF columns, in the
        # order of make_base_learners(), so learner i is columns i*k..(i+1)*k
        self.class_weights_ = {}
        k = len(self.classes_)
        if k > 2:
            self.class_weights_["stacked_ensemble"] = best_class_weights(y, oof_ensemble)
            for i, name in enumerate(make_base_learners()):
                first_col = i * k
                end_col = (i + 1) * k
                learner_oof = oof[:, first_col:end_col]
                self.class_weights_[name] = best_class_weights(y, learner_oof)
            shown = [f"{n} {np.round(w, 2).tolist()}" for n, w in self.class_weights_.items()]
            self._log("class weights: " + ", ".join(shown))
        return self

    def _oof_ensemble(self, oof, y):
        """Out-of-fold probabilities of the meta-learner (cross-validated on the OOF table)."""
        meta_cv = StratifiedKFold(n_splits=self.cv_folds, shuffle=True,
                                  random_state=self.random_state + 100)
        meta = self._make_meta(oof.shape[1])
        return cross_val_predict(meta, oof, y, cv=meta_cv, method="predict_proba")

    def _params(self) -> dict:
        """The tuning overrides, or {} when there are none."""
        # getattr: models saved before `params` existed don't have the attribute
        params = getattr(self, "params", None)
        if not params:
            return {}
        return params

    def _make_meta(self, n_features):
        """The LightGBM meta-learner; monotone increasing for binary targets."""
        meta_overrides = self._params().get("meta", {})
        params = _merge_settings(config.META_PARAMS, meta_overrides)
        # Binary: a higher P(disease) from any base learner may never lower the risk
        if config.META_MONOTONE and len(self.classes_) == 2:
            params["monotone_constraints"] = [1] * n_features
        return LGBMClassifier(**params)

    def tune_thresholds(self, y, mode=None, min_recall=None, oof_ensemble=None):
        """Choose one decision threshold per model (binary targets only).

        Uses only the stored training out-of-fold predictions, so it can be
        re-run on a saved model with a different mode ("f1" or "recall")
        without retraining. y must be the training labels the model was fit on.
        """
        oof = self.oof_meta_features_
        y = np.asarray(y).astype(int)
        self.thresholds_ = {}
        if len(self.classes_) != 2:
            return self
        if oof_ensemble is None:
            oof_ensemble = self._oof_ensemble(oof, y)

        # One threshold per model, all chosen the same way -> fair comparison
        ensemble_p = oof_ensemble[:, 1]
        self.thresholds_["stacked_ensemble"] = best_threshold(y, ensemble_p, mode, min_recall)
        # Binary: OOF column i is base learner i's P(class 1)
        for i, name in enumerate(make_base_learners()):
            self.thresholds_[name] = best_threshold(y, oof[:, i], mode, min_recall)
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        """The ensemble's probability of every class, one row per person."""
        Xt = self._transform(X)
        meta_features = self._meta_features(self.bases_, Xt)
        return self.meta_.predict_proba(meta_features)

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        """The ensemble's predicted class, one per person."""
        proba = self.predict_proba(X)
        # Binary targets use the tuned threshold, multi-class (Diabetes_012)
        # uses the tuned class weights; older saved models fall back to argmax
        thresholds = getattr(self, "thresholds_", {})
        t = thresholds.get("stacked_ensemble")
        if t is not None:
            return (proba[:, 1] >= t).astype(int)

        class_weights = getattr(self, "class_weights_", {})
        w = class_weights.get("stacked_ensemble")
        if w is not None:
            weighted = proba * w
            return self.classes_[weighted.argmax(axis=1)]

        return self.classes_[proba.argmax(axis=1)]

    def base_predict_proba(self, X: pd.DataFrame) -> dict:
        """Each base learner's own probabilities: {"xgboost": ..., "random_forest": ..., "knn": ...}."""
        Xt = self._transform(X)
        return {name: est.predict_proba(Xt) for name, est in self.bases_.items()}
