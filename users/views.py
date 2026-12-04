import logging

from django.contrib.auth.views import LoginView, LogoutView

from django.views.generic import (
    CreateView,
    TemplateView,
    ListView,
    UpdateView,
    View,
    FormView,
)

from django.views.generic.detail import SingleObjectMixin

from django.core.exceptions import PermissionDenied, ValidationError
from django.contrib.auth.password_validation import validate_password

from django.http import HttpResponseBadRequest, HttpResponseRedirect, HttpResponse, Http404

from django.urls import reverse_lazy

from django.shortcuts import redirect, get_object_or_404

from django.db import IntegrityError, transaction, OperationalError

from django.db.models import Sum, Q, Count

from .models import User
from .services import (
    change_user_status,
    UserStatusConflictError,
)

from .forms import (
    LoginForm,
    RegisterForm,
    MemberCreationForm,
    MemberUpdateForm,
    MemberPasswordForm,
)

from tasks.models import Task
from projects.models import Project

from core.mixins import (
    ActiveUserRequiredMixin,
    ManagerRequiredMixin,
    MemberManagementMixin,
)

from core.permissions import (
    is_active_authenticated_user,
    can_manage_projects,
    get_accessible_projects,
    get_accessible_tasks,
    get_manageable_tasks,
    get_updatable_tasks,
    get_manageable_members,
)

from django.utils.decorators import method_decorator

from django.views.decorators.debug import (
    sensitive_post_parameters,
    sensitive_variables,
)

from users.security import (
    validate_current_actor_credentials,
)


# ==========================================================
# USER FORM PERSISTENCE
# ==========================================================


logger = logging.getLogger(__name__)


class UserFormPersistenceMixin:

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    def add_persistence_error(self, form, error):
        if isinstance(error, ValidationError):
            if hasattr(error, "error_dict"):
                for field, errors in error.error_dict.items():
                    target = field if field in form.fields and not form.fields[field].disabled else None
                    form.add_error(target, ValidationError(errors))
            else:
                form.add_error(None, error)
        else:
            logger.warning("Account persistence integrity conflict in %s.", type(self).__name__)
            form.add_error(None, "The account could not be saved because of a data integrity conflict.")

    def form_valid(self, form):
        try:
            with transaction.atomic():
                response = super().form_valid(form)
        except (ValidationError, IntegrityError) as error:
            self.object = None
            form = self.get_form()
            form.is_valid()
            self.add_persistence_error(form, error)
            return self.form_invalid(form)
        return response


class MemberPersistenceMixin:
    """Revalidate member management permissions inside the transaction."""

    def get_current_manager(self):

        actor = User.objects.filter(
            pk=self.request.user.pk,
        ).first()

        if not can_manage_projects(actor):

            raise PermissionDenied(
                "An active manager account is required."
            )

        validate_current_actor_credentials(
            actor=self.request.user,
            current_actor=actor,
        )

        return actor

    def get_current_member(self, pk, *, lock=True):

        current_manager = self.get_current_manager()

        members = get_manageable_members(
            user=current_manager,
            queryset=User.objects.all(),
        )

        if lock:

            members = members.select_for_update()

        return get_object_or_404(
            members,
            pk=pk,
        )


# ==========================================================
# AUTHENTICATION
# ==========================================================



class UserLogin(LoginView):

    template_name = "users/login.html"
    authentication_form = LoginForm
    next_page = reverse_lazy("projects:list")

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]


@method_decorator(
    sensitive_post_parameters(),
    name="dispatch",
)
class UserRegister(
    UserFormPersistenceMixin,
    CreateView,
):

    model = User
    template_name = "users/register.html"
    form_class = RegisterForm
    success_url = reverse_lazy("users:login")

    def dispatch(self, request, *args, **kwargs):

        if is_active_authenticated_user(request.user):

            return redirect("users:user-dashboard")

        return super().dispatch(
            request,
            *args,
            **kwargs,
        )


class UserLogout(LogoutView):

    next_page = reverse_lazy("users:login")

    http_method_names = [
        "post",
        "options",
    ]


# ==========================================================
# MEMBER MANAGEMENT
# ==========================================================


@method_decorator(
    sensitive_post_parameters(),
    name="dispatch",
)
class UserCreate(
    ManagerRequiredMixin,
    MemberPersistenceMixin,
    UserFormPersistenceMixin,
    CreateView,
):

    model = User
    template_name = "users/user_form.html"
    form_class = MemberCreationForm
    success_url = reverse_lazy("users:list")

    def get_form_kwargs(self):

        kwargs = super().get_form_kwargs()

        kwargs["manager"] = self.get_current_manager()

        return kwargs


class UserUpdate(
    MemberManagementMixin,
    MemberPersistenceMixin,
    UserFormPersistenceMixin,
    UpdateView,
):

    model = User
    template_name = "users/user_form.html"
    form_class = MemberUpdateForm
    success_url = reverse_lazy("users:list")

    def form_valid(self, form):
        member_pk = self.object.pk
        try:
            with transaction.atomic():
                member = self.get_current_member(member_pk)
                for field in ("username", "email", "job_title"):
                    setattr(member, field, form.cleaned_data[field])
                form.instance = member
                member = form.save()
                success_url = self.get_success_url()
        except (ValidationError, IntegrityError) as error:
            self.object = self.get_current_member(member_pk, lock=False)
            form = self.get_form()
            form.is_valid()
            # ModelForm validation mutates its instance; keep context current.
            self.object = self.get_current_member(member_pk, lock=False)
            self.add_persistence_error(form, error)
            return self.form_invalid(form)

        self.object = member
        form.instance = member
        return HttpResponseRedirect(success_url)


class UserList(
    MemberManagementMixin,
    ListView,
):

    model = User
    template_name = "users/user_list.html"
    context_object_name = "members"

    ordering = ["username"]


# ==========================================================
# MEMBER STATUS MANAGEMENT
# ==========================================================


class UserStatusUpdate(
    MemberManagementMixin,
    SingleObjectMixin,
    View,
):

    model = User

    http_method_names = [
        "post",
        "options",
    ]

    def post(self, request, *args, **kwargs):

        # ==================================================
        # TARGET USER RETRIEVAL
        # ==================================================

        member = self.get_object()

        # ==================================================
        # ACTION VALIDATION
        # ==================================================

        action = request.POST.get("action")

        if action not in ("activate", "deactivate"):

            return HttpResponseBadRequest(
                "Invalid action."
            )

        # ==================================================
        # CONTROLLED STATUS TRANSITION
        # ==================================================

        try:

            change_user_status(
                actor=request.user,
                user_id=member.pk,
                is_active=(action == "activate"),
                administrative=False,
            )

        # ==================================================
        # TARGET AVAILABILITY ERRORS
        # ==================================================

        except User.DoesNotExist as error:

            raise Http404(
                "The requested user does not exist."
            ) from error

        # ==================================================
        # VALIDATION ERRORS
        # ==================================================

        except ValidationError:

            return HttpResponseBadRequest(
                "The account status could not be updated."
            )

        # ==================================================
        # PERSISTENCE CONFLICTS
        # ==================================================

        except (
            UserStatusConflictError,
            IntegrityError,
        ):

            logger.warning(
                "Account status persistence conflict."
            )

            return HttpResponse(
                "The account status conflicts "
                "with existing data.",
                status=409,
            )

        # ==================================================
        # DATABASE OPERATION ERRORS
        # ==================================================

        except OperationalError:

            logger.error(
                "Database operation failed during "
                "account status transition."
            )

            return HttpResponse(
                "The account status could not be updated "
                "at this time.",
                status=503,
            )

        # ==================================================
        # SUCCESS RESPONSE
        # ==================================================

        return redirect("users:list")


# ==========================================================
# MEMBER PASSWORD MANAGEMENT
# ==========================================================


@method_decorator(
    sensitive_post_parameters(),
    name="dispatch",
)
class UserPasswordUpdate(
    MemberManagementMixin,
    MemberPersistenceMixin,
    SingleObjectMixin,
    FormView,
):

    model = User
    template_name = "users/user_password_form.html"
    form_class = MemberPasswordForm
    success_url = reverse_lazy("users:list")

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    def get_context_data(self, **kwargs):

        self.object = self.get_object()

        return super().get_context_data(**kwargs)

    def get_form_kwargs(self):

        kwargs = super().get_form_kwargs()

        self.object = self.get_object()

        kwargs["user"] = self.object

        return kwargs

    @sensitive_variables()
    def form_valid(self, form):

        member_pk = self.object.pk

        try:

            with transaction.atomic():

                current_member = self.get_current_member(member_pk)

                validate_password(
                    form.cleaned_data["new_password1"],
                    current_member,
                )
                form.user = current_member

                member = form.save(commit=False)

                member.save(
                    update_fields=[
                        "password",
                        "updated_at",
                    ],
                )

                success_url = self.get_success_url()

        except (ValidationError, IntegrityError) as error:

            self.object = self.get_current_member(member_pk, lock=False)

            # Do not retain the password submission after a failed write.
            form = self.form_class(user=self.object, data={})
            form.is_valid()

            if isinstance(error, ValidationError):
                form.add_error(None, error)
            else:
                logger.warning("Password persistence integrity conflict.")
                form.add_error(
                    None,
                    "The password could not be updated "
                    "because of a data integrity conflict.",
                )

            return self.form_invalid(form)

        self.object = member
        return HttpResponseRedirect(success_url)


# ==========================================================
# PERSONAL DASHBOARD
# ==========================================================


class UserDashboard(
    ActiveUserRequiredMixin,
    TemplateView,
):

    template_name = "users/dashboard.html"

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        user = self.request.user

        # ==================================================
        # ACCESSIBLE PROJECTS
        # ==================================================

        projects = get_accessible_projects(
            user=user,
            queryset=Project.objects.all(),
        )

        # ==================================================
        # PERSONAL TASKS
        # ==================================================

        tasks = get_accessible_tasks(
            user=user,
            queryset=Task.objects.filter(
                assigned_to=user,
            ),
        )

        # ==================================================
        # TASK KPIs
        # ==================================================

        task_stats = tasks.aggregate(

            total_tasks=Count("pk"),

            completed_tasks=Count(
                "pk",
                filter=Q(
                    status=Task.Status.DONE,
                ),
            ),

            in_progress_tasks=Count(
                "pk",
                filter=Q(
                    status=Task.Status.IN_PROGRESS,
                ),
            ),

            pending_tasks=Count(
                "pk",
                filter=Q(
                    status=Task.Status.TODO,
                ),
            ),

            blocked_tasks=Count(
                "pk",
                filter=Q(
                    status=Task.Status.BLOCKED,
                ),
            ),

            total_hours=Sum(
                "actual_hours",
                default=0,
            ),
        )

        context.update(task_stats)

        # ==================================================
        # PROJECT KPIs
        # ==================================================

        context["total_projects"] = projects.count()

        # ==================================================
        # PERSONAL COMPLETION RATE
        # ==================================================

        context["completion_rate"] = (
            round(
                task_stats["completed_tasks"]
                / task_stats["total_tasks"] * 100,
                2,
            )
            if task_stats["total_tasks"]
            else 0
        )

        # ==================================================
        # RECENT PERSONAL TASKS
        # ==================================================

        context["tasks"] = list(
            tasks.select_related(
                "project",
                "assigned_to",
                "created_by",
            ).order_by(
                "-updated_at",
                "-pk",
            )[:5]
        )

        # ==================================================
        # RECENT ACCESSIBLE PROJECTS
        # ==================================================

        context["projects"] = projects.select_related(
            "created_by",
        ).order_by(
            "-updated_at",
            "-pk",
        )[:5]

        # ==================================================
        # TASK PERMISSIONS
        # ==================================================

        displayed_tasks = Task.objects.filter(
            pk__in=[
                task.pk
                for task in context["tasks"]
            ],
        )

        context["manageable_task_ids"] = set(
            get_manageable_tasks(
                user=user,
                queryset=displayed_tasks,
            ).values_list(
                "pk",
                flat=True,
            )
        )

        context["updatable_task_ids"] = set(
            get_updatable_tasks(
                user=user,
                queryset=displayed_tasks,
            ).values_list(
                "pk",
                flat=True,
            )
        )

        return context