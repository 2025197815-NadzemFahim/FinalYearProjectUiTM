"""Command-line tool for the database (emulator by default).

Run from the repo root with the venv active and the emulators running:

    python -m backend.db_tool seed                 # demo users + sample history
    python -m backend.db_tool users                # list user profiles
    python -m backend.db_tool history ali@demo.com # one user's deep-check results
    python -m backend.db_tool token ali@demo.com   # ID token to test the API in /docs
    python -m backend.db_tool reset                # delete ALL data (emulator only)

Demo accounts created by `seed` all use the password  password123
"""
import argparse
import os
import sys
from datetime import date, datetime, timezone

# Default to the local emulators so this tool can never touch a real
# project by accident. Destructive commands refuse to run without them.
os.environ.setdefault("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
os.environ.setdefault("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")

import httpx                                   # noqa: E402
from firebase_admin import auth                # noqa: E402

from backend.app import db                     # noqa: E402

AUTH_HOST = os.environ["FIREBASE_AUTH_EMULATOR_HOST"]
DEMO_PASSWORD = "password123"

# Ali has answered everything (My details, Medical history, Lifestyle check), so
# every check works straight away. Field names/values are the app's
# (mobile/lib/services/firestore_maps.dart) and must pass firebase/firestore.rules.
ALI_DETAILS = {
    "profile": {"heightCm": 170, "education": "spm", "incomeMonthlyRm": 6500,
                "healthCoverage": True, "everMarried": True, "workType": "government",
                "residence": "urban"},
    "history": {"highBloodPressure": True, "highCholesterol": True, "cholesterolChecked5y": True,
                "heartDisease": False, "difficultyWalking": False,
                "updatedAt": datetime.now(timezone.utc)},
    "lifestyle": {"smoked100": True, "smokesNow": False, "activity": "oneTwoWeekly",
                  "fruit": "onceDaily", "vegetables": "fewTimesWeek", "drinksAlcohol": False,
                  "updatedAt": datetime.now(timezone.utc)},
    "lastWeightKg": 85.0,
}

DEMO_USERS = [
    {"email": "ali@demo.com", "name": "Ali Ahmad", "dob": date(1974, 3, 15), "sex": "male",
     "contact": "0123456789", "details": ALI_DETAILS},
    # Siti only finished Create Account: shows the "Complete your details" flow
    {"email": "siti@demo.com", "name": "Siti Aminah", "dob": date(1965, 8, 2), "sex": "female",
     "contact": "0198765432"},
]
# Sample history, shaped exactly like what the API saves (field names match backend/app/schemas.py)
DEMO_RESULTS = {
    "ali@demo.com": [
        ("heart", 72.4, ["Resting blood pressure is in the hypertensive range (>= 140 mmHg)."],
         dict(age=52, sex="male", chest_pain_type="asymptomatic", resting_bp=150, cholesterol=260,
              fasting_blood_sugar_over_120=True, resting_ecg="normal", max_heart_rate=130,
              exercise_induced_angina=True, st_depression=1.4)),
        ("diabetes", 18.9, ["HbA1c is in the prediabetic range (5.7-6.4%)."],
         dict(age=52, sex="male", hypertension=True, heart_disease=False, smoking_history="former",
              bmi=29.5, hba1c_level=6.1, blood_glucose_level=126)),
    ],
    "siti@demo.com": [
        ("stroke", 9.3, ["Average glucose level is elevated (>= 140 mg/dL)."],
         dict(age=61, sex="female", hypertension=False, heart_disease=False, ever_married=True,
              work_type="Self-employed", residence_type="Rural", avg_glucose_level=165, bmi=27.0,
              smoking_status="never smoked")),
    ],
}


def _on_emulator() -> bool:
    """True when using the local emulator and not a real Firebase project."""
    has_emulator = bool(os.getenv("FIRESTORE_EMULATOR_HOST"))
    has_real_project = bool(os.getenv("FIREBASE_CREDENTIALS"))
    return has_emulator and not has_real_project


def _uid_for(email_or_uid: str) -> str:
    """Accept an email or a userID; an email is looked up in Firebase Auth."""
    if "@" not in email_or_uid:
        return email_or_uid
    account = auth.get_user_by_email(email_or_uid)
    return account.uid


def cmd_seed(_):
    """Create the demo users, their profiles and sample history (keeps what exists)."""
    for u in DEMO_USERS:
        # The sign-in account (Firebase Auth): reuse it, or create it
        try:
            account = auth.get_user_by_email(u["email"])
            uid = account.uid
            print(f"  exists   {u['email']}")
        except auth.UserNotFoundError:
            account = auth.create_user(email=u["email"], password=DEMO_PASSWORD,
                                       display_name=u["name"])
            uid = account.uid
            print(f"  created  {u['email']}  (password: {DEMO_PASSWORD})")

        # Keep a profile that is already in the current layout (it may hold answers
        # saved from the app); write it if missing or old (userAge instead of dateOfBirth).
        existing = db.get_user(uid)
        if existing and "dateOfBirth" in existing:
            print(f"  profile  {u['email']}  kept")
        else:
            db.create_user_profile(uid, u["name"], u["email"], u["dob"], u["sex"], u["contact"],
                                   u.get("details"))
            print(f"  profile  {u['email']}  written")

        # Sample history, only for a user who has no results yet
        if not db.list_deep_checks(uid, limit=1):
            samples = DEMO_RESULTS.get(u["email"], [])
            for disease, risk, notes, inputs in samples:
                db.save_deep_check(uid, disease, inputs, risk, notes, "seed-data")
    print("Seed done. Browse it at http://127.0.0.1:4000/firestore")


def cmd_users(_):
    """Print one line per user profile."""
    for u in db.list_users():
        dob = u.get("dateOfBirth")
        age = db.age_from_birth(dob) if dob else "?"

        # Which answer sections the user has saved from the app ("-" if none)
        answered = [part for part in ("profile", "history", "lifestyle") if part in u]
        answered_text = ", ".join(answered)
        if not answered_text:
            answered_text = "-"

        note = "" if dob else "  (old layout: run reset, then seed)"
        email = u.get("userEmail", "?")
        name = u.get("userName", "?")
        sex = u.get("userSex", "?")
        print(f"  {u['userID']}  {email:22s} {name:16s} "
              f"age {age!s:>3}  {sex:6s}  answered: {answered_text}{note}")


def cmd_history(args):
    """Print one user's deep-check results, newest first."""
    uid = _uid_for(args.user)
    rows = db.list_deep_checks(uid, args.disease)
    print(f"  {len(rows)} result(s) for {args.user}")
    for r in rows:
        # Firestore stores UTC; show local time
        created = r.get("created_at")
        if created:
            when = created.astimezone().strftime("%Y-%m-%d %H:%M")
        else:
            when = "?"
        print(f"  {when}  {r['diseaseType']:9s} {r['risk_percentage']:5.1f}%  "
              f"{r['resultID']}  ({r.get('modelName')})")


def cmd_token(args):
    """Sign in through the Auth emulator's REST API and print an ID token."""
    url = (f"http://{AUTH_HOST}/identitytoolkit.googleapis.com/v1/"
           f"accounts:signInWithPassword?key=demo-api-key")
    sign_in = {"email": args.email, "password": args.password, "returnSecureToken": True}
    response = httpx.post(url, json=sign_in)

    # Failed: show the emulator's error message (or its raw reply if it has none)
    if response.status_code != 200:
        error = response.json().get("error", {})
        message = error.get("message", response.text)
        sys.exit(f"Sign-in failed: {message}")

    reply = response.json()
    print(reply["idToken"])


def cmd_reset(_):
    """Delete every user, profile and result - only ever on the emulator."""
    if not _on_emulator():
        sys.exit("Refusing: reset only runs against the local emulator.")

    # The database first, then the sign-in accounts
    for u in db.list_users(limit=1000):
        db.delete_user_data(u["userID"])
    accounts = auth.list_users()
    for account in accounts.iterate_all():
        auth.delete_user(account.uid)
    print("All users, profiles and results deleted from the emulator.")


def main():
    """Read the command line, connect to the database, and run the chosen command."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed", help="create demo users and sample history")
    sub.add_parser("users", help="list user profiles")
    history_cmd = sub.add_parser("history", help="list a user's deep-check results")
    history_cmd.add_argument("user", help="email or userID")
    history_cmd.add_argument("--disease", choices=db.DISEASE_TYPES)
    token_cmd = sub.add_parser("token", help="print an ID token (emulator sign-in)")
    token_cmd.add_argument("email")
    token_cmd.add_argument("--password", default=DEMO_PASSWORD)
    sub.add_parser("reset", help="delete everything (emulator only)")
    args = ap.parse_args()

    if not db.init_db():
        sys.exit("No database connection.")

    # Run the chosen command
    if args.cmd == "seed":
        cmd_seed(args)
    elif args.cmd == "users":
        cmd_users(args)
    elif args.cmd == "history":
        cmd_history(args)
    elif args.cmd == "token":
        cmd_token(args)
    elif args.cmd == "reset":
        cmd_reset(args)


if __name__ == "__main__":
    main()
