from django.core.exceptions import ValidationError, PermissionDenied

from django.utils.crypto import constant_time_compare
from django.views.decorators.debug import sensitive_variables


# ==========================================================
# PROTECTED SECURITY FIELDS
# ==========================================================

PROTECTED_SECURITY_FIELDS = frozenset({
    "is_active",
    "session_version",
    "password"
})

ACTOR_CREDENTIAL_FIELDS = frozenset({
    "is_active",
    "session_version",
    "password",
})


# ==========================================================
# SECURITY LIMITS
# ==========================================================

MAX_SECURITY_INTEGER = 2**63 - 1


# ==========================================================
# INITIAL SESSION VERSION VALIDATION
# ==========================================================

def validate_initial_session_version(session_version):

    if (
        type(session_version) is not int
        or session_version != 0
    ):

        raise ValidationError(
            {
                "session_version": ValidationError(
                    "New accounts must start with "
                    "session version zero.",
                    code="invalid_initial_session_version",
                ),
            },
        )


# ==========================================================
# PROTECTED UPDATE FIELDS VALIDATION
# ==========================================================

def validate_protected_update_fields(fields):

    protected_fields = (
        PROTECTED_SECURITY_FIELDS
        & frozenset(fields)
    )

    if protected_fields:

        raise ValidationError(
            {
                field: ValidationError(
                    "This security field must be "
                    "modified through a controlled "
                    "operation.",
                    code="protected_security_field",
                )
                for field in sorted(protected_fields)
            },
        )


# ==========================================================
# ACTIVE STATUS TRANSITION VALIDATION
# ==========================================================

def validate_active_status_transition(
    *,
    user_id: int,
    expected_is_active: bool,
    expected_session_version: int,
    new_is_active: bool,
) -> None:

    errors = {}

    # ======================================================
    # USER IDENTIFIER
    # ======================================================

    if (
        type(user_id) is not int
        or not 1 <= user_id <= MAX_SECURITY_INTEGER
    ):

        errors["user_id"] = ValidationError(
            "User identifier must be a positive "
            "integer within the supported range.",
            code="invalid_user_id",
        )

    # ======================================================
    # EXPECTED ACTIVE STATUS
    # ======================================================

    if type(expected_is_active) is not bool:

        errors["expected_is_active"] = ValidationError(
            "Expected active status must be "
            "a boolean.",
            code="invalid_expected_active_status",
        )

    # ======================================================
    # NEW ACTIVE STATUS
    # ======================================================

    if type(new_is_active) is not bool:

        errors["new_is_active"] = ValidationError(
            "New active status must be "
            "a boolean.",
            code="invalid_new_active_status",
        )

    # ======================================================
    # EXPECTED SESSION VERSION
    # ======================================================

    if (
        type(expected_session_version) is not int
        or not (
            0 <= expected_session_version
            <= MAX_SECURITY_INTEGER
        )
    ):

        errors["expected_session_version"] = ValidationError(
            "Expected session version must be "
            "a non-negative integer within "
            "the supported range.",
            code="invalid_expected_session_version",
        )

    # ======================================================
    # SESSION VERSION OVERFLOW PROTECTION
    # ======================================================

    if (
        "expected_is_active" not in errors
        and "new_is_active" not in errors
        and "expected_session_version" not in errors
        and expected_is_active is True
        and new_is_active is False
        and expected_session_version == MAX_SECURITY_INTEGER
    ):

        errors["expected_session_version"] = ValidationError(
            "Session version cannot be incremented "
            "beyond the supported range.",
            code="session_version_overflow",
        )

    # ======================================================
    # VALIDATION RESULT
    # ======================================================

    if errors:

        raise ValidationError(errors)

# ==========================================================
# ACTOR CREDENTIAL VALIDATION
# ==========================================================


@sensitive_variables()
def validate_current_actor_credentials(
    *,
    actor,
    current_actor,
):

    if (
        actor is None
        or current_actor is None
        or actor._state.adding
        or current_actor._state.adding
        or actor.pk is None
        or actor.pk != current_actor.pk
        or actor._state.db != current_actor._state.db
    ):

        raise PermissionDenied(
            "A valid persisted user account is required."
        )

    if (
        ACTOR_CREDENTIAL_FIELDS
        & actor.get_deferred_fields()
        or ACTOR_CREDENTIAL_FIELDS
        & current_actor.get_deferred_fields()
    ):

        raise PermissionDenied(
            "Incomplete authentication credentials."
        )

    if (
        not actor.is_authenticated
        or not actor.is_active
        or not current_actor.is_active
    ):

        raise PermissionDenied(
            "A valid active user account is required."
        )

    if (
        actor.session_version
        != current_actor.session_version
        or not constant_time_compare(
            actor.password,
            current_actor.password,
        )
    ):

        raise PermissionDenied(
            "User credentials are no longer valid. "
            "Please authenticate again."
        )