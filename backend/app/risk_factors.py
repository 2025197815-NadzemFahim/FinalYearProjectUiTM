"""Risk factors: which of the user's answers or readings raise their risk, in plain words.

Added after the SV meeting in December 2026, which found the old notes "too brief and
not technical". Each risk factor found gives:
  - a short label for a chip in the app ("BMI 31.2"),
  - a note: the value, its normal range, and why it matters,
  - for readings that can change: the healthy value the what-if test uses
    (backend/app/explain.py runs the model again with that one reading changed).

The cut-offs follow standard guidelines (the thesis cites them):
  blood pressure   below 120 normal, 140 or above high (Malaysian CPG Hypertension 2018)
  cholesterol      below 200 desirable, 240 or above high (NCEP ATP III)
  BMI              Asian adults: 18.5-22.9 healthy, 23-27.4 overweight, 27.5 or above
                   obese (WHO Expert Consultation 2004; Malaysian CPG Obesity)
  HbA1c            below 5.7% normal, 5.7-6.4% prediabetes, 6.5% or above diabetes (ADA)
  blood glucose    below 140 normal after a meal, 200 or above suggests diabetes (ADA)
  age              diabetes 45 (CDC); heart disease men 45, women 55 (NCEP ATP III);
                   stroke 55 (risk doubles every 10 years after 55, AHA/ASA)
  alcohol          more than 14 drinks a week for men, 7 for women (the BRFSS definition)
  activity, diet   WHO: 150 minutes of activity a week; 400 g of fruit and vegetables a day
"""
from dataclasses import dataclass

from backend.app import conversion

# Healthy values used by the what-if test
HEALTHY_BP = 120            # mmHg, normal blood pressure
HEALTHY_CHOLESTEROL = 190   # mg/dL, below the "desirable" limit of 200
HEALTHY_BMI = 22            # inside the healthy range for Asian adults (18.5-22.9)
HEALTHY_HBA1C = 5.4         # %, normal (below 5.7)
HEALTHY_GLUCOSE = 100       # mg/dL, normal

# Sentences used by more than one check
WHY_BP = "High blood pressure strains the heart and damages blood vessels over time."
WHY_CHOLESTEROL = "Extra cholesterol builds up in the artery walls and narrows them."
WHY_BMI = "Extra body weight raises blood pressure, blood sugar and cholesterol."
WHY_GLUCOSE = "High blood sugar damages blood vessels over time."


@dataclass
class Factor:
    """One risk factor the user has."""
    id: str                     # short name the app uses, e.g. to pick a "how to lower it" video
    label: str                  # short text for a chip, e.g. "BMI 31.2"
    note: str                   # the value, its normal range and why it matters
    change: dict | None = None  # model columns -> healthy values for the what-if (None = can't change)
    if_healthy: str = ""        # start of the what-if sentence, e.g. "With a BMI of 22"


# The risk factors each check looks at: the "N" in "3 of N risk factors"
QUICK_RISK_FACTORS = {
    "diabetes": ["age", "high_bp", "high_chol", "bmi", "smoking", "inactive", "diet"],
    "heart_disease": ["age", "high_bp", "high_chol", "bmi", "smoking", "inactive", "diet",
                      "alcohol"],
    "stroke": ["age", "high_bp", "high_chol", "bmi", "smoking", "inactive", "diet", "alcohol"],
}
DEEP_RISK_FACTORS = {
    "heart": ["age", "high_bp", "high_chol", "high_sugar", "ecg", "max_heart_rate",
              "exercise_angina", "st_depression"],
    "heart_reduced": ["age", "high_bp", "high_chol", "high_sugar", "ecg"],
    "stroke": ["age", "high_bp", "heart_disease", "glucose", "bmi", "smoking"],
    "diabetes": ["age", "high_bp", "heart_disease", "hba1c", "glucose", "bmi", "smoking"],
}


# ------------------------------------------------------------ shared factors
def age_factor(age: int, sex: str, disease: str) -> Factor | None:
    """Age, if it is past the age from which the disease becomes more common."""
    if disease == "diabetes":
        limit = 45
        why = "Type 2 diabetes becomes more common from age 45."
    elif disease == "stroke":
        limit = 55
        why = "The risk of stroke roughly doubles every 10 years after age 55."
    else:
        # Heart disease starts earlier in men than in women
        limit = 45 if sex == "male" else 55
        why = "The risk of heart disease rises from age 45 in men and 55 in women."

    if age < limit:
        return None
    # Age can't change, so there is no what-if for it
    return Factor("age", f"Age {age}", f"You are {age}. {why}")


def bmi_factor(bmi: float, column: str) -> Factor | None:
    """BMI 23 or above (overweight or obese for Asian adults). column = the model's BMI column."""
    if bmi < 23:
        return None
    # Which range the BMI is in
    if bmi >= 27.5:
        status = "in the obese range for Asian adults (27.5 or above)"
    else:
        status = "in the overweight range for Asian adults (23 to 27.4)"

    value = f"{bmi:.1f}"
    note = f"BMI {value} is {status}; a healthy BMI is 18.5 to 22.9. {WHY_BMI}"
    return Factor("bmi", f"BMI {value}", note,
                  change={column: HEALTHY_BMI}, if_healthy=f"With a BMI of {HEALTHY_BMI}")


def glucose_factor(glucose: float, column: str, name: str) -> Factor | None:
    """Blood glucose of 140 mg/dL or above. name = how the form calls it."""
    if glucose < 140:
        return None
    # Which range the glucose is in
    if glucose >= 200:
        status = "very high: 200 mg/dL or above suggests diabetes"
    else:
        status = "above normal: below 140 mg/dL is normal two hours after a meal"

    value = f"{glucose:g}"
    note = f"{name} {value} mg/dL is {status}. {WHY_GLUCOSE}"
    return Factor("glucose", f"{name} {value} mg/dL", note,
                  change={column: HEALTHY_GLUCOSE},
                  if_healthy=f"With a glucose level of {HEALTHY_GLUCOSE} mg/dL")


# ------------------------------------------------------------ quick check
def quick_factors(q, disease: str) -> list[Factor]:
    """The quick-check risk factors this person has, for one disease
    ("diabetes", "heart_disease" or "stroke"). q = QuickPredictionInput.
    The what-if changes use the BRFSS column names (conversion.py)."""
    counted = QUICK_RISK_FACTORS[disease]
    found = []

    # Age
    age = age_factor(q.age, q.sex, disease)
    if age is not None:
        found.append(age)

    # High blood pressure and high cholesterol (what a doctor told them)
    if q.high_blood_pressure:
        found.append(Factor(
            "high_bp", "High blood pressure",
            f"You have been told you have high blood pressure. {WHY_BP}",
            change={"HighBP": 0}, if_healthy="Without high blood pressure"))
    if q.high_cholesterol:
        found.append(Factor(
            "high_chol", "High cholesterol",
            f"You have been told you have high cholesterol. {WHY_CHOLESTEROL}",
            change={"HighChol": 0}, if_healthy="Without high cholesterol"))

    # BMI from weight and height
    body_mass_index = conversion.bmi(q.weight_kg, q.height_cm)
    weight = bmi_factor(body_mass_index, "BMI")
    if weight is not None:
        found.append(weight)

    # Smoking
    if q.smoked_100_cigarettes:
        found.append(Factor(
            "smoking", "Smoking",
            "You have smoked at least 100 cigarettes in your life. Smoking damages blood "
            "vessels and makes the body less sensitive to insulin.",
            change={"Smoker": 0}, if_healthy="If you had never smoked"))

    # Physical activity
    if not q.physically_active_last_30_days:
        found.append(Factor(
            "inactive", "Not physically active",
            "You were not physically active in the past 30 days. Regular activity lowers "
            "blood pressure, blood sugar and weight; WHO recommends at least 150 minutes of "
            "moderate activity a week.",
            change={"PhysActivity": 1}, if_healthy="If you were physically active"))

    # Fruit and vegetables
    missing_food = []
    if not q.eats_fruit_daily:
        missing_food.append("fruit")
    if not q.eats_vegetables_daily:
        missing_food.append("vegetables")
    if missing_food:
        foods = " and ".join(missing_food)
        found.append(Factor(
            "diet", f"No daily {foods}",
            f"You do not eat {foods} every day. Fruit and vegetables help control weight, "
            "blood pressure and cholesterol; WHO recommends at least 400 g (five portions) a day.",
            change={"Fruits": 1, "Veggies": 1},
            if_healthy="If you ate fruit and vegetables every day"))

    # Heavy drinking (only counted for heart disease and stroke)
    heavy = conversion.heavy_drinker(q.alcohol_drinks_per_week, q.sex)
    if "alcohol" in counted and heavy:
        limit = 14 if q.sex == "male" else 7
        who = "men" if q.sex == "male" else "women"
        found.append(Factor(
            "alcohol", "Heavy drinking",
            f"You have more than {limit} drinks a week, the limit for {who}. "
            "Heavy drinking raises blood pressure "
            "and the risk of stroke and heart disease.",
            change={"HvyAlcoholConsump": 0}, if_healthy="If you drank within the limit"))

    # Keep only the factors this disease counts
    return [f for f in found if f.id in counted]


# ------------------------------------------------------------ deep checks
def heart_factors(b, with_stress_test: bool) -> list[Factor]:
    """Heart deep check (HeartInput, or HeartReducedInput without a stress test).
    The what-if changes use the UCI column names (main.py predict_heart)."""
    found = []

    age = age_factor(b.age, b.sex, "heart_disease")
    if age is not None:
        found.append(age)

    # Resting blood pressure
    if b.resting_bp >= 140:
        value = f"{b.resting_bp:g}"
        found.append(Factor(
            "high_bp", f"Blood pressure {value} mmHg",
            f"Resting blood pressure {value} mmHg is high: 140 mmHg or above is high blood "
            f"pressure, and below 120 is normal. {WHY_BP}",
            change={"trestbps": HEALTHY_BP},
            if_healthy=f"With a blood pressure of {HEALTHY_BP} mmHg"))

    # Total cholesterol
    if b.cholesterol >= 240:
        value = f"{b.cholesterol:g}"
        found.append(Factor(
            "high_chol", f"Cholesterol {value} mg/dL",
            f"Total cholesterol {value} mg/dL is high: 240 mg/dL or above is high, and below "
            f"200 is desirable. {WHY_CHOLESTEROL}",
            change={"chol": HEALTHY_CHOLESTEROL},
            if_healthy=f"With a cholesterol of {HEALTHY_CHOLESTEROL} mg/dL"))

    # Fasting blood sugar (the form's mg/dL value arrives as "over 120: yes/no")
    if b.fasting_blood_sugar_over_120:
        found.append(Factor(
            "high_sugar", "Fasting blood sugar over 120",
            "Fasting blood sugar is above 120 mg/dL: below 100 is normal, and 126 or above "
            f"suggests diabetes. {WHY_GLUCOSE}",
            change={"fbs": False}, if_healthy="With a normal fasting blood sugar"))

    # Resting ECG
    if b.resting_ecg == "lv hypertrophy":
        found.append(Factor(
            "ecg", "ECG: thickened heart wall",
            "Your resting ECG shows left ventricular hypertrophy (a thickened heart wall), "
            "which is often caused by long-term high blood pressure.",
            change={"restecg": "normal"}, if_healthy="With a normal resting ECG"))
    elif b.resting_ecg == "st-t abnormality":
        found.append(Factor(
            "ecg", "ECG: ST-T abnormality",
            "Your resting ECG shows an ST-T wave abnormality, which can be a sign that the "
            "heart muscle is not getting enough blood.",
            change={"restecg": "normal"}, if_healthy="With a normal resting ECG"))

    # The three stress-test readings (full heart check only)
    if with_stress_test:
        found.extend(stress_test_factors(b))
    return found


def stress_test_factors(b) -> list[Factor]:
    """Maximum heart rate, chest pain and ST depression from an exercise stress test."""
    found = []

    # Maximum heart rate: below 85% of the expected maximum (220 - age) is too low
    expected = round(0.85 * (220 - b.age))
    if b.max_heart_rate < expected:
        value = f"{b.max_heart_rate:g}"
        found.append(Factor(
            "max_heart_rate", f"Max heart rate {value} bpm",
            f"Your maximum heart rate in the stress test, {value} bpm, is below 85% of the "
            f"expected maximum for your age (85% of 220 - {b.age} = {expected} bpm). Not "
            "reaching the expected heart rate during exercise is linked to heart disease.",
            change={"thalch": expected},
            if_healthy=f"With a maximum heart rate of {expected} bpm"))

    # Chest pain during the test
    if b.exercise_induced_angina:
        found.append(Factor(
            "exercise_angina", "Chest pain during exercise",
            "You had chest pain during the stress test. This is a warning sign that the heart "
            "muscle may not get enough blood when it works harder (angina).",
            change={"exang": False}, if_healthy="Without chest pain during the test"))

    # ST depression of 1 mm or more
    if b.st_depression >= 1:
        value = f"{b.st_depression:g}"
        found.append(Factor(
            "st_depression", f"ST depression {value} mm",
            f"ST depression of {value} mm during the stress test is abnormal: 1 mm or more can "
            "mean the heart muscle is not getting enough blood during exercise.",
            change={"oldpeak": 0}, if_healthy="Without ST depression"))
    return found


def stroke_factors(b) -> list[Factor]:
    """Stroke deep check (StrokeInput). The what-if changes use the stroke dataset's columns."""
    found = []

    age = age_factor(b.age, b.sex, "stroke")
    if age is not None:
        found.append(age)

    if b.hypertension:
        found.append(Factor(
            "high_bp", "High blood pressure",
            "You have high blood pressure, the strongest risk factor for stroke that can be "
            f"changed. {WHY_BP}",
            change={"hypertension": False}, if_healthy="Without high blood pressure"))
    if b.heart_disease:
        found.append(Factor(
            "heart_disease", "Heart disease",
            "You have heart disease, which raises the risk of stroke, for example through "
            "blood clots that form in the heart.",
            change={"heart_disease": False}, if_healthy="Without heart disease"))

    glucose = glucose_factor(b.avg_glucose_level, "avg_glucose_level", "Average glucose")
    if glucose is not None:
        found.append(glucose)

    weight = bmi_factor(b.bmi, "bmi")
    if weight is not None:
        found.append(weight)

    if b.smoking_status == "smokes":
        found.append(Factor(
            "smoking", "Smoking",
            "You smoke. Smoking damages blood vessels and makes blood more likely to clot.",
            change={"smoking_status": "never smoked"}, if_healthy="If you had never smoked"))
    return found


def diabetes_factors(b) -> list[Factor]:
    """Diabetes deep check (DiabetesInput). The what-if changes use the diabetes dataset's columns."""
    found = []

    age = age_factor(b.age, b.sex, "diabetes")
    if age is not None:
        found.append(age)

    if b.hypertension:
        found.append(Factor(
            "high_bp", "High blood pressure",
            "You have high blood pressure. High blood pressure and type 2 diabetes often occur "
            "together and share causes such as extra body weight.",
            change={"hypertension": False}, if_healthy="Without high blood pressure"))
    if b.heart_disease:
        found.append(Factor(
            "heart_disease", "Heart disease",
            "You have heart disease. Heart disease and diabetes often occur together because "
            "they share causes such as high blood pressure and extra body weight.",
            change={"heart_disease": False}, if_healthy="Without heart disease"))

    # HbA1c: average blood sugar over the past 2-3 months
    if b.hba1c_level >= 5.7:
        if b.hba1c_level >= 6.5:
            status = "in the diabetes range (6.5% or above)"
        else:
            status = "in the prediabetes range (5.7% to 6.4%)"
        value = f"{b.hba1c_level:g}"
        found.append(Factor(
            "hba1c", f"HbA1c {value}%",
            f"HbA1c {value}% is {status}; below 5.7% is normal. HbA1c shows your average "
            "blood sugar over the past 2 to 3 months.",
            change={"HbA1c_level": HEALTHY_HBA1C}, if_healthy=f"With an HbA1c of {HEALTHY_HBA1C}%"))

    glucose = glucose_factor(b.blood_glucose_level, "blood_glucose_level", "Blood glucose")
    if glucose is not None:
        found.append(glucose)

    weight = bmi_factor(b.bmi, "bmi")
    if weight is not None:
        found.append(weight)

    if b.smoking_history == "current":
        found.append(Factor(
            "smoking", "Smoking",
            "You smoke. Smoking makes the body less sensitive to insulin.",
            change={"smoking_history": "never"}, if_healthy="If you had never smoked"))
    return found
