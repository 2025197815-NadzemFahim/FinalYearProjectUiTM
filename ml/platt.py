"""Platt scaling: rescale a yes/no model's risk percentages so they match real rates.

A model can rank people well but still give percentages that are too cautious
(squeezed towards the middle) or too extreme. Platt scaling (Platt, 1999) fixes
this with a logistic curve on the log-odds of the model's own probability:

    new p = 1 / (1 + exp(-(slope * log(p / (1 - p)) + intercept)))

slope > 1 spreads the percentages out, slope < 1 pulls them in, and the
intercept moves them all up or down. slope = 1 with intercept = 0 changes nothing.
The two numbers are learned from out-of-fold probabilities of the TRAINING set,
never from the test set.

The curve only goes up, so the order of the people stays the same: ROC-AUC and
PR-AUC do not change, and moving the decision threshold through the same curve
flags exactly the same people. Only the percentages change.

With a few hundred training rows, Platt scaling is preferred over isotonic
regression, which needs more data (Niculescu-Mizil & Caruana, 2005).
"""
import numpy as np
from sklearn.linear_model import LogisticRegression

# Probabilities are kept away from exactly 0 and 1, whose log-odds are infinite
EDGE = 1e-6


def log_odds(p):
    """log(p / (1 - p)) of each probability."""
    p = np.clip(np.asarray(p, dtype=float), EDGE, 1 - EDGE)
    return np.log(p / (1 - p))


def fit_platt(p, y) -> tuple:
    """Learn (slope, intercept) from out-of-fold probabilities p and the true labels y."""
    z = log_odds(p).reshape(-1, 1)
    # C = infinity: no penalty, a plain logistic regression on the log-odds
    lr = LogisticRegression(C=np.inf)
    lr.fit(z, np.asarray(y).astype(int))
    slope = float(lr.coef_[0, 0])
    intercept = float(lr.intercept_[0])

    # A slope of 0 or below would flatten or reverse the order of the people: refuse it
    if slope <= 0:
        raise ValueError(f"Platt slope {slope:.3f} is not positive")
    return slope, intercept


def apply_platt(p, slope, intercept):
    """The rescaled probabilities."""
    return 1 / (1 + np.exp(-(slope * log_odds(p) + intercept)))


class PlattCalibrated:
    """A trained yes/no ensemble with Platt-scaled probabilities.

    It answers predict_proba() and predict() like the ensemble inside it, so the
    backend could load it in place of the ensemble. The decision threshold is moved
    through the same curve, so predict() flags exactly the same people.
    """

    def __init__(self, model, slope, intercept):
        self.model = model
        self.slope = slope
        self.intercept = intercept
        self.classes_ = model.classes_
        # The ensemble's own threshold, moved onto the new scale
        threshold = model.thresholds_["stacked_ensemble"]
        self.thresholds_ = {"stacked_ensemble": float(apply_platt(threshold, slope, intercept))}

    def predict_proba(self, X):
        """[P(no disease), P(disease)] for each person, after Platt scaling."""
        p = self.model.predict_proba(X)[:, 1]
        q = apply_platt(p, self.slope, self.intercept)
        return np.column_stack([1 - q, q])

    def predict(self, X):
        """1 = flagged (at or above the threshold), 0 = not flagged."""
        p = self.predict_proba(X)[:, 1]
        return (p >= self.thresholds_["stacked_ensemble"]).astype(int)
