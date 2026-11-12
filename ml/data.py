"""Load and clean the datasets.

Layer 1 uses the BRFSS 2015 survey file. Layer 2 uses one clinical file per
disease (heart, stroke, diabetes). Every loader returns the features X and the
label(s) y in the format the models expect.
"""
import pandas as pd

from ml import config


def _to_category_string(v):
    """Turn one category value into text, e.g. 1.0 -> "1" and True -> "1".

    Missing values stay missing (NaN), so the imputer can fill them later.
    """
    if pd.isna(v):
        return float("nan")
    if isinstance(v, bool):
        return str(int(v))
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _to_category_strings(s: pd.Series) -> pd.Series:
    """Turn a whole column of category values into text (see _to_category_string)."""
    strings = s.map(_to_category_string)
    return strings.astype(object)


def prepare_features(df: pd.DataFrame, numeric: list, categorical: list) -> pd.DataFrame:
    """Take the model's feature columns from df and give each one the right type.

    Numeric columns become decimal numbers (values that are not numbers become NaN).
    Categorical columns become text, so the encoder treats 1, 1.0 and "1" the same.
    """
    # Stop early with a clear message if a feature column is missing
    missing = [c for c in numeric + categorical if c not in df.columns]
    if missing:
        raise KeyError(f"Missing feature columns: {missing}")

    out = pd.DataFrame(index=df.index)
    for c in numeric:
        values = pd.to_numeric(df[c], errors="coerce")
        out[c] = values.astype(float)
    for c in categorical:
        out[c] = _to_category_strings(df[c])
    return out


# ---------------------------------------------------------------- Layer 1
def load_brfss() -> tuple[pd.DataFrame, pd.DataFrame]:
    """The BRFSS 2015 file: X = the 19 features, Y = the three disease labels."""
    df = pd.read_csv(config.BRFSS_FILE)
    X = prepare_features(df, config.BRFSS_FEATURES, [])
    Y = df[config.BRFSS_TARGETS].astype(int)
    return X, Y


# ---------------------------------------------------------------- Layer 2
def _clean_heart(df: pd.DataFrame) -> pd.DataFrame:
    """Heart: make the yes/no target, and mark impossible zero readings as missing."""
    df = df.copy()
    df["target"] = (df["num"] > 0).astype(int)            # 0 = no disease, 1-4 = disease
    # A cholesterol or blood pressure of 0 is impossible, so treat it as missing
    for col in ["chol", "trestbps"]:
        df[col] = df[col].mask(df[col] == 0)
    return df


def _clean_stroke(df: pd.DataFrame) -> pd.DataFrame:
    """Stroke: drop the rows whose gender is "Other"."""
    return df.loc[df["gender"] != "Other"].copy()           # 1 row


def _clean_diabetes(df: pd.DataFrame) -> pd.DataFrame:
    """Diabetes: drop duplicate rows, then the rows whose gender is "Other"."""
    df = df.drop_duplicates()
    return df.loc[df["gender"] != "Other"].copy()           # 18 rows


# The cleaning function for each Layer 2 dataset
_CLEANERS = {"heart": _clean_heart, "stroke": _clean_stroke, "diabetes": _clean_diabetes}


def load_layer2(name: str) -> tuple[pd.DataFrame, pd.Series]:
    """One deep-check dataset ("heart", "stroke" or "diabetes"), cleaned: X and y."""
    spec = config.LAYER2[name]
    raw = pd.read_csv(spec["file"])
    clean = _CLEANERS[name]
    df = clean(raw)

    X = prepare_features(df, spec["numeric"], spec["categorical"])
    y = df[spec["target"]].astype(int)

    # Cleaning removed some rows, so number the rows 0, 1, 2, ... again
    X = X.reset_index(drop=True)
    y = y.reset_index(drop=True)
    return X, y
