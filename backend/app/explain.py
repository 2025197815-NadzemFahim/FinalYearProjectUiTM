"""What-if explanations: how much each risk factor raises the model's estimate.

For every risk factor that can change (backend/app/risk_factors.py), the model is run
again with only that reading set to a healthy value. The difference between the two
estimates shows how much that reading raises this person's risk, in the model's own
view. This is a counterfactual ("what if") explanation (Wachter et al., 2018). All the
rows go to the model together, so a check still needs only one model call.

Example: blood pressure 150 -> 77.3%; the same readings with blood pressure 120 -> 61.2%.
The note then ends with "With a blood pressure of 120 mmHg, the model's estimate would
be 61.2% instead of 77.3%."
"""


def percent_text(percent: float) -> str:
    """61.2 -> "61.2%", 26.0 -> "26%", 0.0 -> "less than 0.1%" (the API rounds to one decimal)."""
    if percent < 0.1:
        return "less than 0.1%"
    return f"{percent:g}%"


def what_if_rows(row: dict, factors: list) -> list[dict]:
    """The person's own readings first, then one copy per factor that can change,
    with only that factor's reading(s) set to the healthy value."""
    rows = [row]
    for factor in factors:
        if factor.change:
            changed = dict(row)
            changed.update(factor.change)
            rows.append(changed)
    return rows


def explain(factors: list, risk: float, risks_if_healthy: list[float]) -> tuple[list, list]:
    """Put the what-if results together with the risk factors.

    risks_if_healthy = the model's % for rows 1, 2, ... of what_if_rows (same order).
    Returns (risk factors for the app, notes for the user). Both start with the factor
    that raises the estimate the most; factors without a what-if (age) come last.
    """
    # The estimate with each changeable factor at its healthy value
    changeable = [f for f in factors if f.change]
    risk_after = {}
    for factor, after in zip(changeable, risks_if_healthy):
        # Kept only if the healthy value really lowers the estimate. For a few readings
        # the training data runs the other way for some people; the note then only
        # gives the medical facts, without a what-if sentence.
        if after < risk:
            risk_after[factor.id] = after

    # Biggest drop first; factors without a what-if keep their order at the end
    with_effect = [f for f in factors if f.id in risk_after]
    with_effect.sort(key=lambda f: risk - risk_after[f.id], reverse=True)
    without_effect = [f for f in factors if f.id not in risk_after]
    ordered = with_effect + without_effect

    present = []
    notes = []
    for factor in ordered:
        after = risk_after.get(factor.id)
        present.append({"id": factor.id, "label": factor.label, "risk_if_healthy": after})

        # The note, plus the what-if sentence when there is one
        if after is None:
            notes.append(factor.note)
        else:
            what_if = (f"{factor.if_healthy}, the model's estimate would be "
                       f"{percent_text(after)} instead of {percent_text(risk)}.")
            notes.append(f"{factor.note} {what_if}")
    return present, notes
