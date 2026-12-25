"""No-lab prediabetes model, step 1: build its two data files from NHANES (data only, no model).

    python -m ml.prediabetes_data            build both files and print the counts

The question the model answers: from the quick-check answers alone (no blood test),
how likely is it that a person's HbA1c is already 5.7% or higher, i.e. in the
prediabetes range or above? NHANES measures HbA1c in a lab for everyone it examines,
so this label does not depend on whether a doctor has ever told the person, unlike
the BRFSS answers the quick check learned from.

Who is kept: adults (18+) with an HbA1c result who are NOT already diagnosed with
diabetes (not told by a doctor, no insulin, no diabetes pills) and are not pregnant
(pregnancy lowers HbA1c).

Files (data/processed/prediabetes/):
- nhanes_2015_2020.csv: the 2015-2016 and 2017-March 2020 rounds, for training and testing;
- nhanes_2021_2023.csv: the 2021-2023 round, kept apart as the outside test.

The inputs are the quick-check questions that NHANES also asks, in the app's units:
    age                     RIDAGEYR (NHANES writes everyone over 80 as 80)
    sex                     RIAGENDR (1 male, 2 female)
    bmi                     BMXBMI (measured by NHANES; the app works it out from weight and height)
    high_blood_pressure     BPQ020  ever told you had high blood pressure
    high_cholesterol        BPQ080  ever told you had high cholesterol
    smoked_100_cigarettes   SMQ020  at least 100 cigarettes in your life
    physically_active       2015-2020: PAQ650 / PAQ665 vigorous or moderate recreational activity
                            2021-2023: PAD790Q / PAD810Q how often moderate or vigorous leisure activity
                            (saved in the files, but not a model input: see CATEGORICAL below)
    drinks_per_week         2015-2016: ALQ120Q/U (how often) x ALQ130 (drinks on a drinking day)
                            2017-2023: ALQ121 (how often) x ALQ130
    general_health          HUQ010  1 excellent ... 5 poor (the same scale as the app)
    education               DMDEDUC2 1-5 (asked from age 20; the app's 1-6 scale is mapped onto it)
Answers like "refused" or "don't know" become missing; the model fills them in.
"""
import numpy as np
import pandas as pd

from ml import config
from ml.data import prepare_features

EXTERNAL = config.RAW / "external"
OUT = config.PROCESSED / "prediabetes"
TRAIN_FILE = OUT / "nhanes_2015_2020.csv"
OUTSIDE_FILE = OUT / "nhanes_2021_2023.csv"

HBA1C_CUTOFF = 5.7          # % ; 5.7-6.4 = prediabetes, 6.5 and above = diabetes range
TARGET = "hba1c_high"       # 1 = HbA1c 5.7% or higher
NUMERIC = ["age", "bmi", "drinks_per_week", "general_health", "education"]
# physically_active stays in the files but is NOT a model input: NHANES changed the
# question in 2021-2023, and the share of "active" people jumped from about 51% to 84%,
# so the same answer would mean different things in the training and outside-test data.
CATEGORICAL = ["sex", "high_blood_pressure", "high_cholesterol", "smoked_100_cigarettes"]

# Each survey round: its folder and how its file names are written
ROUNDS = {
    "2015-2016": {"folder": "nhanes_2015_2016", "prefix": "", "suffix": "_I"},
    "2017-2020": {"folder": "nhanes_2017_2020", "prefix": "P_", "suffix": ""},
    "2021-2023": {"folder": "nhanes_2021_2023", "prefix": "", "suffix": "_L"},
}
TRAIN_ROUNDS = ["2015-2016", "2017-2020"]
OUTSIDE_ROUND = "2021-2023"
TABLES = ["DEMO", "GHB", "DIQ", "BMX", "BPQ", "SMQ", "ALQ", "PAQ", "HUQ"]

# ALQ121 (2017 onward): how often the person drank in the past 12 months -> drinking days a week
# (0 never, 1 every day, 2 nearly every day, 3 three or four times a week, 4 twice a week,
#  5 once a week, 6 two or three times a month, 7 once a month, 8 seven to eleven times a year,
#  9 three to six times a year, 10 once or twice a year)
WEEKS_PER_MONTH = 4.345
WEEKS_PER_YEAR = 52.14
DAYS_PER_WEEK = {0: 0.0, 1: 7.0, 2: 5.5, 3: 3.5, 4: 2.0, 5: 1.0,
                 6: 2.5 / WEEKS_PER_MONTH, 7: 1 / WEEKS_PER_MONTH,
                 8: 9 / WEEKS_PER_YEAR, 9: 4.5 / WEEKS_PER_YEAR, 10: 1.5 / WEEKS_PER_YEAR}
# ALQ120U (2015-2016): the time unit of ALQ120Q (1 week, 2 month, 3 year) -> weeks
WEEKS_PER_UNIT = {1: 1.0, 2: WEEKS_PER_MONTH, 3: WEEKS_PER_YEAR}

# The app's education level (BRFSS 1-6) -> NHANES DMDEDUC2 (1-5), used by the backend:
# 1 never attended / kindergarten and 2 grades 1-8 -> 1 less than 9th grade;
# 3 grades 9-11 -> 2; 4 grade 12 or GED -> 3; 5 some college -> 4; 6 college graduate -> 5
APP_TO_NHANES_EDUCATION = {1: 1, 2: 1, 3: 2, 4: 3, 5: 4, 6: 5}


def load_round(name: str) -> pd.DataFrame:
    """All the answers of one survey round, one row per person (joined on SEQN, the person's id)."""
    r = ROUNDS[name]
    folder = EXTERNAL / r["folder"]
    people = None
    for table in TABLES:
        path = folder / f"{r['prefix']}{table}{r['suffix']}.xpt"
        part = pd.read_sas(path, format="xport")
        if people is None:
            people = part
        else:
            people = people.merge(part, on="SEQN", how="left")

    # SAS stores 0 as a tiny number (5.4e-79): round every number so 0 is exactly 0
    numbers = people.select_dtypes("number").columns
    people[numbers] = people[numbers].round(6)
    return people


def answer(s: pd.Series, highest: float) -> pd.Series:
    """A numeric answer with "refused" / "don't know" codes (anything above `highest`) set to missing."""
    return s.where(s <= highest)


def yes_no(s: pd.Series) -> pd.Series:
    """NHANES yes/no answer: 1 yes -> 1, 2 no -> 0, anything else -> missing."""
    return s.map({1.0: 1.0, 2.0: 0.0})


def either_yes(first: pd.Series, second: pd.Series) -> pd.Series:
    """1 if either answer is 1, 0 if both are 0, missing otherwise."""
    out = pd.Series(np.nan, index=first.index)
    out[(first == 0) & (second == 0)] = 0.0
    out[(first == 1) | (second == 1)] = 1.0
    return out


def drinks_2015(n: pd.DataFrame) -> pd.Series:
    """Drinks a week in 2015-2016: drinking days a week x drinks on a drinking day."""
    # Fewer than 12 drinks in any year AND in their whole life: they were not asked further
    never = (n["ALQ101"] == 2) & (n["ALQ110"] == 2)
    times = answer(n["ALQ120Q"], 365)
    days = times / n["ALQ120U"].map(WEEKS_PER_UNIT)
    days[times == 0] = 0.0
    per_day = answer(n["ALQ130"], 76)

    drinks = days * per_day
    drinks[days == 0] = 0.0
    drinks[never] = 0.0
    return drinks


def drinks_2017_onward(n: pd.DataFrame) -> pd.Series:
    """Drinks a week from 2017: drinking days a week x drinks on a drinking day."""
    never = n["ALQ111"] == 2              # never had a drink of any kind of alcohol
    days = n["ALQ121"].map(DAYS_PER_WEEK)
    per_day = answer(n["ALQ130"], 76)

    drinks = days * per_day
    drinks[days == 0] = 0.0
    drinks[never] = 0.0
    return drinks


def active_2015_2020(n: pd.DataFrame) -> pd.Series:
    """Any vigorous or moderate sports, fitness or recreational activity in a typical week."""
    vigorous = yes_no(n["PAQ650"])
    moderate = yes_no(n["PAQ665"])
    return either_yes(vigorous, moderate)


def more_than_zero(s: pd.Series) -> pd.Series:
    """1 if the number is above 0, 0 if it is 0, missing if it is missing."""
    out = pd.Series(np.nan, index=s.index)
    out[s == 0] = 0.0
    out[s > 0] = 1.0
    return out


def active_2021(n: pd.DataFrame) -> pd.Series:
    """Any moderate or vigorous leisure-time activity (how often > 0) in 2021-2023."""
    moderate = answer(n["PAD790Q"], 7776)       # 7777 refused, 9999 don't know
    vigorous = answer(n["PAD810Q"], 7776)
    return either_yes(more_than_zero(moderate), more_than_zero(vigorous))


def build(name: str) -> pd.DataFrame:
    """One survey round -> the kept people, their inputs, their HbA1c and the label."""
    n = load_round(name)

    # Who is kept (see the module docstring)
    adult = n["RIDAGEYR"] >= 18
    has_hba1c = n["LBXGH"].notna()
    diagnosed = (n["DIQ010"] == 1) | (n["DIQ050"] == 1) | (n["DIQ070"] == 1)
    pregnant = n["RIDEXPRG"] == 1
    n = n.loc[adult & has_hba1c & ~diagnosed & ~pregnant]

    # The two rounds before 2021 asked activity and alcohol in different ways
    if name == "2021-2023":
        active = active_2021(n)
    else:
        active = active_2015_2020(n)
    if name == "2015-2016":
        drinks = drinks_2015(n)
    else:
        drinks = drinks_2017_onward(n)

    out = pd.DataFrame({
        "SEQN": n["SEQN"].astype(int),
        "round": name,
        "age": n["RIDAGEYR"],
        "sex": n["RIAGENDR"].map({1.0: "male", 2.0: "female"}),
        "bmi": n["BMXBMI"],
        "high_blood_pressure": yes_no(n["BPQ020"]),
        "high_cholesterol": yes_no(n["BPQ080"]),
        "smoked_100_cigarettes": yes_no(n["SMQ020"]),
        "physically_active": active,
        "drinks_per_week": drinks.round(2),
        "general_health": answer(n["HUQ010"], 5),
        "education": answer(n["DMDEDUC2"], 5),
        "hba1c": n["LBXGH"],
    })
    out[TARGET] = (out["hba1c"] >= HBA1C_CUTOFF).astype(int)
    return out.reset_index(drop=True)


def describe(df: pd.DataFrame) -> pd.DataFrame:
    """One column per round: people, label rate, and the average / share of every input."""
    rows = {}
    for name, part in df.groupby("round", sort=False):
        col = {"people": len(part),
               "HbA1c >= 5.7 %": round(100 * part[TARGET].mean(), 1),
               "of which 6.5+ %": round(100 * (part["hba1c"] >= 6.5).mean(), 1),
               "age (mean)": round(part["age"].mean(), 1),
               "male %": round(100 * (part["sex"] == "male").mean(), 1),
               "bmi (mean)": round(part["bmi"].mean(), 1)}
        for c in ["high_blood_pressure", "high_cholesterol", "smoked_100_cigarettes",
                  "physically_active"]:
            col[f"{c} %"] = round(100 * part[c].mean(), 1)
        col["drinks_per_week (median)"] = round(part["drinks_per_week"].median(), 2)
        col["drinks_per_week (mean)"] = round(part["drinks_per_week"].mean(), 2)
        col["general_health (mean)"] = round(part["general_health"].mean(), 2)
        col["education (mean)"] = round(part["education"].mean(), 2)
        col["any model input missing %"] = round(100 * part[NUMERIC + CATEGORICAL].isna().any(axis=1).mean(), 1)
        rows[name] = col
    return pd.DataFrame(rows)


def load(which: str) -> tuple[pd.DataFrame, np.ndarray]:
    """The saved file "train" (2015-2020) or "outside" (2021-2023) as model inputs X and labels y."""
    if which == "train":
        df = pd.read_csv(TRAIN_FILE)
    else:
        df = pd.read_csv(OUTSIDE_FILE)
    X = prepare_features(df, NUMERIC, CATEGORICAL)
    y = df[TARGET].to_numpy()
    return X, y


def main():
    """Build the training and outside-test files and print what is in them."""
    rounds = {name: build(name) for name in ROUNDS}
    train = pd.concat([rounds[name] for name in TRAIN_ROUNDS], ignore_index=True)
    outside = rounds[OUTSIDE_ROUND]

    # The same person must never be in both files
    overlap = set(train["SEQN"]) & set(outside["SEQN"])
    if overlap:
        raise SystemExit(f"{len(overlap)} people are in both files")

    OUT.mkdir(parents=True, exist_ok=True)
    train.to_csv(TRAIN_FILE, index=False)
    outside.to_csv(OUTSIDE_FILE, index=False)

    everyone = pd.concat([train, outside], ignore_index=True)
    with pd.option_context("display.width", 140):
        print(describe(everyone).to_string())
    print(f"\n  saved {TRAIN_FILE.relative_to(config.ROOT)} ({len(train):,} people, "
          f"{train[TARGET].mean():.1%} with HbA1c >= {HBA1C_CUTOFF})")
    print(f"  saved {OUTSIDE_FILE.relative_to(config.ROOT)} ({len(outside):,} people, "
          f"{outside[TARGET].mean():.1%} with HbA1c >= {HBA1C_CUTOFF})")


if __name__ == "__main__":
    main()
