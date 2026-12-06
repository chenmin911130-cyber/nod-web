"""Optional basic profile (name, phone, age, gender).

Phone is format-validated only: no SMS, no verification badge, not unique and
never used for sign-in or account linking. Every field is optional and none of
them gates a feature, so a saved profile is always skippable.
"""
from __future__ import annotations

from typing import Any

from server.db import User

NAME_MAX = 120
AGE_MIN = 0
AGE_MAX = 120
GENDERS = frozenset({"male", "female", "other", "prefer_not_to_say"})
UPDATE_FIELDS = frozenset({"name", "phone", "age", "gender", "onboarding_completed"})
_PHONE_IGNORED = " -()"


class ProfileError(ValueError):
    """Invalid input. Messages never echo the submitted value."""


def normalize_name(raw: Any) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise ProfileError("Name must be text")
    name = raw.strip()
    if len(name) > NAME_MAX:
        raise ProfileError(f"Name must be at most {NAME_MAX} characters")
    return name


def normalize_phone(raw: Any) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ProfileError("Phone must be text")
    compact = raw.strip()
    for ch in _PHONE_IGNORED:
        compact = compact.replace(ch, "")
    if not compact:
        return None
    # A country code is never guessed: a local-only number must not be stored as if it were
    # international. The native UI labels the field "include country code".
    if not compact.startswith("+"):
        raise ProfileError("Phone must start with + and the country code")
    digits = compact[1:]
    if not digits.isdigit() or not digits.isascii():
        raise ProfileError("Phone must contain only digits, spaces, hyphens, parentheses or a leading +")
    if not 7 <= len(digits) <= 15:
        raise ProfileError("Phone must have 7 to 15 digits after +")
    if digits[0] == "0":
        raise ProfileError("Phone must start with a non-zero digit after +")
    return f"+{digits}"


def normalize_age(raw: Any) -> int | None:
    if raw is None:
        return None
    # bool is an int subclass; a true/false flag must never become an age.
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ProfileError("Age must be a whole number of years")
    if not AGE_MIN <= raw <= AGE_MAX:
        raise ProfileError(f"Age must be between {AGE_MIN} and {AGE_MAX}")
    return raw


def normalize_gender(raw: Any) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ProfileError("Gender must be text")
    gender = raw.strip()
    if not gender:
        return None
    if gender not in GENDERS:
        raise ProfileError("Gender must be one of: " + ", ".join(sorted(GENDERS)))
    return gender


def profile_payload(user: User) -> dict[str, Any]:
    age = getattr(user, "age", None)
    return {
        "phone": getattr(user, "phone", None) or None,
        "age": age if isinstance(age, int) and not isinstance(age, bool) else None,
        "gender": getattr(user, "gender", None) or None,
        "onboarding_completed": bool(getattr(user, "onboarding_completed", False)),
    }


def validate_profile_update(body: dict[str, Any]) -> dict[str, Any]:
    """Return the column values to write, or {} when nothing changes.

    The whole payload is validated before any statement runs, so one bad field saves nothing.
    """
    unknown = set(body) - UPDATE_FIELDS
    if unknown:
        # Names are not echoed back: the request body is unvalidated input.
        raise ProfileError("Only name, phone, age, gender and onboarding_completed can be updated")

    changes: dict[str, Any] = {}
    if "name" in body:
        changes["name"] = normalize_name(body["name"])
    if "phone" in body:
        changes["phone"] = normalize_phone(body["phone"])
    if "age" in body:
        changes["age"] = normalize_age(body["age"])
    if "gender" in body:
        changes["gender"] = normalize_gender(body["gender"])
    if "onboarding_completed" in body:
        flag = body["onboarding_completed"]
        if not isinstance(flag, bool):
            raise ProfileError("onboarding_completed must be true or false")
        # Saving the profile page or skipping it marks onboarding done; false never un-does that.
        if flag:
            changes["onboarding_completed"] = True
    return changes
