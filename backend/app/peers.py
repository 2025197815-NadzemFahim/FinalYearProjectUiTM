"""Same-age comparison for the quick check.

How common each disease was among BRFSS 2015 survey respondents of the same sex and
age group, read from peer_rates.json (made by backend/build_peer_rates.py). The app
shows it next to the user's own %, so a young user's 3.9% is compared with people of
their age instead of with the whole survey (SV meeting, December 2026).
"""
import json
from pathlib import Path

from backend.app.conversion import age_to_brfss

PEER_FILE = Path(__file__).with_name("peer_rates.json")
PEER_RATES = json.loads(PEER_FILE.read_text(encoding="utf-8"))


def peer_rate(disease: str, sex: str, age: int) -> dict:
    """The % of survey respondents of this sex and age group who had the disease.
    disease = "diabetes", "heart_disease" or "stroke"; sex = "male" or "female"."""
    # The same 5-year age bands the quick model uses (conversion.py)
    key = f"{sex}|{age_to_brfss(age)}"
    group = PEER_RATES["groups"][key]
    return {"sex": sex, "age_group": group["age_group"], "percent": group[disease],
            "people": group["people"]}
