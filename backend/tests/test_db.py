"""Database tests against the local Firebase emulators.

Needs the emulators running (see docs/DATABASE.md), then from the repo root:
    python -m backend.tests.test_db

Checks two things:
 1. Security rules - talks to Firestore exactly like the Flutter app would
    (REST API + the user's ID token), so the rules are really enforced.
 2. API + database - deep-check results are saved for signed-in users only,
    and each user only ever sees their own history.
"""
import os
import uuid
from datetime import datetime, timedelta, timezone

os.environ.setdefault("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
os.environ.setdefault("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
os.environ.setdefault("MODEL_SUFFIX", "_dev900")

import httpx                                          # noqa: E402
from fastapi.testclient import TestClient             # noqa: E402
from firebase_admin import auth                       # noqa: E402

from backend.app import db                            # noqa: E402
from backend.app.main import app                      # noqa: E402
from backend.tests.test_api import HEART              # noqa: E402

# The emulators' REST addresses (what the app's Firebase SDK talks to)
FS = (f"http://{os.environ['FIRESTORE_EMULATOR_HOST']}/v1/projects/{db.PROJECT_ID}"
      f"/databases/(default)/documents")
AUTH = f"http://{os.environ['FIREBASE_AUTH_EMULATOR_HOST']}/identitytoolkit.googleapis.com/v1"
PASSWORD = "password123"
results = []


def check(cond, msg):
    """Record one check and print PASS or FAIL."""
    results.append(bool(cond))
    if cond:
        label = "  PASS  "
    else:
        label = "  FAIL  "
    print(label + msg)


def new_user():
    """Auth user + ID token, like a freshly registered app user."""
    email = f"test-{uuid.uuid4().hex[:8]}@test.com"
    account = auth.create_user(email=email, password=PASSWORD)
    uid = account.uid

    # Sign in the way the app does, to get the user's ID token
    sign_in = {"email": email, "password": PASSWORD, "returnSecureToken": True}
    r = httpx.post(f"{AUTH}/accounts:signInWithPassword?key=demo-api-key", json=sign_in)
    token = r.json()["idToken"]
    return uid, email, token


def fs_value(v):
    """Python value -> the typed value Firestore's REST API expects (what the app's SDK sends)."""
    if isinstance(v, bool):
        return {"booleanValue": v}
    if isinstance(v, int):
        return {"integerValue": str(v)}
    if isinstance(v, float):
        return {"doubleValue": v}
    if isinstance(v, str):
        return {"stringValue": v}
    if isinstance(v, datetime):
        utc = v.astimezone(timezone.utc)
        return {"timestampValue": utc.strftime("%Y-%m-%dT%H:%M:%SZ")}
    if isinstance(v, dict):
        # A map: convert each value inside it the same way
        fields = {k: fs_value(x) for k, x in v.items()}
        return {"mapValue": {"fields": fields}}
    raise TypeError(f"no Firestore type for {v!r}")


def _commit(uid, token, fields, *, create):
    """One write to users/{uid} with the user's token, so the security rules apply."""
    name = f"projects/{db.PROJECT_ID}/databases/(default)/documents/users/{uid}"
    typed_fields = {k: fs_value(v) for k, v in fields.items()}
    write = {"update": {"name": name, "fields": typed_fields}}
    if create:   # like Create Account: new document + the server's clock
        write["updateTransforms"] = [{"fieldPath": "userCreate_at", "setToServerValue": "REQUEST_TIME"}]
        write["currentDocument"] = {"exists": False}
    else:        # like a Save in the app: replace only these fields
        write["updateMask"] = {"fieldPaths": list(fields)}
        write["currentDocument"] = {"exists": True}

    headers = {"Authorization": f"Bearer {token}"}
    response = httpx.post(f"{FS}:commit", json={"writes": [write]}, headers=headers)
    return response.status_code


def rest_create_profile(uid, token, email, age, sex="male"):
    """Create users/{uid} the way the Flutter app's Create Account does."""
    # A birth date `age` years ago
    born = datetime.now(timezone.utc) - timedelta(days=round(age * 365.25))
    fields = {"userName": "Test User", "userEmail": email, "userSex": sex,
              "dateOfBirth": born, "contactNumber": "0123456789"}
    return _commit(uid, token, fields, create=True)


def rest_update(uid, token, fields):
    """Save some fields the way the app's My details / Medical history / Lifestyle screens do."""
    return _commit(uid, token, fields, create=False)


# Valid answers, in the app's layout (mobile/lib/services/firestore_maps.dart)
MY_DETAILS = {"heightCm": 170.5, "education": "spm", "incomeMonthlyRm": 6500,
              "healthCoverage": True, "everMarried": True, "workType": "government",
              "residence": "urban"}
HISTORY = {"highBloodPressure": True, "highCholesterol": False, "cholesterolChecked5y": True,
           "heartDisease": False, "difficultyWalking": False, "updatedAt": datetime.now(timezone.utc)}
LIFESTYLE = {"smoked100": True, "smokesNow": False, "activity": "oneTwoWeekly",
             "fruit": "onceDaily", "vegetables": "rarely", "drinksAlcohol": False,
             "updatedAt": datetime.now(timezone.utc)}


def rest_get(path, token):
    """Read one document with the user's token; returns the HTTP status code."""
    headers = {"Authorization": f"Bearer {token}"}
    response = httpx.get(f"{FS}/{path}", headers=headers)
    return response.status_code


def test_rules(a, b):
    """Act as the app (REST + the user's token) and check what the rules allow."""
    print("\n[Security rules - as the Flutter app]")
    ua, ea, ta = a      # user A: uid, email, token
    ub, eb, tb = b      # user B: uid, email, token

    # Creating profiles
    status = rest_create_profile(ua, ta, ea, age=10)
    check(status == 403, "profile with age 10 is rejected (must be 18-120)")
    status = rest_create_profile(ua, ta, "someone@else.com", age=30)
    check(status == 403, "profile with an email that isn't the signed-in user's is rejected")
    status = rest_create_profile(ua, ta, ea, age=30)
    check(status == 200, "valid profile creation is allowed")
    status = rest_create_profile(ub, tb, eb, age=40, sex="female")
    check(status == 200, "second user can create theirs")
    status = rest_create_profile(ub, ta, eb, age=40)
    check(status == 403, "user A cannot create user B's profile")
    status = rest_get(f"users/{ua}", ta)
    check(status == 200, "user A can read their own profile")

    # Saving answers from the app (FR-05)
    all_answers = {"profile": MY_DETAILS, "history": HISTORY,
                   "lifestyle": LIFESTYLE, "lastWeightKg": 70.5}
    status = rest_update(ua, ta, all_answers)
    check(status == 200, "saving My details, Medical history, Lifestyle and weight is allowed")

    # My details with an impossible height
    bad_height = dict(MY_DETAILS)
    bad_height["heightCm"] = 999
    status = rest_update(ua, ta, {"profile": bad_height})
    check(status == 403, "a height of 999 cm is rejected (must be 90-250)")

    # Drinks per week from someone who said they don't drink
    drinks_but_no_alcohol = dict(LIFESTYLE)
    drinks_but_no_alcohol["drinksPerWeek"] = 5
    status = rest_update(ua, ta, {"lifestyle": drinks_but_no_alcohol})
    check(status == 403, "drinks per week for someone who doesn't drink is rejected")

    # Drinks per week from someone who drinks
    drinker = dict(LIFESTYLE)
    drinker["drinksAlcohol"] = True
    drinker["drinksPerWeek"] = 5
    status = rest_update(ua, ta, {"lifestyle": drinker})
    check(status == 200, "drinks per week for someone who drinks is allowed")

    # Fields the app must never be able to add or change
    status = rest_update(ua, ta, {"isAdmin": True})
    check(status == 403, "an unknown extra field is rejected")
    status = rest_update(ua, ta, {"userEmail": "other@test.com"})
    check(status == 403, "the email cannot be changed")
    status = rest_get(f"users/{ub}", ta)
    check(status == 403, "user A cannot read user B's profile")

    # Only the API may write deep-check results
    fake = {"fields": {"risk_percentage": {"doubleValue": 1.0}}}
    r = httpx.post(f"{FS}/users/{ua}/deepCheckResults", json=fake,
                   headers={"Authorization": f"Bearer {ta}"})
    check(r.status_code == 403, "app cannot write its own deep-check result (no faking a risk %)")

    # No token, and a made-up token
    r = httpx.get(f"{FS}/users/{ua}")
    no_token = r.status_code
    check(no_token == 403, f"reading a profile with no token is denied by the rules ({no_token})")
    bad = rest_get(f"users/{ua}", "not-a-real-token")
    check(bad in (400, 401, 403), f"a malformed token is rejected before any data is returned ({bad})")


def test_api(a, b):
    """Call the API as two users and check what is saved and who can see it."""
    print("\n[API + database]")
    ua, _, ta = a       # user A: uid, token
    ub, _, tb = b       # user B: uid, token
    as_user_a = {"Authorization": f"Bearer {ta}"}
    as_user_b = {"Authorization": f"Bearer {tb}"}
    with TestClient(app) as c:
        health = c.get("/health").json()
        check(health["database"] is True, "/health reports the database connected")

        # No token: the prediction works, but nothing is saved
        r = c.post("/predict/deep/heart", json=HEART)
        check(r.status_code == 200 and r.json()["result_id"] is None,
              "anonymous deep check works but is NOT saved")

        # User A's token: saved, and the new result's id comes back
        r = c.post("/predict/deep/heart", json=HEART, headers=as_user_a)
        rid = r.json().get("result_id")
        check(r.status_code == 200 and rid, f"signed-in deep check is saved (result_id {rid})")

        # What was stored in Firestore
        saved = db.get_deep_check(ua, rid)
        record_ok = (saved and saved["diseaseInput"]["resting_bp"] == HEART["resting_bp"]
                     and saved["userID"] == ua and saved["diseaseType"] == "heart")
        check(record_ok, "stored record has the user, disease type and the exact inputs")

        # Each user sees only their own history
        r = c.get("/history", headers=as_user_a)
        history_a = r.json()["results"]
        check(len(history_a) == 1 and history_a[0]["resultID"] == rid,
              "user A's history contains exactly that result")
        r = c.get("/history", headers=as_user_b)
        history_b = r.json()["results"]
        check(history_b == [], "user B's history is empty (no leaking between users)")
        r = c.get(f"/history/{rid}", headers=as_user_b)
        check(r.status_code == 404, "user B cannot open user A's result by its id")

        # Missing or invalid token
        r = c.get("/history")
        check(r.status_code == 401, "/history without a token -> 401")
        r = c.post("/predict/deep/heart", json=HEART, headers={"Authorization": "Bearer garbage"})
        check(r.status_code == 401, "an invalid token -> 401")

        # The app reading the saved result straight from Firestore
        status = rest_get(f"users/{ua}/deepCheckResults/{rid}", ta)
        check(status == 200, "the app can read that saved result directly from Firestore")


def main():
    """Make two test users, run both groups of checks, then always delete the users."""
    db.init_db()
    a = new_user()
    b = new_user()
    try:
        test_rules(a, b)
        test_api(a, b)
    finally:
        # Clean up, even if a check crashed
        for uid, _, _ in (a, b):
            db.delete_user_data(uid)
            auth.delete_user(uid)

    # Summary line, and exit code 0 (all passed) or 1 (something failed)
    passed = all(results)
    if passed:
        verdict = "ALL CHECKS PASSED"
    else:
        verdict = "SOME CHECKS FAILED"
    print(f"\n{sum(results)}/{len(results)} checks passed -> " + verdict)
    if passed:
        raise SystemExit(0)
    else:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
