from users.models import User


def get_accessible_projects(user, queryset):
    """Returns the projects accessible to the given user."""

    if not user.is_authenticated:
        return queryset.none()

    if user.is_superuser:
        return queryset

    if user.account_type == User.AccountType.MANAGER:
        return queryset.filter(created_by=user)

    return queryset.filter(
        assignments__user=user
    ).distinct()

def get_manageable_projects(user, queryset):
    """Returns the projects manageable by the given user."""

    if not user.is_authenticated:
        return queryset.none()

    if user.is_superuser:
        return queryset

    if user.account_type != User.AccountType.MANAGER:
        return queryset.none()

    return queryset.filter(
        created_by=user,
        assignments__user=user,
        assignments__role__code="MANAGER",
        assignments__role__is_active=True,
    ).distinct()