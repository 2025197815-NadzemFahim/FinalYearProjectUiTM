"""One model file for the three general diseases, each disease with its OWN ensemble settings.

ml.train builds Model 1 with scikit-learn's MultiOutputClassifier, which copies ONE
ensemble (one set of settings) to all three diseases. The smaller model (B2,
ml/tune_general.py) picked different settings for each disease, so it needs this small
holder instead. Everything that uses Model 1 sees the same thing as before:

    model.estimators_         one fitted ensemble per disease, in config.BRFSS_TARGETS order
    model.predict_proba(X)    a list with one probability array per disease (what the API reads)
    model.predict(X)          one column of predicted classes per disease

Nothing existing is changed: ml/train.py and the saved layer1_general.joblib stay as they are.
"""
import numpy as np
from sklearn.base import BaseEstimator, clone


class GeneralModel(BaseEstimator):
    """Three ensembles in one file: ensembles[i] is trained on target column i."""

    # scikit-learn rule: __init__ only stores the settings, under the same names
    def __init__(self, ensembles=None, targets=None, verbose=True):
        self.ensembles = ensembles
        self.targets = targets
        self.verbose = verbose

    def fit(self, X, Y):
        """Train a fresh copy of ensembles[i] on target column i of Y, one disease after another."""
        Y = np.asarray(Y)
        self.estimators_ = []
        for i, ensemble in enumerate(self.ensembles):
            if self.verbose and self.targets:
                print(f"\n  --- {self.targets[i]}", flush=True)
            fitted = clone(ensemble).fit(X, Y[:, i])
            self.estimators_.append(fitted)
        return self

    def predict_proba(self, X) -> list:
        """One probability array per disease (the same output as MultiOutputClassifier)."""
        return [est.predict_proba(X) for est in self.estimators_]

    def predict(self, X) -> np.ndarray:
        """The predicted class of every disease: one row per person, one column per disease."""
        return np.column_stack([est.predict(X) for est in self.estimators_])
