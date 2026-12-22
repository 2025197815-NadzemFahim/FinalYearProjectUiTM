"""Tuned ensemble and tuned single models for the semester-break experiment (B1).

The design stays the same as ml.stacking.StackedEnsemble (Figure 3.8):
XGBoost + Random Forest + KNN -> LightGBM meta-learner, out-of-fold (OOF)
meta-features, SMOTE-Tomek only inside the training folds, and decision
thresholds chosen from the training OOF predictions.

Two things are new:

1. TunedStackedEnsemble: every base learner has its OWN settings, including its
   own SMOTE-Tomek switch (for example: trees without SMOTE-Tomek, KNN with it).
   The meta-learner settings can be tuned too.

2. SingleModel: one base learner on its own, trained EXACTLY the way the ensemble
   trains that learner (same folds, same SMOTE-Tomek, threshold from the same kind
   of OOF predictions). This is the fair single model to compare the ensemble with:
   each single model gets its own best settings, so the ensemble cannot "win"
   just because its single models were left weak.

A learner "spec" looks like this:
    {"settings": {"max_depth": 3, "n_estimators": 800}, "smote": False}
"settings" are written on top of config.py; "smote" switches SMOTE-Tomek on or off.

Nothing existing is changed: ml/stacking.py and ml/config.py are only imported.
"""
import numpy as np
from lightgbm import LGBMClassifier
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.model_selection import StratifiedKFold

from ml import config
from ml.stacking import (StackedEnsemble, _merge_settings, best_class_weights,
                         best_threshold, make_base_learners, make_preprocessor, resample)

# The base learners, in the order of their OOF columns (same order as make_base_learners)
LEARNERS = ["xgboost", "random_forest", "knn"]


# ---------------------------------------------------------------- shared building blocks
def make_learner(name: str, settings: dict):
    """One untrained base learner: its config.py settings with `settings` on top."""
    learners = make_base_learners({name: settings})
    return learners[name]


def make_meta(meta_settings: dict, n_features: int, binary: bool) -> LGBMClassifier:
    """The LightGBM meta-learner: config.py META_PARAMS with `meta_settings` on top.

    Binary targets keep the monotone rule of ml.stacking: a higher P(disease)
    from any base learner may never lower the ensemble's risk."""
    params = _merge_settings(config.META_PARAMS, meta_settings)
    if config.META_MONOTONE and binary:
        params["monotone_constraints"] = [1] * n_features
    return LGBMClassifier(**params)


def fold_data(X_train, y_train, X_valid, numeric, categorical, need_smote,
              minority_ratio, smote_seed) -> dict:
    """Preprocess one training part (and its validation part, if given).

    Returns the fitted preprocessor, the plain training rows, the SMOTE-Tomek
    version of the training rows (only when need_smote) and the validation rows.
    The preprocessor learns from the training part only."""
    prep = make_preprocessor(numeric, categorical)
    prep.fit(X_train)
    X_plain = prep.transform(X_train)

    smoted = None
    if need_smote:
        smoted = resample(X_plain, y_train, minority_ratio, smote_seed)

    X_valid_t = None
    if X_valid is not None:
        X_valid_t = prep.transform(X_valid)

    return {"prep": prep, "plain": (X_plain, y_train), "smote": smoted, "valid": X_valid_t}


def train_rows(data: dict, smote: bool):
    """The training rows a learner should see: SMOTE-Tomek rows or the plain rows."""
    if smote:
        return data["smote"]
    else:
        return data["plain"]


def feature_lists(numeric, categorical):
    """The numeric and categorical column lists (None means no columns of that kind)."""
    numeric_list = []
    if numeric:
        numeric_list = list(numeric)
    categorical_list = []
    if categorical:
        categorical_list = list(categorical)
    return numeric_list, categorical_list


# ---------------------------------------------------------------- the tuned ensemble
class TunedStackedEnsemble(StackedEnsemble):
    """XGBoost + Random Forest + KNN -> LightGBM, with per-learner settings.

    learners: {"xgboost": spec, "random_forest": spec, "knn": spec} (see the module docstring)
    meta:     LightGBM settings written on top of config.META_PARAMS

    fit() follows StackedEnsemble.fit step by step, with one difference: inside each
    fold, every base learner trains on its own rows (with or without SMOTE-Tomek).
    predict_proba, predict, base_predict_proba and tune_thresholds are inherited.
    """

    # scikit-learn rule: __init__ only stores the settings, under the same names
    def __init__(self, numeric=None, categorical=None, learners=None, meta=None,
                 minority_ratio=config.MINORITY_RATIO, cv_folds=config.CV_FOLDS,
                 random_state=config.RANDOM_STATE, verbose=True):
        self.numeric = numeric
        self.categorical = categorical
        self.learners = learners
        self.meta = meta
        self.minority_ratio = minority_ratio
        self.cv_folds = cv_folds
        self.random_state = random_state
        self.verbose = verbose

    # -- helpers -------------------------------------------------------------
    def _spec(self, name) -> dict:
        """This learner's spec; a learner that is not listed keeps config.py and no SMOTE-Tomek."""
        learners = self.learners
        if not learners:
            learners = {}
        spec = learners.get(name)
        if spec is None:
            return {"settings": {}, "smote": False}
        return spec

    def _params(self) -> dict:
        """The settings in the shape StackedEnsemble expects (used by _make_meta)."""
        params = {}
        for name in LEARNERS:
            params[name] = self._spec(name)["settings"]
        meta = self.meta
        if not meta:
            meta = {}
        params["meta"] = meta
        return params

    def _needs_smote(self) -> bool:
        """True when at least one base learner trains on SMOTE-Tomek rows."""
        return any(self._spec(name)["smote"] for name in LEARNERS)

    def _fit_bases_on(self, data: dict) -> dict:
        """Train every base learner on its own rows of one fold (in LEARNERS order)."""
        fitted = {}
        for name in LEARNERS:
            spec = self._spec(name)
            X_rows, y_rows = train_rows(data, spec["smote"])
            model = make_learner(name, spec["settings"])
            model.fit(X_rows, y_rows)
            fitted[name] = model
        return fitted

    # -- sklearn API ---------------------------------------------------------
    def fit(self, X, y):
        """Train the whole ensemble on the training set X, y."""
        y = self._prepare_y(y)
        numeric, categorical = feature_lists(self.numeric, self.categorical)
        columns = numeric + categorical
        self.feature_names_in_ = np.array(columns, dtype=object)
        X = X[columns]
        need_smote = self._needs_smote()

        # 1) Out-of-fold predictions for the meta-learner (same folds as StackedEnsemble)
        skf = StratifiedKFold(n_splits=self.cv_folds, shuffle=True,
                              random_state=self.random_state)
        oof = None
        for k, (tr, va) in enumerate(skf.split(X, y), start=1):
            self._log(f"fold {k}/{self.cv_folds}")
            data = fold_data(X.iloc[tr], y[tr], X.iloc[va], numeric, categorical,
                             need_smote, self.minority_ratio, self.random_state + k)
            bases = self._fit_bases_on(data)
            mf = self._meta_features(bases, data["valid"])

            # The first fold creates the out-of-fold table (now its width is known)
            if oof is None:
                oof = np.zeros((len(y), mf.shape[1]))
            oof[va] = mf

        # 2) Meta-learner trained on the honest OOF predictions
        self._log("fitting LightGBM meta-learner")
        meta = self._make_meta(oof.shape[1])
        meta.fit(oof, y)
        self.meta_ = meta

        # 3) Final base learners refit on the full training set
        self._log("refitting base learners on full training set")
        data = fold_data(X, y, None, numeric, categorical, need_smote,
                         self.minority_ratio, self.random_state)
        self.preprocessor_ = data["prep"]
        self.bases_ = self._fit_bases_on(data)
        self.oof_meta_features_ = oof

        # Thresholds from the honest OOF probabilities (as in StackedEnsemble)
        oof_ensemble = self._oof_ensemble(oof, y)
        self.tune_thresholds(y, oof_ensemble=oof_ensemble)

        # Multi-class targets: per-class weights instead of a threshold
        self.class_weights_ = {}
        k = len(self.classes_)
        if k > 2:
            self.class_weights_["stacked_ensemble"] = best_class_weights(y, oof_ensemble)
            for i, name in enumerate(LEARNERS):
                learner_oof = oof[:, i * k:(i + 1) * k]
                self.class_weights_[name] = best_class_weights(y, learner_oof)
        return self


# ---------------------------------------------------------------- one tuned single model
class SingleModel(ClassifierMixin, BaseEstimator):
    """One base learner on its own, trained exactly as the ensemble trains it.

    1) 5-fold OOF predictions on the training set (same folds and SMOTE-Tomek seeds as
       the ensemble) -> the decision threshold (binary) or class weights (3 classes),
    2) the learner refit on the whole training set.
    """

    # scikit-learn rule: __init__ only stores the settings, under the same names
    def __init__(self, learner="xgboost", spec=None, numeric=None, categorical=None,
                 minority_ratio=config.MINORITY_RATIO, cv_folds=config.CV_FOLDS,
                 random_state=config.RANDOM_STATE):
        self.learner = learner
        self.spec = spec
        self.numeric = numeric
        self.categorical = categorical
        self.minority_ratio = minority_ratio
        self.cv_folds = cv_folds
        self.random_state = random_state

    def _get_spec(self) -> dict:
        """The learner spec; none given = config.py settings without SMOTE-Tomek."""
        if self.spec is None:
            return {"settings": {}, "smote": False}
        return self.spec

    def fit(self, X, y):
        """OOF predictions -> threshold, then the final fit on all of X, y."""
        y = np.asarray(y).astype(int)
        self.classes_ = np.unique(y)
        numeric, categorical = feature_lists(self.numeric, self.categorical)
        self.columns_ = numeric + categorical
        X = X[self.columns_]
        spec = self._get_spec()

        # 1) Out-of-fold probabilities, fold by fold
        skf = StratifiedKFold(n_splits=self.cv_folds, shuffle=True,
                              random_state=self.random_state)
        oof = None
        for k, (tr, va) in enumerate(skf.split(X, y), start=1):
            data = fold_data(X.iloc[tr], y[tr], X.iloc[va], numeric, categorical,
                             spec["smote"], self.minority_ratio, self.random_state + k)
            X_rows, y_rows = train_rows(data, spec["smote"])
            model = make_learner(self.learner, spec["settings"])
            model.fit(X_rows, y_rows)
            p = model.predict_proba(data["valid"])
            if oof is None:
                oof = np.zeros((len(y), p.shape[1]))
            oof[va] = p

        # The decision rule, chosen from the OOF probabilities only
        self.threshold_ = None
        self.class_weights_ = None
        if len(self.classes_) == 2:
            self.threshold_ = best_threshold(y, oof[:, 1])
        else:
            self.class_weights_ = best_class_weights(y, oof)
        self.oof_proba_ = oof

        # 2) Final fit on the whole training set
        data = fold_data(X, y, None, numeric, categorical, spec["smote"],
                         self.minority_ratio, self.random_state)
        X_rows, y_rows = train_rows(data, spec["smote"])
        self.preprocessor_ = data["prep"]
        self.model_ = make_learner(self.learner, spec["settings"])
        self.model_.fit(X_rows, y_rows)
        return self

    def predict_proba(self, X) -> np.ndarray:
        """The learner's probability of every class, one row per person."""
        Xt = self.preprocessor_.transform(X[self.columns_])
        return self.model_.predict_proba(Xt)

    def predict(self, X) -> np.ndarray:
        """Yes/no at the tuned threshold (binary) or the weighted class (3 classes)."""
        proba = self.predict_proba(X)
        if self.threshold_ is not None:
            return (proba[:, 1] >= self.threshold_).astype(int)
        weighted = proba * self.class_weights_
        return self.classes_[weighted.argmax(axis=1)]
