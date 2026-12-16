"""Phase 3b: phone sign-in must only ever bind the person who proved the phone.

AUTH_OTP_HARDENING=true switches on three things in /api/auth/send-otp and /api/auth/verify-otp:
  1. send-otp answers the same way for a registered and an unregistered phone (no "not registered" / "deactivated"
     answers that let anyone test which numbers are customers). Unknown numbers get no SMS but DO consume the same
     resend cooldown and hourly quota, so the 429s do not leak it either.
  2. A phone shared by more than one user account is ambiguous and is refused, not resolved to an arbitrary row.
  3. Firebase accounts are linked to the app user only when they are not already linked to a DIFFERENT user (the old
     code upserted the link on firebase_uid, silently moving a Firebase identity from one app user to another, and
     picked up whichever Firebase account owned the phone number).
Off by default: the mobile app currently shows "Phone number is not registered" for unknown numbers.
"""
from __future__ import annotations

import os
from typing import Any, Optional


def otp_hardening_enabled() -> bool:
    return os.getenv("AUTH_OTP_HARDENING", "false").strip().lower() in ("1", "true", "yes")


def firebase_account_belongs_to(service_client: Any, firebase_uid: str, user_id: str) -> bool:
    """False when this Firebase account is already linked to a different app user (mapping table or legacy column).
    An account linked to nobody, or to this user, is fine. A failed lookup raises: the caller must refuse, not guess."""
    mapped = (
        service_client.table("user_firebase_uids").select("user_id").eq("firebase_uid", firebase_uid).limit(5).execute().data
        or []
    )
    legacy = (
        service_client.table("users").select("user_id").eq("firebase_uid", firebase_uid).limit(5).execute().data or []
    )
    return all(str(row.get("user_id")) == str(user_id) for row in [*mapped, *legacy])


def phone_is_ambiguous(rows: Optional[list]) -> bool:
    """True when a phone lookup matched more than one account."""
    return len(rows or []) > 1
