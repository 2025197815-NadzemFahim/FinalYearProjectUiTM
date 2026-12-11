"""Firestore data-access layer (the database in the ERD, Figure 3.14).

Every read/write the backend does to Firestore goes through this file, so the
data layout lives in one place. Layout (documented in docs/DATABASE.md):

    users/{userID}                               ERD: User
        userName, userEmail, userSex, userCreate_at, dateOfBirth, contactNumber
        profile {..}, history {..}, lifestyle {..}, lastWeightKg   (saved by the app)
    users/{userID}/deepCheckResults/{resultID}   ERD: DeepCheckResult
        resultID, userID, diseaseType, risk_percentage, explanation_text,
        created_at, modelName,
        diseaseInput { inputID, ...fields }      ERD: DiseaseInput + Heart/Stroke/DiabetesInput

Connection is chosen by environment variables:
    FIRESTORE_EMULATOR_HOST=127.0.0.1:8080   -> local emulator, no credentials needed
    FIREBASE_CREDENTIALS=path/to/serviceAccountKey.json -> real Firebase project
    neither                                  -> database disabled; predictions still work,
                                                deep-check results just aren't saved
"""
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone

import firebase_admin
import google.auth.credentials
from firebase_admin import credentials, firestore

PROJECT_ID = os.getenv("FIREBASE_PROJECT_ID", "demo-fyp-chronic")
USERS = "users"
RESULTS = "deepCheckResults"
DISEASE_TYPES = ("heart", "stroke", "diabetes")

_db = None


class _EmulatorCredential(credentials.Base):
    """The Admin SDK insists on a credential; the emulator accepts an anonymous one."""

    def get_credential(self):
        """An empty (anonymous) Google credential."""
        return google.auth.credentials.AnonymousCredentials()


def init_db() -> bool:
    """Connect once at startup. Returns True if a database is available."""
    global _db
    # Already connected
    if _db is not None:
        return True

    # Pick the connection from the environment variables (see the top of this file)
    if os.getenv("FIRESTORE_EMULATOR_HOST"):
        cred = _EmulatorCredential()
        mode = f"emulator at {os.environ['FIRESTORE_EMULATOR_HOST']}"
    elif os.getenv("FIREBASE_CREDENTIALS"):
        cred = credentials.Certificate(os.environ["FIREBASE_CREDENTIALS"])
        mode = "Firebase project"
    else:
        print("Database: disabled (set FIRESTORE_EMULATOR_HOST or FIREBASE_CREDENTIALS)", file=sys.stderr)
        return False

    # The Firebase app can only be set up once per process
    if not firebase_admin._apps:
        firebase_admin.initialize_app(cred, {"projectId": PROJECT_ID})
    _db = firestore.client()
    # stderr, so tools that print data (e.g. db_tool token) stay clean
    print(f"Database: connected to {mode} (project {PROJECT_ID})", file=sys.stderr)
    return True


def enabled() -> bool:
    """True when init_db() has connected to a database."""
    return _db is not None


def _require():
    """The database client; an error if init_db() hasn't connected yet."""
    if _db is None:
        raise RuntimeError("Database is not connected - call init_db() first.")
    return _db


def _user_doc(uid):
    """Reference to the document users/{uid}."""
    users = _require().collection(USERS)
    return users.document(uid)


# ---------------------------------------------------------------- User
MALAYSIA = timezone(timedelta(hours=8))


def create_user_profile(uid, user_name, user_email, date_of_birth: date, user_sex,
                        contact_number, details: dict | None = None) -> dict:
    """Create users/{uid}. Normally the Flutter app does this itself at Create
    Account (allowed by the security rules); this admin version is for seeding,
    tests and tools.

    The date of birth is stored as midnight Malaysian time, the same as the app
    writes it from a phone in Malaysia. `details` optionally adds the answer maps
    (profile / history / lifestyle / lastWeightKg) in the app's layout
    (mobile/lib/services/firestore_maps.dart)."""
    dob = datetime(date_of_birth.year, date_of_birth.month, date_of_birth.day, tzinfo=MALAYSIA)
    doc = {"userName": user_name, "userEmail": user_email, "userSex": user_sex,
           "dateOfBirth": dob, "contactNumber": contact_number,
           "userCreate_at": firestore.SERVER_TIMESTAMP}
    # Add the answer maps, if any were given
    if details:
        doc.update(details)
    _user_doc(uid).set(doc)
    return get_user(uid)


def age_from_birth(dob: datetime, today: date | None = None) -> int:
    """Whole years: one less if this year's birthday hasn't come yet (same as the app)."""
    born = dob.astimezone(MALAYSIA).date()
    if not today:
        today = datetime.now(MALAYSIA).date()
    years = today.year - born.year

    # Compare (month, day): is this year's birthday still ahead?
    birthday_not_yet = (today.month, today.day) < (born.month, born.day)
    if birthday_not_yet:
        years = years - 1
    return years


def _with_id(snap) -> dict:
    """A user document as a dict, with its document id added first as userID."""
    user = {"userID": snap.id}
    user.update(snap.to_dict())
    return user


def get_user(uid) -> dict | None:
    """One user's profile (with userID), or None if there is no such user."""
    snap = _user_doc(uid).get()
    if not snap.exists:
        return None
    return _with_id(snap)


def list_users(limit=100) -> list[dict]:
    """Up to `limit` user profiles (each with userID)."""
    query = _require().collection(USERS).limit(limit)
    return [_with_id(snap) for snap in query.stream()]


# ---------------------------------------------------------------- DeepCheckResult
def save_deep_check(uid, disease_type, disease_input: dict, risk_percentage,
                    explanation: list, model_name) -> str:
    """Store one deep-check prediction (FR-08) with the exact inputs the model saw.

    DeepCheckResult and DiseaseInput are 1:1 and always read together, so the
    input is embedded as a map instead of a separate collection - the usual
    Firestore way to model a one-to-one relationship.
    """
    if disease_type not in DISEASE_TYPES:
        raise ValueError(f"diseaseType must be one of {DISEASE_TYPES}")

    # A new, empty document in users/{uid}/deepCheckResults (Firestore picks the id)
    results = _user_doc(uid).collection(RESULTS)
    ref = results.document()

    # The inputs, with their own id first
    input_doc = {"inputID": uuid.uuid4().hex}
    input_doc.update(disease_input)

    ref.set({
        "resultID": ref.id,
        "userID": uid,
        "diseaseType": disease_type,
        "risk_percentage": float(risk_percentage),
        "explanation_text": list(explanation),
        "created_at": firestore.SERVER_TIMESTAMP,
        "modelName": model_name,
        "diseaseInput": input_doc,
    })
    return ref.id


def list_deep_checks(uid, disease_type=None, limit=50) -> list[dict]:
    """FR-10 View Prediction History: newest first, optionally one disease only."""
    query = _user_doc(uid).collection(RESULTS)
    # Only one disease, if asked
    if disease_type:
        disease_filter = firestore.FieldFilter("diseaseType", "==", disease_type)
        query = query.where(filter=disease_filter)
    # Newest first, at most `limit` results
    query = query.order_by("created_at", direction=firestore.Query.DESCENDING)
    query = query.limit(limit)
    return [snap.to_dict() for snap in query.stream()]


def get_deep_check(uid, result_id) -> dict | None:
    """One saved result of this user, or None if it isn't there."""
    result_ref = _user_doc(uid).collection(RESULTS).document(result_id)
    snap = result_ref.get()
    if not snap.exists:
        return None
    return snap.to_dict()


def delete_user_data(uid):
    """Remove a user's profile and all their results (tests / reset tools)."""
    user = _user_doc(uid)
    # Results first: deleting a document does not delete its sub-collections
    for snap in user.collection(RESULTS).stream():
        snap.reference.delete()
    user.delete()
