"""Outside test: how do the app's SAVED models do on data from other sources?

Every model was tested on a 20% "home" test set from its own dataset. Here the
same saved models (the files the API serves, nothing retrained) are tested on
people from a different source, and the two results are compared:

    quick check     BRFSS 2023 (CDC survey, 8 years after the 2015 training data)
    deep heart      1,000 patients from a hospital in India (Mendeley, 2021)
                    303 patients from a hospital in Iran (Z-Alizadeh Sani, UCI; no
                    stress test, so only the heart model without a stress test)
    deep stroke     NHANES 2021-2023 (CDC health survey with blood tests)
    deep diabetes   NHANES 2021-2023

    python -m ml.outside_test --prepare   build the small test files (once, ~5 min: BRFSS is 1.2 GB)
    python -m ml.outside_test --deep      the deep-check models (~1 min)
    python -m ml.outside_test --quick     the quick-check model (needs ~5 GB free memory: stop uvicorn first)

The downloaded files are in data/raw/external/ (never changed); the test files
go to data/processed/external/. Results: ml/reports/outside_test_deep.json and
ml/reports/outside_test_quick.json.

Readings an outside source does not have are left empty, and the model fills
them in the same way it fills any missing reading (the training median or the
most common answer). This affects Fruits and Veggies (not asked in BRFSS 2023)
and the stroke model's work_type and Residence_type (not in NHANES).
"""
import argparse
import json
import re
import time
import xml.etree.ElementTree as ET
import zipfile

import joblib
import numpy as np
import pandas as pd

from ml import config
from ml.data import load_layer2, prepare_features
from ml.evaluate import decide
from ml.hospital_test import pct, scores
from ml.train import layer1_split, layer2_split

EXTERNAL = config.RAW / "external"              # the downloads (never changed)
PREPARED = config.PROCESSED / "external"        # the test files made from them
QUICK_SAMPLE = 50_000    # BRFSS 2023 people scored: about the size of the home test set (50,736)

# The same model files the API serves (backend/app/main.py MODEL_FILES)
MODEL_FILES = {
    "layer1_general": "layer1_general.joblib",
    "layer2_heart": "layer2_heart.joblib",
    "layer2_heart_reduced": ("registry/layer2_heart_reduced_stack-xgb-rf-knn-lgbm"
                             "_uci-v1_f1-0.817_20261119-2232.joblib"),
    "layer2_stroke": ("registry/layer2_stroke_full_stack-xgb-rf-knn-lgbm"
                      "_kaggle-v1_f1-0.263_20261125-2025.joblib"),
    "layer2_diabetes": "layer2_diabetes.joblib",
}

# The deep-check tests. low_below = the app's "green" cut-off for that check
# (the same numbers as RiskCheck in mobile/lib/models/disease.dart)
DEEP_TESTS = [
    {"title": "heart (full) - India", "model": "layer2_heart", "disease": "heart",
     "outside": "india_heart.csv", "source": "Indian hospital (Mendeley 2021)", "low_below": 41.7},
    {"title": "heart (no stress test) - India", "model": "layer2_heart_reduced", "disease": "heart",
     "outside": "india_heart.csv", "source": "Indian hospital (Mendeley 2021)", "low_below": 36.8},
    {"title": "heart (no stress test) - Iran", "model": "layer2_heart_reduced", "disease": "heart",
     "outside": "iran_heart.csv", "source": "Iranian hospital (Z-Alizadeh Sani)", "low_below": 36.8},
    {"title": "stroke", "model": "layer2_stroke", "disease": "stroke",
     "outside": "nhanes_stroke.csv", "source": "NHANES 2021-2023", "low_below": 4.9},
    {"title": "diabetes", "model": "layer2_diabetes", "disease": "diabetes",
     "outside": "nhanes_diabetes.csv", "source": "NHANES 2021-2023", "low_below": 8.8},
]

# The quick check's "green" cut-off for each disease (RiskCheck quickHeart / quickStroke / quickDiabetes)
QUICK_LOW_BELOW = {"Diabetes_012": 15.8, "HeartDiseaseorAttack": 9.4, "Stroke": 4.1}

# BRFSS 2023 questions that match the 19 quick-check readings and the 3 diseases
BRFSS_2023_COLUMNS = ["DIABETE4", "_RFHYPE6", "TOLDHI3", "_CHOLCH3", "_BMI5", "SMOKE100",
                      "CVDSTRK3", "_MICHD", "_TOTINDA", "_RFDRHV8", "_HLTHPL1", "MEDCOST1",
                      "GENHLTH", "MENTHLTH", "PHYSHLTH", "DIFFWALK", "_SEX", "_AGEG5YR",
                      "EDUCA", "INCOME3"]


# ================================================================ helpers
def _yes_no(s: pd.Series) -> pd.Series:
    """A survey yes/no answer: 1 = yes -> 1, 2 = no -> 0; anything else
    (don't know, refused, not asked) -> missing."""
    return s.map({1.0: 1, 2.0: 0})


def _days(s: pd.Series) -> pd.Series:
    """'How many days in the past 30 ...': 88 = none -> 0, 1-30 kept,
    77 / 99 (don't know / refused) -> missing."""
    days = s.where(s.between(1, 30))
    days[s == 88] = 0
    return days


def _save(df: pd.DataFrame, name: str):
    """Save one test file and print how many people it has."""
    PREPARED.mkdir(parents=True, exist_ok=True)
    df.to_csv(PREPARED / name, index=False)
    print(f"  saved data/processed/external/{name}: {len(df):,} people")


# ================================================================ --prepare
def prepare_brfss_2023():
    """BRFSS 2023 -> the 19 readings and 3 diseases, coded exactly like the 2015 training file."""
    t0 = time.time()

    # Read straight from the downloaded zip (the 1.2 GB file inside is not kept on
    # disk), in parts, keeping only the columns we need
    parts = []
    with zipfile.ZipFile(EXTERNAL / "brfss_2023" / "LLCP2023XPT.zip") as book:
        name = book.namelist()[0]       # "LLCP2023.XPT " (the CDC name ends in a space)
        with book.open(name) as xpt:
            for chunk in pd.read_sas(xpt, format="xport", chunksize=50_000):
                parts.append(chunk[BRFSS_2023_COLUMNS])
    raw = pd.concat(parts, ignore_index=True)
    print(f"  BRFSS 2023: {len(raw):,} people read ({time.time() - t0:.0f}s)")

    out = pd.DataFrame(index=raw.index)
    # Diseases (the answers the model is checked against)
    out["Diabetes_012"] = raw["DIABETE4"].map({1.0: 2, 2.0: 0, 3.0: 0, 4.0: 1})  # 2 = only in pregnancy -> no
    out["HeartDiseaseorAttack"] = _yes_no(raw["_MICHD"])
    out["Stroke"] = _yes_no(raw["CVDSTRK3"])
    # The 19 readings, in the order of config.BRFSS_FEATURES
    out["HighBP"] = raw["_RFHYPE6"].map({1.0: 0, 2.0: 1})          # calculated: 2 = has high BP
    out["HighChol"] = _yes_no(raw["TOLDHI3"])
    out["CholCheck"] = raw["_CHOLCH3"].map({1.0: 1, 2.0: 0, 3.0: 0})  # 1 = checked in the last 5 years
    out["BMI"] = (raw["_BMI5"] / 100).round()                       # whole numbers, like the 2015 file
    out["Smoker"] = _yes_no(raw["SMOKE100"])
    out["PhysActivity"] = _yes_no(raw["_TOTINDA"])
    out["Fruits"] = np.nan                                         # not asked in 2023
    out["Veggies"] = np.nan                                        # not asked in 2023
    out["HvyAlcoholConsump"] = raw["_RFDRHV8"].map({1.0: 0, 2.0: 1})  # calculated: 2 = heavy drinker
    out["AnyHealthcare"] = _yes_no(raw["_HLTHPL1"])
    out["NoDocbcCost"] = _yes_no(raw["MEDCOST1"])
    out["GenHlth"] = raw["GENHLTH"].where(raw["GENHLTH"].between(1, 5))
    out["MentHlth"] = _days(raw["MENTHLTH"])
    out["PhysHlth"] = _days(raw["PHYSHLTH"])
    out["DiffWalk"] = _yes_no(raw["DIFFWALK"])
    out["Sex"] = raw["_SEX"].map({1.0: 1, 2.0: 0})                   # 1 = male, 0 = female
    out["Age"] = raw["_AGEG5YR"].where(raw["_AGEG5YR"].between(1, 13))  # 13 age groups; 14 = unknown
    out["Education"] = raw["EDUCA"].where(raw["EDUCA"].between(1, 6))
    # 2015 had 8 income groups (8 = $75,000 or more); 2023 splits that top group into 8-11
    income = raw["INCOME3"].where(raw["INCOME3"].between(1, 11))
    out["Income"] = income.clip(upper=8)

    # Keep people with every answer, like the 2015 file (Fruits and Veggies are empty for everyone)
    needed = [c for c in out.columns if c not in ("Fruits", "Veggies")]
    complete = out.dropna(subset=needed)
    print(f"  {len(complete):,} people with every answer")

    # Score a random 50,000 of them: about the size of the home test set
    sample = complete.sample(n=QUICK_SAMPLE, random_state=config.RANDOM_STATE)
    _save(sample, "brfss_2023.csv")


def load_nhanes() -> pd.DataFrame:
    """All the NHANES 2021-2023 answers we need, one row per person (joined on SEQN, the person's id)."""
    folder = EXTERNAL / "nhanes_2021_2023"
    people = pd.read_sas(folder / "DEMO_L.xpt", format="xport")
    for name in ["BPQ_L", "MCQ_L", "SMQ_L", "BMX_L", "GHB_L", "GLU_L", "DIQ_L"]:
        part = pd.read_sas(folder / f"{name}.xpt", format="xport")
        people = people.merge(part, on="SEQN", how="left")
    return people


def nhanes_smoking(n: pd.DataFrame) -> pd.Series:
    """never / current / former smoker from two questions (missing when unknown)."""
    smoked_100 = n["SMQ020"] == 1           # smoked at least 100 cigarettes in their life
    never = n["SMQ020"] == 2
    smokes_now = n["SMQ040"].isin([1.0, 2.0])  # every day or some days
    stopped = n["SMQ040"] == 3.0               # not at all now

    smoking = pd.Series(np.nan, index=n.index, dtype=object)
    smoking[never] = "never"
    smoking[smoked_100 & smokes_now] = "current"
    smoking[smoked_100 & stopped] = "former"
    return smoking


def nhanes_heart_disease(n: pd.DataFrame) -> pd.Series:
    """1 if a doctor ever said heart failure, coronary heart disease, angina or heart
    attack; 0 if they answered no to all four; missing otherwise."""
    answers = n[["MCQ160B", "MCQ160C", "MCQ160D", "MCQ160E"]]
    heart = pd.Series(np.nan, index=n.index)
    heart[(answers == 2).all(axis=1)] = 0
    heart[(answers == 1).any(axis=1)] = 1
    return heart


def prepare_nhanes():
    """NHANES 2021-2023 -> one test file for the stroke model and one for the diabetes model."""
    n = load_nhanes()
    print(f"  NHANES 2021-2023: {len(n):,} people")

    # Only adults (the stroke and heart questions are asked from age 20) who did
    # the morning fasting blood test (the only glucose NHANES measures)
    adults = (n["RIDAGEYR"] >= 20) & n["LBXGLU"].notna()
    n = n.loc[adults]
    print(f"  {len(n):,} adults with a fasting glucose test")

    gender = n["RIAGENDR"].map({1.0: "Male", 2.0: "Female"})
    hypertension = _yes_no(n["BPQ020"])          # ever told you had high blood pressure
    heart_disease = nhanes_heart_disease(n)
    smoking = nhanes_smoking(n)

    # ---- diabetes: the deep check's 8 readings; the answer = a doctor ever said diabetes
    diabetes = pd.DataFrame({
        "gender": gender,
        "age": n["RIDAGEYR"],
        "hypertension": hypertension,
        "heart_disease": heart_disease,
        "smoking_history": smoking.map({"never": "never", "current": "current",
                                        "former": "former"}).fillna("No Info"),
        "bmi": n["BMXBMI"],
        "HbA1c_level": n["LBXGH"],
        "blood_glucose_level": n["LBXGLU"],
        "diabetes": n["DIQ010"].map({1.0: 1, 2.0: 0, 3.0: 0}),   # 3 = borderline -> no
    })
    _save(diabetes.dropna(), "nhanes_diabetes.csv")

    # ---- stroke: 8 of the deep check's 10 readings; the answer = a doctor ever said stroke
    stroke = pd.DataFrame({
        "gender": gender,
        "age": n["RIDAGEYR"],
        "hypertension": hypertension,
        "heart_disease": heart_disease,
        # 1 = married or living with a partner, 2 = widowed/divorced/separated, 3 = never married
        "ever_married": n["DMDMARTZ"].map({1.0: "Yes", 2.0: "Yes", 3.0: "No"}),
        "work_type": np.nan,          # not in NHANES: the model fills it in
        "Residence_type": np.nan,     # not in NHANES: the model fills it in
        "avg_glucose_level": n["LBXGLU"],
        "bmi": n["BMXBMI"],
        "smoking_status": smoking.map({"never": "never smoked", "current": "smokes",
                                       "former": "formerly smoked"}).fillna("Unknown"),
        "stroke": _yes_no(n["MCQ160F"]),
    })
    needed = [c for c in stroke.columns if c not in ("work_type", "Residence_type")]
    _save(stroke.dropna(subset=needed), "nhanes_stroke.csv")


def prepare_india_heart():
    """The Indian hospital file -> the same column names and codes as the UCI training file."""
    raw = pd.read_csv(EXTERNAL / "india_heart" / "Cardiovascular_Disease_Dataset.csv")
    # Codes from the dataset's description PDF (they follow the UCI scheme)
    heart = pd.DataFrame({
        "age": raw["age"],
        "sex": raw["gender"].map({1: "Male", 0: "Female"}),
        "cp": raw["chestpain"].map({0: "typical angina", 1: "atypical angina",
                                    2: "non-anginal", 3: "asymptomatic"}),
        "trestbps": raw["restingBP"],
        # A cholesterol of 0 is impossible: missing, exactly as in the training data
        "chol": raw["serumcholestrol"].mask(raw["serumcholestrol"] == 0),
        "fbs": raw["fastingbloodsugar"],          # 1 = over 120 mg/dl, 0 = not
        "restecg": raw["restingrelectro"].map({0: "normal", 1: "st-t abnormality",
                                               2: "lv hypertrophy"}),
        "thalch": raw["maxheartrate"],
        "exang": raw["exerciseangia"],             # 1 = yes, 0 = no
        "oldpeak": raw["oldpeak"],
        "target": raw["target"],
    })

    # Make sure these are NEW patients: none should match a UCI training patient
    uci = pd.read_csv(config.LAYER2["heart"]["file"])
    key = ["age", "trestbps", "chol", "thalch", "oldpeak"]
    uci_rows = set(map(tuple, uci[key].astype(float).round(1).astype(str).values))
    india_rows = heart[key].astype(float).round(1).astype(str).values
    repeats = sum(tuple(row) in uci_rows for row in india_rows)
    print(f"  Indian hospital: {len(heart):,} patients, {repeats} of them also in the UCI file")
    heart_sanity("India", heart)
    _save(heart, "india_heart.csv")


def heart_sanity(name: str, heart: pd.DataFrame):
    """Does this heart data behave like real patients? In real patients, men,
    chest pain types and exercise angina go with more disease, sick patients are
    older, and a sick heart reaches a LOWER maximum heart rate. Prints the % with
    heart disease for each answer, next to the UCI training data."""
    spec = config.LAYER2["heart"]
    X, y = load_layer2("heart")
    uci = X.assign(target=y.to_numpy())
    other = prepare_features(heart, spec["numeric"], spec["categorical"])
    other = other.assign(target=heart["target"].to_numpy())

    print(f"  sanity check, % with heart disease:   UCI training data | {name}")
    for col in ["sex", "cp", "exang"]:
        for value in sorted(uci[col].dropna().unique()):
            a = uci.loc[uci[col] == value, "target"]
            b = other.loc[other[col] == value, "target"]
            b_text = f"{100 * b.mean():5.0f}%" if len(b) else "    -"
            print(f"    {col} = {value:18s} {100 * a.mean():5.0f}%  | {b_text}")
    for col in ["age", "thalch"]:
        a = uci.groupby("target")[col].median()
        b = other.groupby("target")[col].median()
        print(f"    median {col}, sick / healthy:   {a.get(1)} / {a.get(0)}  | {b.get(1)} / {b.get(0)}")


def read_xlsx(path) -> pd.DataFrame:
    """The first sheet of an .xlsx file as a table, using only Python's standard
    library (an .xlsx file is a zip of XML files; openpyxl is not installed here)."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    book = zipfile.ZipFile(path)

    # Text cells hold a number that points into this list of shared strings
    strings_xml = ET.fromstring(book.read("xl/sharedStrings.xml"))
    shared = ["".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t"))
              for si in strings_xml.findall("m:si", ns)]

    # One dict per row: column letter -> cell text
    rows = []
    sheet = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
    for row in sheet.find("m:sheetData", ns).findall("m:row", ns):
        cells = {}
        for cell in row.findall("m:c", ns):
            value = cell.find("m:v", ns)
            if value is None:
                continue
            letter = re.match(r"[A-Z]+", cell.get("r")).group()     # "B7" -> "B"
            cells[letter] = shared[int(value.text)] if cell.get("t") == "s" else value.text
        rows.append(cells)

    # Columns in sheet order (A, B, ..., Z, AA, ...); the first row holds the names
    letters = sorted({letter for row in rows for letter in row}, key=lambda s: (len(s), s))
    return pd.DataFrame([[row.get(letter) for letter in letters] for row in rows[1:]],
                        columns=[rows[0].get(letter) for letter in letters])


def prepare_iran_heart():
    """Z-Alizadeh Sani (Iran) -> the 7 readings of the heart model without a stress
    test. The answer is the angiography result (CAD = at least 50% narrowing), the
    same definition as in the UCI data."""
    raw = read_xlsx(EXTERNAL / "z_alizadeh_sani" / "Z-Alizadeh sani dataset.xlsx")
    for col in ["Age", "BP", "FBS", "TG", "LDL", "HDL"]:
        raw[col] = pd.to_numeric(raw[col])

    # Chest pain type: three yes/no columns (typical wins if more than one is yes);
    # none of them = no chest pain ("asymptomatic")
    cp = pd.Series("asymptomatic", index=raw.index)
    cp[raw["Nonanginal"] == "Y"] = "non-anginal"
    cp[raw["Atypical"] == "Y"] = "atypical angina"
    cp[raw["Typical Chest Pain"] == "1"] = "typical angina"

    # Resting ECG: left ventricular hypertrophy first, then any ST or T-wave change
    st_t = (raw["St Elevation"] == "1") | (raw["St Depression"] == "1") | (raw["Tinversion"] == "1")
    restecg = pd.Series("normal", index=raw.index)
    restecg[st_t] = "st-t abnormality"
    restecg[raw["LVH"] == "Y"] = "lv hypertrophy"

    # Total cholesterol is not in this file, so it is estimated from its parts:
    # LDL + HDL + TG/5 (the Friedewald formula turned around). The formula is
    # not valid when TG is 400 or more, so those stay missing.
    chol = raw["LDL"] + raw["HDL"] + raw["TG"] / 5
    chol = chol.mask(raw["TG"] >= 400)

    heart = pd.DataFrame({
        "age": raw["Age"],
        "sex": raw["Sex"].map({"Male": "Male", "Fmale": "Female"}),   # "Fmale" is the file's spelling
        "cp": cp,
        "trestbps": raw["BP"],
        "chol": chol,
        "fbs": (raw["FBS"] > 120).astype(int),     # fasting blood sugar over 120 mg/dl
        "restecg": restecg,
        "thalch": np.nan,                          # no stress test in this file
        "exang": np.nan,
        "oldpeak": np.nan,
        "target": raw["Cath"].map({"Cad": 1, "Normal": 0}),
    })
    print(f"  Iranian hospital: {len(heart):,} patients ({int(heart['target'].sum())} with CAD), "
          f"chest pain {cp.value_counts().to_dict()}")
    heart_sanity("Iran", heart)
    _save(heart, "iran_heart.csv")


# ================================================================ scoring
def score_with_app_colours(y, p, answer, low_below) -> dict:
    """The usual scores, plus the average % vs the real rate, and how the app's
    colours would fall: "not green" = orange or red."""
    out = scores(y, p, answer)
    out["mean_predicted_pct"] = round(100 * float(p.mean()), 1)   # the model's average %
    out["actual_pct"] = round(100 * float(y.mean()), 1)           # how many really had it

    not_green = np.round(p * 100, 1) >= low_below
    sick = y == 1
    healthy = y == 0
    out["not_green_caught_pct"] = pct(int(not_green[sick].sum()), sick.sum())
    out["not_green_false_alarm_pct"] = pct(int(not_green[healthy].sum()), healthy.sum())
    return out


def print_compare(title, source, home, outside):
    """Home test set vs outside data, one score per line."""
    print(f"\n== {title}: home test set vs {source}")
    rows = [
        ("people (with the disease)", "patients", "with_disease"),
        ("caught % (recall)", "caught_pct", None),
        ("false alarm %", "false_alarm_pct", None),
        ("right when flagged % (precision)", "right_when_flagged_pct", None),
        ("F1", "f1", None),
        ("ranking (ROC-AUC)", "roc_auc", None),
        ("Brier (lower is better)", "brier", None),
        ("average % given / real %", "mean_predicted_pct", "actual_pct"),
        ("app: not green, caught %", "not_green_caught_pct", None),
        ("app: not green, false alarm %", "not_green_false_alarm_pct", None),
    ]
    for label, key, second in rows:
        if second is None:
            print(f"   {label:34s} {home[key]!s:>14s}  ->  {outside[key]!s:>14s}")
        else:
            home_text = f"{home[key]} ({home[second]})"
            outside_text = f"{outside[key]} ({outside[second]})"
            print(f"   {label:34s} {home_text:>14s}  ->  {outside_text:>14s}")


def run_deep() -> dict:
    """Score the 4 deep-check models on their home test set and on the outside data."""
    report = {}
    for test in DEEP_TESTS:
        spec = config.LAYER2[test["disease"]]
        model = joblib.load(config.MODELS / MODEL_FILES[test["model"]])
        threshold = model.thresholds_["stacked_ensemble"]

        # Home: the same 20% test set as in training
        _, X_home, _, y_home = layer2_split(test["disease"])
        p_home = model.predict_proba(X_home)[:, 1]
        home = score_with_app_colours(y_home, p_home, (p_home >= threshold).astype(int),
                                      test["low_below"])

        # Outside: the prepared file, given the same column types as the training data
        df = pd.read_csv(PREPARED / test["outside"])
        X_out = prepare_features(df, spec["numeric"], spec["categorical"])
        y_out = df[spec["target"]].astype(int).to_numpy()
        p_out = model.predict_proba(X_out)[:, 1]
        outside = score_with_app_colours(y_out, p_out, (p_out >= threshold).astype(int),
                                         test["low_below"])

        print_compare(test["title"], test["source"], home, outside)
        report[test["title"]] = {"source": test["source"], "model_file": MODEL_FILES[test["model"]],
                                 "threshold": round(float(threshold), 4),
                                 "home": home, "outside": outside}
    return report


def quick_scores(est, target, X, y_all) -> dict:
    """One disease of the quick-check model, scored the way the app shows it."""
    proba = est.predict_proba(X)
    y = y_all[target].to_numpy()

    # The model's own yes/no rule: its threshold (binary) or class weights
    # (3-class diabetes), read the same way as ml/evaluate.py compare_models
    threshold = getattr(est, "thresholds_", {}).get("stacked_ensemble")
    weights = getattr(est, "class_weights_", {}).get("stacked_ensemble")
    answer = decide(proba, threshold=threshold, class_weights=weights)

    if target == "Diabetes_012":
        # The app shows the chance of prediabetes OR diabetes = 1 - P(no diabetes),
        # and "likely" = the model picks class 1 or 2
        p = 1 - proba[:, 0]
        answer = (answer != 0).astype(int)
        y = (y >= 1).astype(int)
    else:
        p = proba[:, 1]
    return score_with_app_colours(y, p, answer, QUICK_LOW_BELOW[target])


def run_quick() -> dict:
    """Score the quick-check model on its home test set and on BRFSS 2023."""
    t0 = time.time()
    print("  loading the quick-check model (about 4 GB in memory) ...")
    model = joblib.load(config.MODELS / MODEL_FILES["layer1_general"])
    print(f"  loaded ({time.time() - t0:.0f}s)")

    _, X_home, _, Y_home = layer1_split()
    outside = pd.read_csv(PREPARED / "brfss_2023.csv")
    X_out = prepare_features(outside, config.BRFSS_FEATURES, [])
    Y_out = outside[config.BRFSS_TARGETS].astype(int)

    report = {}
    # model.estimators_ holds one ensemble per disease, in the order of BRFSS_TARGETS
    for target, est in zip(config.BRFSS_TARGETS, model.estimators_):
        home = quick_scores(est, target, X_home, Y_home)
        out = quick_scores(est, target, X_out, Y_out)
        title = "quick check: " + {"Diabetes_012": "prediabetes or diabetes",
                                   "HeartDiseaseorAttack": "heart disease or attack",
                                   "Stroke": "stroke"}[target]
        print_compare(title, "BRFSS 2023", home, out)
        report[target] = {"source": "BRFSS 2023", "home": home, "outside": out}
        print(f"  ({time.time() - t0:.0f}s so far)")
    return report


def main():
    """Read the command-line options and run the chosen steps."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prepare", action="store_true", help="build the test files from the downloads")
    ap.add_argument("--deep", action="store_true", help="test the 4 deep-check models")
    ap.add_argument("--quick", action="store_true", help="test the quick-check model (needs ~5 GB memory)")
    args = ap.parse_args()
    if not (args.prepare or args.deep or args.quick):
        ap.error("choose --prepare, --deep and/or --quick")

    if args.prepare:
        print("\n-- preparing the outside test files")
        prepare_india_heart()
        prepare_iran_heart()
        prepare_nhanes()
        prepare_brfss_2023()

    if args.deep:
        report = run_deep()
        path = config.REPORTS / "outside_test_deep.json"
        path.write_text(json.dumps(report, indent=2))
        print(f"\nsaved {path.relative_to(config.ROOT)}")

    if args.quick:
        report = run_quick()
        path = config.REPORTS / "outside_test_quick.json"
        path.write_text(json.dumps(report, indent=2))
        print(f"\nsaved {path.relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
