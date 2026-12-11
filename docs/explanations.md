# Risk factors, what-if explanations and same-age comparison

Added in December 2026 after the supervisor meeting. Two problems were raised:

1. **The quick-check % looks too low.** A user who sees "3.9%" thinks there is nothing to worry
   about and skips the deep check.
2. **The deep-check explanation is too brief and not technical enough.** It should say *which*
   reading makes the risk high (for example, the blood pressure).

The % itself is unchanged. It is still the model's probability, which Chapter 4 evaluates. Three
things were added around it, all in the backend, with the app showing them.

| Part | File | What it gives |
|---|---|---|
| Risk factors | `backend/app/risk_factors.py` | Which of the user's answers or readings are outside the healthy range, as "3 of 7 risk factors", plus a note for each one: the value, the normal range and why it matters |
| What-if | `backend/app/explain.py` | For each risk factor that can change, the model's % if only that reading were healthy |
| Same-age comparison | `backend/app/peers.py`, `peer_rates.json` (made by `backend/build_peer_rates.py`) | Quick check only: how common the disease was among survey respondents of the same sex and age group |

## What-if (counterfactual) explanation

For every risk factor that can change, the model is run again with **only that reading** at a
healthy value. Everything else stays the same. The difference between the two estimates is how
much that reading raises *this* person's risk, as the model sees it (a counterfactual explanation,
Wachter et al., 2018). All the rows go to the model in one `predict_proba` call. Row 0 is the
person's own readings, so the % shown is exactly the same as before. `test_api.py` checks this.

- A what-if sentence is shown only when the healthy value **lowers** the estimate. For some
  people and readings, the model doesn't lower its estimate at the healthy value (for example,
  cholesterol 260 -> 190 for the test patient in the heart model). The note then gives only
  the medical facts.
- Age has no what-if, because it can't change.
- Notes are sorted by effect: the reading that raises the estimate most comes first.
- A risk factor counted for several quick-check diseases (for example smoking) needs only one
  what-if row. The multi-output model returns all three diseases for it.

Healthy values used: blood pressure 120 mmHg, cholesterol 190 mg/dL, BMI 22, HbA1c 5.4%,
glucose 100 mg/dL, maximum heart rate 85% of (220 - age), ST depression 0, ECG normal. Yes/no
factors (high BP, smoking, inactive, ...) are set to the healthy answer.

## Risk factors and their cut-offs

| Check | Risk factors (the "N") |
|---|---|
| Quick, diabetes (7) | age 45+, high BP, high cholesterol, BMI 23+, smoked, not active, no daily fruit/veg |
| Quick, heart disease (8) | age (men 45+, women 55+), high BP, high cholesterol, BMI 23+, smoked, not active, no daily fruit/veg, heavy drinking |
| Quick, stroke (8) | age 55+, high BP, high cholesterol, BMI 23+, smoked, not active, no daily fruit/veg, heavy drinking |
| Deep, heart (8) | age, resting BP 140+, cholesterol 240+, fasting sugar > 120, abnormal ECG, max heart rate < 85% of (220 - age), chest pain in the test, ST depression 1 mm+ |
| Deep, heart without stress test (5) | age, resting BP 140+, cholesterol 240+, fasting sugar > 120, abnormal ECG |
| Deep, stroke (6) | age 55+, hypertension, heart disease, average glucose 140+, BMI 23+, smokes |
| Deep, diabetes (7) | age 45+, hypertension, heart disease, HbA1c 5.7+, blood glucose 140+, BMI 23+, smokes |

Sources for the cut-offs:
- Blood pressure: below 120 normal, 140 or above high (Malaysian CPG Management of Hypertension, 5th ed., 2018).
- Cholesterol: below 200 desirable, 240 or above high (NCEP ATP III, 2002).
- BMI for Asian adults: 18.5-22.9 healthy, 23-27.4 overweight, 27.5+ obese (WHO Expert Consultation, 2004; Malaysian CPG Management of Obesity).
- HbA1c and glucose: HbA1c 5.7-6.4% prediabetes, 6.5%+ diabetes; 2-hour glucose 140-199 prediabetes, 200+ diabetes (ADA Standards of Care).
- Age: diabetes 45+ (CDC); heart disease men 45+ and women 55+ (NCEP ATP III); stroke risk roughly doubles every 10 years after 55 (AHA/ASA).
- Maximum heart rate: not reaching 85% of the age-predicted maximum is chronotropic incompetence (Brubaker & Kitzman, 2011).
- ST depression: 1 mm or more is an abnormal exercise test (ACC/AHA exercise testing guideline, Gibbons et al., 2002).
- Activity and diet: 150 minutes of moderate activity a week; 400 g of fruit and vegetables a day (WHO).
- Heavy drinking: more than 14 drinks a week for men, 7 for women (the BRFSS definition, as in `conversion.py`).

Note: the deep-check BMI note changed from "30 or above" (the WHO international cut-off) to the
Asian cut-offs above, because the app is for Malaysian users.

## Same-age comparison (quick check)

`python -m backend.build_peer_rates` counts, for each sex and age group (the same BRFSS age bands
as `conversion.py`), the % of the 253,680 BRFSS 2015 respondents who had each disease. Diabetes
counts prediabetes too, like the quick check's %. The whole survey gives 15.8 / 9.4 / 4.1%, the
same averages as the app's `disease.dart`. Group sizes run from 2,745 (women 18-24) to 18,271.
Young groups have very low rates (stroke 0.2-0.4%), so the app says "fewer than 1 in 100" and
gives no "N times" there.

## API fields (new; nothing old was removed)

- Quick, each result: `risk_factors {total, present[{id, label, risk_if_healthy}]}`, `explanation` (notes), `peer {sex, age_group, percent, people}`.
- Deep: `risk_factors` (same shape). `explanation` keeps its name and is saved to Firestore as before, but the notes are now the longer ones with the what-if sentence.

## Tests

- `python -m backend.tests.test_risk_factors`: cut-offs, age limits, what-if rows and ordering, peer lookup (no models needed).
- `python -m backend.tests.test_api`: every endpoint returns the new fields, and the what-if rows don't change the person's own %.
