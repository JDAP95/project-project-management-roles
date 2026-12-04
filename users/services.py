from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
)

from django.db import (
    DEFAULT_DB_ALIAS,
    router,
    transaction,
)

from django.db.transaction import TransactionManagementError

from core.permissions import (
    can_access_admin,
    can_manage_projects,
    get_manageable_members,
)

from users.models import User

from users.security import (
    MAX_SECURITY_INTEGER,
    validate_active_status_transition,
    validate_current_actor_credentials,
)


# ======================================================
# EXCEPTIONS
# ======================================================


class UserStatusConflictError(Exception):
    """
    Raised when a user status transition cannot
    be completed consistently.
    """


# ======================================================
# INPUT VALIDATION
# ======================================================


def _validate_user_status_inputs(
    *,
    actor: User,
    user_id: int,
    is_active: bool,
    administrative: bool,
) -> None:
    """
    Validates the input parameters required for a
    controlled user status transition.

    This operation does not access the database
    or determine the actor's current permissions.
    """

    # ACTOR VALIDATION

    if not isinstance(actor, User):

        raise PermissionDenied(
            "A valid user account is required."
        )

    if (
        actor._state.adding
        or type(actor.pk) is not int
        or not 1 <= actor.pk <= MAX_SECURITY_INTEGER
    ):

        raise PermissionDenied(
            "A persisted user account is required."
        )

    # TRANSITION PARAMETER VALIDATION

    errors = {}

    if (
        type(user_id) is not int
        or not 1 <= user_id <= MAX_SECURITY_INTEGER
    ):

        errors["user_id"] = ValidationError(
            "User identifier must be a positive integer "
            "within the supported range.",
            code="invalid_user_id",
        )

    if type(is_active) is not bool:

        errors["is_active"] = ValidationError(
            "Active status must be a boolean.",
            code="invalid_active_status",
        )

    if type(administrative) is not bool:

        errors["administrative"] = ValidationError(
            "Administrative context must be a boolean.",
            code="invalid_administrative_context",
        )

    if errors:

        raise ValidationError(errors)


# ======================================================
# DATABASE ROUTING
# ======================================================


def _get_status_database_alias(
    *,
    actor: User,
) -> str:
    """
    Resolves the database used for user status changes.

    User status transitions currently support the
    default database only.
    """

    using = router.db_for_write(
        User,
        instance=actor,
    )

    if (
        using != DEFAULT_DB_ALIAS
        or actor._state.db != using
    ):

        raise PermissionDenied(
            "Unsupported user database context."
        )

    return using


# ======================================================
# CURRENT USER RETRIEVAL
# ======================================================


def _get_locked_status_users(
    *,
    actor_id: int,
    user_id: int,
    using: str,
) -> tuple[User, User]:
    """
    Retrieves the current actor and target user within
    an active database transaction.

    Rows are requested in primary key order to reduce
    the risk of deadlocks on supported database engines.
    """

    connection = transaction.get_connection(
        using=using,
    )

    if not connection.in_atomic_block:

        raise TransactionManagementError(
            "User status retrieval requires "
            "an active atomic transaction."
        )

    users = {
        user.pk: user
        for user in (
            User.objects
            .using(using)
            .select_for_update()
            .filter(
                pk__in=(actor_id, user_id),
            )
            .order_by("pk")
        )
    }

    current_actor = users.get(actor_id)

    if current_actor is None:

        raise PermissionDenied(
            "A valid user account is required."
        )

    current_user = users.get(user_id)

    if current_user is None:

        raise User.DoesNotExist(
            "The requested user does not exist."
        )

    return current_actor, current_user


# ======================================================
# ACTOR CREDENTIAL VALIDATION
# ======================================================


def _validate_current_actor_credentials(
    *,
    actor: User,
    current_actor: User,
) -> None:

    validate_current_actor_credentials(
        actor=actor,
        current_actor=current_actor,
    )


# ======================================================
# STATUS TRANSITION AUTHORIZATION
# ======================================================


def _authorize_user_status_transition(
    *,
    actor: User,
    user: User,
    is_active: bool,
    administrative: bool,
    using: str,
) -> None:
    """
    Authorizes a user status transition using the
    current persisted actor and target user.

    Administrative operations require an active
    superuser with staff privileges.

    Ordinary operations are restricted to manageable
    member accounts.

    This operation does not modify database records.
    """

    # ACTOR AUTHORIZATION

    if administrative:

        if not can_access_admin(actor):

            raise PermissionDenied(
                "Administrative privileges are required."
            )

    else:

        if not can_manage_projects(actor):

            raise PermissionDenied(
                "User management privileges are required."
            )

    # SELF-DEACTIVATION PROTECTION

    if (
        actor.pk == user.pk
        and is_active is False
    ):

        raise ValidationError(
            {
                "is_active": ValidationError(
                    "You cannot deactivate your own account.",
                    code="self_deactivation_not_allowed",
                ),
            },
        )

    # TARGET AUTHORIZATION

    if not administrative:

        manageable_members = get_manageable_members(
            user=actor,
            queryset=User.objects.using(using),
        )

        if not manageable_members.filter(
            pk=user.pk,
        ).exists():

            raise PermissionDenied(
                "You are not authorized to manage "
                "this user account."
            )


# ======================================================
# PERSISTED RESULT VALIDATION
# ======================================================


def _get_status_transition_result(
    *,
    user_id: int,
    expected_is_active: bool,
    expected_session_version: int,
    using: str,
) -> User:
    """
    Retrieves and verifies the persisted result of
    a controlled user status transition.
    """

    try:

        user = (
            User.objects
            .using(using)
            .select_for_update()
            .get(pk=user_id)
        )

    except User.DoesNotExist as error:

        raise UserStatusConflictError(
            "The updated user could not be retrieved."
        ) from error

    if (
        user.is_active != expected_is_active
        or user.session_version != expected_session_version
    ):

        raise UserStatusConflictError(
            "The persisted user status does not match "
            "the expected transition result."
        )

    return user


# ======================================================
# PUBLIC USER STATUS SERVICE
# ======================================================


def change_user_status(
    *,
    actor: User,
    user_id: int,
    is_active: bool,
    administrative: bool = False,
) -> User:
    """
    Changes a user's active status through a controlled,
    authorized and atomic operation.

    Deactivation increments the session version,
    invalidating previously authenticated sessions.

    Reactivation preserves the session version and
    does not restore previously revoked sessions.

    Redundant operations do not modify database records.

    Returns the current persisted user instance.

    The administrative context must be supplied by
    trusted application code, never directly by clients.
    """

    # INPUT VALIDATION

    _validate_user_status_inputs(
        actor=actor,
        user_id=user_id,
        is_active=is_active,
        administrative=administrative,
    )

    # DATABASE ROUTING

    using = _get_status_database_alias(
        actor=actor,
    )

    # TRANSACTIONAL STATUS TRANSITION

    with transaction.atomic(using=using):

        # CURRENT USER RETRIEVAL

        current_actor, current_user = (
            _get_locked_status_users(
                actor_id=actor.pk,
                user_id=user_id,
                using=using,
            )
        )

        # ACTOR CREDENTIAL VALIDATION

        _validate_current_actor_credentials(
            actor=actor,
            current_actor=current_actor,
        )

        # TRANSITION AUTHORIZATION

        _authorize_user_status_transition(
            actor=current_actor,
            user=current_user,
            is_active=is_active,
            administrative=administrative,
            using=using,
        )

        # REDUNDANT OPERATION PROTECTION

        if current_user.is_active == is_active:

            return current_user

        # ORIGINAL SECURITY STATE

        previous_is_active = current_user.is_active

        previous_session_version = (
            current_user.session_version
        )

        # TRANSITION VALIDATION

        validate_active_status_transition(
            user_id=current_user.pk,
            expected_is_active=previous_is_active,
            expected_session_version=previous_session_version,
            new_is_active=is_active,
        )

        # EXPECTED SESSION VERSION

        expected_session_version = (
            previous_session_version
            + int(is_active is False)
        )

        # PROPOSED MODEL STATE

        current_user.is_active = is_active

        current_user.session_version = (
            expected_session_version
        )

        current_user.full_clean()

        # CONDITIONAL DATABASE UPDATE

        updated_rows = (
            User.objects
            .using(using)
            ._transition_active_status(
                user_id=current_user.pk,
                expected_is_active=previous_is_active,
                expected_session_version=previous_session_version,
                new_is_active=is_active,
            )
        )

        if updated_rows != 1:

            raise UserStatusConflictError(
                "The user status changed concurrently "
                "or the transition could not be completed."
            )

        # PERSISTED RESULT VALIDATION

        return _get_status_transition_result(
            user_id=current_user.pk,
            expected_is_active=is_active,
            expected_session_version=expected_session_version,
            using=using,
        )