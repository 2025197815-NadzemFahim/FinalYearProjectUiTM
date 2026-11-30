"""A model that averages the risk of several trained models (a "blend").

Used by ml/heart_blend_experiment.py. It lives in its own small file so that a saved
blend can be loaded anywhere (for example by the API) with joblib, like any other model.

To the API a blend looks the same as a StackedEnsemble: it has predict_proba(),
predict() and thresholds_["stacked_ensemble"].
"""
import numpy as np


class BlendedModel:
    """Risk = the weighted average of the risks of its parts (weights add up to 1)."""

    def __init__(self, parts, weights, threshold, names):
        self.parts = list(parts)                             # the trained models
        weights = np.asarray(weights, dtype=float)
        self.weights = weights / weights.sum()               # e.g. [0.5, 0.5]
        self.names = list(names)                             # what each part is, for people
        self.thresholds_ = {"stacked_ensemble": float(threshold)}
        self.classes_ = self.parts[0].classes_               # [0, 1]
        self.feature_names_in_ = self.parts[0].feature_names_in_

    def predict_proba(self, X):
        """Average of the parts' probabilities: one row per patient, columns [no, yes]."""
        return sum(w * part.predict_proba(X) for w, part in zip(self.weights, self.parts))

    def predict(self, X):
        """1 = "heart disease likely" when the blended risk reaches the threshold."""
        risk = self.predict_proba(X)[:, 1]
        return (risk >= self.thresholds_["stacked_ensemble"]).astype(int)
