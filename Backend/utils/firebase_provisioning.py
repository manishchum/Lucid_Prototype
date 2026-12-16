from typing import Optional

from fastapi import HTTPException

from utils.auth import _ensure_firebase_admin_initialized
from utils.db.users_db import DEFAULT_PASSWORD


def get_existing_firebase_account(email: str):
    """(uid, email_verified) of the Firebase account registered for this email, or None when there is none."""
    normalized_email = (email or "").strip().lower()
    if not normalized_email:
        return None
    _ensure_firebase_admin_initialized()
    from firebase_admin import auth as firebase_auth

    try:
        record = firebase_auth.get_user_by_email(normalized_email)
    except firebase_auth.UserNotFoundError:
        return None
    return record.uid, bool(record.email_verified)


def ensure_firebase_user(email: str, display_name: Optional[str], plain_password_or_none: Optional[str]) -> str:
    """uid only; see ensure_firebase_user_with_status."""
    return ensure_firebase_user_with_status(email, display_name, plain_password_or_none)[0]


def ensure_firebase_user_with_status(email: str, display_name: Optional[str], plain_password_or_none: Optional[str]):
    """(uid, created). `created` is False when the account already existed (its password is left untouched), so the
    caller knows whether the password it supplied is the one in force.
    """
    return _ensure_firebase_user(email, display_name, plain_password_or_none)


def _ensure_firebase_user(email: str, display_name: Optional[str], plain_password_or_none: Optional[str]):
    """
    Ensure a Firebase Auth user exists for the given email.

    Behavior:
    1) Try to load user by email.
    2) If found, return uid.
    3) If not found, create user with provided password or DEFAULT_PASSWORD, then return uid.
    """
    normalized_email = (email or "").strip().lower()
    if not normalized_email:
        raise HTTPException(status_code=400, detail="Email is required for Firebase provisioning")

    _ensure_firebase_admin_initialized()

    from firebase_admin import auth as firebase_auth

    try:
        existing_user = firebase_auth.get_user_by_email(normalized_email)
        # An account that already exists is returned AS IS. Its password is never overwritten here: Firebase
        # accounts are global (not per company), so resetting it to the supplied/default password let whoever
        # provisioned a user take over an existing account (the previous code did exactly that). A user who needs
        # a new password gets it through the password-reset flow, not through user creation.
        return existing_user.uid, False
    except firebase_auth.UserNotFoundError:
        password = plain_password_or_none or DEFAULT_PASSWORD 
        try:
            created_user = firebase_auth.create_user(
                email=normalized_email,
                display_name=display_name,
                password=password,
            )
            return created_user.uid, True
        except Exception as exc:
            raise HTTPException(status_code=500, detail="Failed to create Firebase user") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Failed to fetch Firebase user") from exc