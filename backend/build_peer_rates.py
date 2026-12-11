"""Build backend/app/peer_rates.json: how common each disease is among people of
the same sex and age group in the BRFSS 2015 survey (the data Model 1 learned from).

The quick check shows this next to the user's own risk, e.g. "Among men aged
50-54 in the survey, about 18 in 100 had prediabetes or diabetes" (SV meeting,
December 2026: a low % alone looked like "nothing to worry about").

Run from the repo root (only needed again if the dataset changes):
    python -m backend.build_peer_rates
"""
import json
from pathlib import Path

import pandas as pd

from ml import config

OUT = Path(__file__).parent / "app" / "peer_rates.json"

# BRFSS _AGEG5YR codes -> the age group shown in the app (same bands as conversion.py)
AGE_GROUPS = {1: "18-24", 2: "25-29", 3: "30-34", 4: "35-39", 5: "40-44", 6: "45-49",
              7: "50-54", 8: "55-59", 9: "60-64", 10: "65-69", 11: "70-74", 12: "75-79",
              13: "80 and over"}
# BRFSS Sex codes -> the app's words
SEXES = {0: "female", 1: "male"}


def share_with_disease(group: pd.DataFrame) -> dict:
    """The % of people in this group who had each disease (one decimal)."""
    # Diabetes counts prediabetes too (Diabetes_012 = 1 or 2), like the quick check's %
    diabetes = (group["Diabetes_012"] > 0).mean() * 100
    heart = group["HeartDiseaseorAttack"].mean() * 100
    stroke = group["Stroke"].mean() * 100
    return {"diabetes": round(float(diabetes), 1),
            "heart_disease": round(float(heart), 1),
            "stroke": round(float(stroke), 1)}


def main():
    """Count every sex + age group and write the JSON file."""
    df = pd.read_csv(config.BRFSS_FILE)

    groups = {}
    for (sex_code, age_code), group in df.groupby(["Sex", "Age"]):
        sex = SEXES[int(sex_code)]
        key = f"{sex}|{int(age_code)}"
        entry = {"sex": sex, "age_group": AGE_GROUPS[int(age_code)], "people": len(group)}
        entry.update(share_with_disease(group))
        groups[key] = entry

    # The whole survey, for comparison (should match the averages in the app's disease.dart)
    everyone = share_with_disease(df)
    out = {"source": f"BRFSS 2015 ({len(df):,} answers), {config.BRFSS_FILE.name}",
           "everyone": everyone,
           "groups": groups}
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"Wrote {OUT} ({len(groups)} groups). Whole survey: {everyone}")


if __name__ == "__main__":
    main()
