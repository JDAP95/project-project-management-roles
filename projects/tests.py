from datetime import timedelta, date

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.http import Http404
from django.test import TestCase, RequestFactory, override_settings
from django.utils import timezone
from django.contrib.admin import AdminSite
from projects.admin import ProjectAdmin
from users.models import User

from roles.models import Role

from projects.models import Project, validate_finite_number
from projects.forms import ProjectForm
from projects.services import create_project

from projects.views import (
    ProjectList,
    ProjectDetail,
    ProjectCreate,
    ProjectUpdate,
    ProjectDelete,
)

from assignments.models import Assignment
from assignments.services import create_assignment

from messaging.models import Chat
from unittest.mock import patch
from types import SimpleNamespace
from django import forms
from django.db.models.deletion import RestrictedError
from django.urls import reverse
from tasks.models import Task
from projects.views import ProjectPersistenceMixin, ProjectDashboard, GlobalDashboard


@override_settings(
    PASSWORD_HASHERS=[
        "django.contrib.auth.hashers.MD5PasswordHasher",
    ]
)
class ProjectTests(TestCase):

    # ======================================================
    # TEST DATA
    # ======================================================

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            username="projects_admin",
            email="projects_admin@example.com",
            password="ProjectTestPassword123!",
            account_type=User.AccountType.MANAGER,
        )

        cls.manager = User.objects.create_user(
            username="projects_manager",
            email="projects_manager@example.com",
            password="ProjectTestPassword123!",
            account_type=User.AccountType.MANAGER,
        )

        cls.external_manager = User.objects.create_user(
            username="external_manager",
            email="external_manager@example.com",
            password="ProjectTestPassword123!",
            account_type=User.AccountType.MANAGER,
        )

        cls.member = User.objects.create_user(
            username="projects_member",
            email="projects_member@example.com",
            password="ProjectTestPassword123!",
            account_type=User.AccountType.MEMBER,
            created_by=cls.manager,
        )

        cls.external_member = User.objects.create_user(
            username="external_member",
            email="external_member@example.com",
            password="ProjectTestPassword123!",
            account_type=User.AccountType.MEMBER,
            created_by=cls.external_manager,
        )

        cls.role = Role.objects.create(
            code="PROJECT_DEVELOPER",
            name="Project Developer",
            is_active=True,
        )

        cls.project = create_project(
            project=Project(
                name="Main Project",
                description="Project testing",
                start_date=timezone.localdate(),
                estimated_hours=100,
            ),
            user=cls.manager,
        )

        cls.external_project = create_project(
            project=Project(
                name="External Project",
                description="Project isolation testing",
                start_date=timezone.localdate(),
                estimated_hours=200,
            ),
            user=cls.external_manager,
        )

        create_assignment(
            user=cls.member,
            project=cls.project,
            role=cls.role,
        )

        create_assignment(
            user=cls.external_member,
            project=cls.external_project,
            role=cls.role,
        )

    # ======================================================
    # TEST HELPERS
    # ======================================================

    def project_data(self, **overrides):

        data = {
            "name": "New Project",
            "description": "Project validation testing",
            "status": Project.Status.PLANNED,
            "start_date": timezone.localdate(),
            "end_date": (
                timezone.localdate()
                + timedelta(days=30)
            ),
            "estimated_hours": 100,
            "actual_hours": 0,
        }

        data.update(overrides)

        return data

    def make_project(self, **overrides):

        data = self.project_data()

        data["created_by"] = self.manager

        data.update(overrides)

        return Project(**data)

    def make_request(self, user, method="GET", data=None):

        factory = RequestFactory()

        if method == "POST":

            request = factory.post(
                "/",
                data=data or {},
            )

        else:

            request = factory.get("/")

        request.user = user

        return request

    def assert_valid_form(self, form):

        self.assertTrue(
            form.is_valid(),
            form.errors.as_json(),
        )

    def assert_database_rejects_update(self, **fields):

        with self.assertRaises(IntegrityError):

            with transaction.atomic():

                Project.objects.filter(
                    pk=self.project.pk,
                ).update(**fields)

    # ======================================================
    # MODEL VALIDATION — 8 TESTS
    # ======================================================

    def test_valid_project_model(self):

        project = self.make_project()

        project.full_clean()

    def test_project_name_is_normalized(self):

        project = self.make_project(
            name="  New Project  ",
        )

        project.full_clean()

        self.assertEqual(
            project.name,
            "New Project",
        )

    def test_empty_project_name_is_rejected(self):

        for value in ("", "   "):

            with self.subTest(value=value):

                project = self.make_project(
                    name=value,
                )

                with self.assertRaises(ValidationError):

                    project.full_clean()

    def test_invalid_project_status_is_rejected(self):

        project = self.make_project(
            status="invalid",
        )

        with self.assertRaises(ValidationError):

            project.full_clean()

    def test_invalid_project_date_range_is_rejected(self):

        project = self.make_project(
            end_date=(
                timezone.localdate()
                - timedelta(days=1)
            ),
        )

        with self.assertRaises(ValidationError):

            project.full_clean()

    def test_project_accepts_optional_end_date(self):

        project = self.make_project(
            end_date=None,
        )

        project.full_clean()

    def test_negative_project_hours_are_rejected(self):

        for field in (
            "estimated_hours",
            "actual_hours",
        ):

            with self.subTest(field=field):

                project = self.make_project(
                    **{field: -1}
                )

                with self.assertRaises(ValidationError):

                    project.full_clean()

    def test_non_finite_project_hours_are_rejected(self):

        for field in (
            "estimated_hours",
            "actual_hours",
        ):

            for value in (
                float("inf"),
                float("-inf"),
                float("nan"),
            ):

                with self.subTest(
                    field=field,
                    value=value,
                ):

                    project = self.make_project(
                        **{field: value}
                    )

                    with self.assertRaises(ValidationError):

                        project.full_clean()

    # ======================================================
    # DATABASE CONSTRAINTS — 7 TESTS
    # ======================================================

    def test_database_rejects_empty_project_name(self):

        self.assert_database_rejects_update(
            name="",
        )

    def test_database_rejects_non_normalized_name(self):

        self.assert_database_rejects_update(
            name=" Main Project ",
        )

    def test_database_rejects_invalid_status(self):

        self.assert_database_rejects_update(
            status="invalid",
        )

    def test_database_rejects_invalid_date_range(self):

        self.assert_database_rejects_update(
            end_date=(
                self.project.start_date
                - timedelta(days=1)
            ),
        )

    def test_database_rejects_negative_estimated_hours(self):

        self.assert_database_rejects_update(
            estimated_hours=-1,
        )

    def test_database_rejects_negative_actual_hours(self):

        self.assert_database_rejects_update(
            actual_hours=-1,
        )

    def test_database_rejects_invalid_progress(self):

        for value in (-1, 101):

            with self.subTest(value=value):

                self.assert_database_rejects_update(
                    progress=value,
                )

    # ======================================================
    # PROJECT FORM — 5 TESTS
    # ======================================================

    def test_project_form_accepts_valid_data(self):

        form = ProjectForm(
            data=self.project_data(),
            user=self.manager,
        )

        self.assert_valid_form(form)

        project = form.save(commit=False)

        self.assertIsNone(project.pk)

        self.assertEqual(
            project.name,
            "New Project",
        )

    def test_project_form_rejects_invalid_date_range(self):

        form = ProjectForm(
            data=self.project_data(
                end_date=(
                    timezone.localdate()
                    - timedelta(days=1)
                ),
            ),
            user=self.manager,
        )

        self.assertFalse(form.is_valid())

    def test_project_form_rejects_negative_hours(self):

        for field in (
            "estimated_hours",
            "actual_hours",
        ):

            with self.subTest(field=field):

                form = ProjectForm(
                    data=self.project_data(
                        **{field: -1}
                    ),
                    user=self.manager,
                )

                self.assertFalse(form.is_valid())

    def test_project_form_updates_allowed_fields(self):

        form = ProjectForm(
            instance=self.project,
            data=self.project_data(
                name="Updated Project",
                status=Project.Status.ACTIVE,
                estimated_hours=150,
            ),
        )

        self.assert_valid_form(form)

        form.save()

        self.project.refresh_from_db()

        self.assertEqual(
            self.project.name,
            "Updated Project",
        )

        self.assertEqual(
            self.project.status,
            Project.Status.ACTIVE,
        )

        self.assertEqual(
            self.project.estimated_hours,
            150,
        )

    def test_project_form_ignores_protected_fields(self):

        original_owner = self.project.created_by_id
        original_progress = self.project.progress

        form = ProjectForm(
            instance=self.project,
            data=self.project_data(
                created_by=self.external_manager.pk,
                progress=100,
            ),
        )

        self.assert_valid_form(form)

        form.save()

        self.project.refresh_from_db()

        self.assertEqual(
            self.project.created_by_id,
            original_owner,
        )

        self.assertEqual(
            self.project.progress,
            original_progress,
        )

    # ======================================================
    # VIEW AUTHORIZATION — 8 TESTS
    # ======================================================

    def test_anonymous_user_cannot_access_project_list(self):

        response = ProjectList.as_view()(
            self.make_request(AnonymousUser()),
        )

        self.assertEqual(
            response.status_code,
            302,
        )

    def test_project_list_respects_actor_scope(self):

        for actor, expected_projects in (
            (self.manager, [self.project]),
            (self.member, [self.project]),
            (
                self.external_manager,
                [self.external_project],
            ),
            (
                self.external_member,
                [self.external_project],
            ),
            (
                self.admin,
                [self.project, self.external_project],
            ),
        ):

            with self.subTest(actor=actor):

                response = ProjectList.as_view()(
                    self.make_request(actor),
                )

                self.assertEqual(
                    response.status_code,
                    200,
                )

                self.assertCountEqual(
                    [
                        project.pk
                        for project in response.context_data[
                            "projects"
                        ]
                    ],
                    [
                        project.pk
                        for project in expected_projects
                    ],
                )

    def test_assigned_member_can_access_project_detail(self):

        response = ProjectDetail.as_view()(
            self.make_request(self.member),
            pk=self.project.pk,
        )

        self.assertEqual(
            response.status_code,
            200,
        )

    def test_external_users_cannot_access_project_detail(self):

        for actor in (
            self.external_manager,
            self.external_member,
        ):

            with self.subTest(actor=actor):

                with self.assertRaises(Http404):

                    ProjectDetail.as_view()(
                        self.make_request(actor),
                        pk=self.project.pk,
                    )

    def test_member_cannot_create_project(self):

        for method in ("GET", "POST"):

            with self.subTest(method=method):

                with self.assertRaises(PermissionDenied):

                    ProjectCreate.as_view()(
                        self.make_request(
                            self.member,
                            method=method,
                            data=self.project_data(),
                        ),
                    )

        self.assertFalse(
            Project.objects.filter(
                name="New Project",
            ).exists()
        )

    def test_manager_can_access_project_creation(self):

        response = ProjectCreate.as_view()(
            self.make_request(self.manager),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

    def test_external_manager_cannot_modify_project(self):

        original_name = self.project.name

        for view_class in (
            ProjectUpdate,
            ProjectDelete,
        ):

            for method in ("GET", "POST"):

                with self.subTest(
                    view=view_class.__name__,
                    method=method,
                ):

                    with self.assertRaises(Http404):

                        view_class.as_view()(
                            self.make_request(
                                self.external_manager,
                                method=method,
                                data=self.project_data(),
                            ),
                            pk=self.project.pk,
                        )

        self.project.refresh_from_db()

        self.assertEqual(
            self.project.name,
            original_name,
        )

    def test_owner_and_superuser_can_access_management(self):

        for actor in (
            self.manager,
            self.admin,
        ):

            for view_class in (
                ProjectUpdate,
                ProjectDelete,
            ):

                with self.subTest(
                    actor=actor,
                    view=view_class.__name__,
                ):

                    response = view_class.as_view()(
                        self.make_request(actor),
                        pk=self.project.pk,
                    )

                    self.assertEqual(
                        response.status_code,
                        200,
                    )

    # ======================================================
    # RELATIONSHIP PROTECTION — 2 TESTS
    # ======================================================

    def test_project_owner_cannot_be_deleted(self):

        owner_id = self.manager.pk

        with self.assertRaises(ProtectedError):

            self.manager.delete()

        self.assertTrue(
            User.objects.filter(
                pk=owner_id,
            ).exists()
        )

        self.project.refresh_from_db()

        self.assertEqual(
            self.project.created_by_id,
            owner_id,
        )

    def test_project_deletion_removes_related_records(self):

        project_id = self.project.pk
        external_project_id = self.external_project.pk

        self.assertTrue(
            Assignment.objects.filter(
                project_id=project_id,
            ).exists()
        )

        self.assertTrue(
            Chat.objects.filter(
                project_id=project_id,
            ).exists()
        )

        self.project.delete()

        self.assertFalse(
            Project.objects.filter(
                pk=project_id,
            ).exists()
        )

        self.assertFalse(
            Assignment.objects.filter(
                project_id=project_id,
            ).exists()
        )

        self.assertFalse(
            Chat.objects.filter(
                project_id=project_id,
            ).exists()
        )

        self.assertTrue(
            Project.objects.filter(
                pk=external_project_id,
            ).exists()
        )

        self.assertTrue(
            Assignment.objects.filter(
                project_id=external_project_id,
            ).exists()
        )

        self.assertTrue(
            Chat.objects.filter(
                project_id=external_project_id,
            ).exists()
        )



# ==========================================================
# PROJECT MODEL COVERAGE TESTS
# ==========================================================


class ProjectModelCoverageTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        cls.manager = User.objects.create_user(
            username="project_coverage_manager",
            email="project_coverage_manager@example.com",
            password="SecurePassword123!",
            account_type=User.AccountType.MANAGER,
        )

        cls.other_manager = User.objects.create_user(
            username="project_coverage_other_manager",
            email="project_coverage_other_manager@example.com",
            password="SecurePassword123!",
            account_type=User.AccountType.MANAGER,
        )

        cls.member = User.objects.create_user(
            username="project_coverage_member",
            email="project_coverage_member@example.com",
            password="SecurePassword123!",
            account_type=User.AccountType.MEMBER,
            created_by=cls.manager,
        )

        cls.project = create_project(
            project=Project(
                name="Coverage Project",
                description="Project for model coverage tests.",
                status=Project.Status.PLANNED,
                start_date=date(2026, 12, 1),
                end_date=date(2026, 12, 31),
                estimated_hours=100.0,
            ),
            user=cls.manager,
        )

    # ======================================================
    # FIELD NORMALIZATION
    # ======================================================

    def test_normalize_fields_preserves_non_string_values(self):

        for value in (None, 123):

            with self.subTest(value=value):

                project = Project(
                    name=value,
                    description=value,
                )

                project.normalize_fields()

                self.assertEqual(
                    project.name,
                    value,
                )

                self.assertEqual(
                    project.description,
                    value,
                )

    def test_normalize_fields_strips_whitespace(self):

        project = Project(
            name="  Coverage Project  ",
            description="  Project description  ",
        )

        project.normalize_fields()

        self.assertEqual(
            project.name,
            "Coverage Project",
        )

        self.assertEqual(
            project.description,
            "Project description",
        )

    # ======================================================
    # NUMERIC VALIDATION
    # ======================================================

    def test_finite_number_validator_accepts_finite_values(self):

        for value in (0, 1, 100.5, -1.5):

            with self.subTest(value=value):

                validate_finite_number(value)

    def test_finite_number_validator_rejects_non_finite_values(self):

        for value in (
            float("nan"),
            float("inf"),
            float("-inf"),
        ):

            with self.subTest(value=value):

                with self.assertRaises(
                    ValidationError
                ) as context:

                    validate_finite_number(value)

                self.assertEqual(
                    context.exception.code,
                    "invalid_finite_number",
                )

    # ======================================================
    # DATE VALIDATION
    # ======================================================

    def test_clean_handles_incompatible_date_types(self):

        project = Project(
            name="Invalid Date Types Project",
            start_date=date(2026, 12, 1),
            end_date="invalid-date",
            estimated_hours=10.0,
            created_by=self.manager,
        )

        # Model.clean() delegates invalid field types
        # to Django's field validation.

        project.clean()

        self.assertEqual(
            project.end_date,
            "invalid-date",
        )

        with self.assertRaises(
            ValidationError
        ) as context:

            project.full_clean()

        self.assertIn(
            "end_date",
            context.exception.message_dict,
        )

    # ======================================================
    # PROJECT OWNER VALIDATION
    # ======================================================

    def test_clean_rejects_project_without_owner(self):

        project = Project(
            name="Project Without Owner",
            start_date=date(2026, 12, 1),
            estimated_hours=10.0,
        )

        with self.assertRaises(
            ValidationError
        ) as context:

            project.clean()

        self.assertIn(
            "created_by",
            context.exception.message_dict,
        )

        self.assertIn(
            "The project must have an owner.",
            context.exception.message_dict["created_by"],
        )

    def test_clean_rejects_nonexistent_owner(self):

        nonexistent_id = (
            User.objects.order_by("-pk").first().pk + 1
        )

        project = Project(
            name="Project With Nonexistent Owner",
            start_date=date(2026, 12, 1),
            estimated_hours=10.0,
            created_by_id=nonexistent_id,
        )

        with self.assertRaises(
            ValidationError
        ) as context:

            project.clean()

        self.assertIn(
            "created_by",
            context.exception.message_dict,
        )

        self.assertIn(
            "The project owner does not exist.",
            context.exception.message_dict["created_by"],
        )

    def test_clean_rejects_member_as_project_owner(self):

        project = Project(
            name="Project Owned By Member",
            start_date=date(2026, 12, 1),
            estimated_hours=10.0,
            created_by=self.member,
        )

        with self.assertRaises(
            ValidationError
        ) as context:

            project.clean()

        self.assertIn(
            "created_by",
            context.exception.message_dict,
        )

        self.assertIn(
            "Only managers and superusers "
            "can own projects.",
            context.exception.message_dict["created_by"],
        )

    # ======================================================
    # PROJECT OWNER IMMUTABILITY
    # ======================================================

    def test_clean_rejects_project_owner_modification(self):

        project = Project.objects.get(
            pk=self.project.pk,
        )

        original_owner_id = project.created_by_id

        project.created_by = self.other_manager

        with self.assertRaises(
            ValidationError
        ) as context:

            project.clean()

        self.assertIn(
            "created_by",
            context.exception.message_dict,
        )

        self.assertIn(
            "The project owner cannot be modified.",
            context.exception.message_dict["created_by"],
        )

        project.refresh_from_db()

        self.assertEqual(
            project.created_by_id,
            original_owner_id,
        )

    def test_clean_accepts_unchanged_project_owner(self):

        project = Project.objects.get(
            pk=self.project.pk,
        )

        original_owner_id = project.created_by_id

        project.description = "Updated description."

        project.full_clean()

        self.assertEqual(
            project.created_by_id,
            original_owner_id,
        )

    def test_clean_accepts_unpersisted_project_with_explicit_pk(self):

        nonexistent_pk = (
            Project.objects.order_by("-pk").first().pk + 1
        )

        project = Project(
            pk=nonexistent_pk,
            name="Unpersisted Coverage Project",
            start_date=date(2026, 12, 1),
            estimated_hours=10.0,
            created_by=self.manager,
        )

        self.assertTrue(project._state.adding)

        project.clean()

        self.assertFalse(
            Project.objects.filter(
                pk=nonexistent_pk,
            ).exists()
        )

    # ======================================================
    # STRING REPRESENTATION
    # ======================================================

    def test_string_representation_returns_project_name(self):

        self.assertEqual(
            str(self.project),
            self.project.name,
        )


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ProjectViewsCoverageTests(TestCase):
    # Reuse fixtures and helpers without inheriting existing test methods.
    setUpTestData = classmethod(ProjectTests.setUpTestData.__func__)
    project_data = ProjectTests.project_data
    make_request = ProjectTests.make_request

    def setUp(self):
        self.client.force_login(self.manager)

    def url(self, name, project=None):
        return reverse('projects:' + name, kwargs={'pk': project.pk} if project else None)

    def test_create_success(self):
        response = self.client.post(self.url('create'), self.project_data())
        self.assertRedirects(response, self.url('list'), fetch_redirect_response=False)
        project = Project.objects.get(name='New Project')
        self.assertEqual(project.created_by_id, self.manager.pk)
        self.assertTrue(project.assignments.filter(user=self.manager, role__code=Role.MANAGER_CODE).exists())
        self.assertTrue(project.chats.filter(is_private=False).exists())

    def test_create_conflicts(self):
        for error, message in [(ValidationError({'name': 'Write rejected.'}), 'Write rejected.'), (IntegrityError('private detail'), 'data integrity conflict')]:
            with self.subTest(error=type(error).__name__):
                with patch('projects.views.create_project', side_effect=error):
                    response = self.client.post(self.url('create'), self.project_data())
                self.assertEqual(response.status_code, 200)
                self.assertIn(message, str(response.context['form'].errors))
                self.assertFalse(Project.objects.filter(name='New Project').exists())

    def test_update_success(self):
        response = self.client.post(self.url('update', self.project), self.project_data(name='Changed', created_by=self.external_manager.pk, progress=99))
        self.assertRedirects(response, self.url('list'), fetch_redirect_response=False)
        self.project.refresh_from_db()
        self.assertEqual(self.project.name, 'Changed')
        self.assertEqual(self.project.created_by_id, self.manager.pk)
        self.assertEqual(self.project.progress, 0)

    def test_update_conflicts(self):
        for error, message in [(ValidationError('Write rejected.'), 'Write rejected.'), (IntegrityError('private detail'), 'data integrity conflict')]:
            with self.subTest(error=type(error).__name__):
                with patch.object(Project, 'save', side_effect=error):
                    response = self.client.post(self.url('update', self.project), self.project_data(name='Changed'))
                self.assertEqual(response.status_code, 200)
                self.assertIn(message, str(response.context['form'].errors))
                self.assertEqual(response.context['object'].name, 'Main Project')
                self.project.refresh_from_db()
                self.assertEqual(self.project.name, 'Main Project')

    def test_delete_success(self):
        pk = self.project.pk
        response = self.client.post(self.url('delete', self.project))
        self.assertRedirects(response, self.url('list'), fetch_redirect_response=False)
        self.assertFalse(Project.objects.filter(pk=pk).exists())
        self.assertFalse(Assignment.objects.filter(project_id=pk).exists())
        self.assertFalse(Chat.objects.filter(project_id=pk).exists())
        self.assertTrue(Project.objects.filter(pk=self.external_project.pk).exists())

    def test_delete_conflicts(self):
        for error, message in [(ProtectedError('protected', []), 'protected or restricted'), (RestrictedError('restricted', []), 'protected or restricted'), (ValidationError('Delete rejected.'), 'Delete rejected.'), (IntegrityError('private detail'), 'data integrity conflict')]:
            with self.subTest(error=type(error).__name__):
                with patch.object(Project, 'delete', side_effect=error):
                    response = self.client.post(self.url('delete', self.project))
                self.assertEqual(response.status_code, 200)
                self.assertIn(message, str(response.context['form'].errors))
                self.assertTrue(Project.objects.filter(pk=self.project.pk).exists())

    def test_current_manager_permissions_and_credentials(self):
        mixin = ProjectPersistenceMixin()
        mixin.request = SimpleNamespace(user=self.member)
        with self.assertRaises(PermissionDenied):
            mixin.get_current_manager()
        actor = User.objects.get(pk=self.manager.pk)
        mixin.request.user = actor
        self.assertEqual(mixin.get_current_manager().pk, actor.pk)
        actor.session_version += 1
        with self.assertRaises(PermissionDenied):
            mixin.get_current_manager()

    def test_current_project_scope(self):
        mixin = ProjectPersistenceMixin()
        for lock in (True, False):
            with self.subTest(lock=lock):
                self.assertEqual(mixin.get_current_project(self.manager, self.project.pk, lock=lock).pk, self.project.pk)
                with self.assertRaises(Http404):
                    mixin.get_current_project(self.manager, self.external_project.pk, lock=lock)

    def test_error_mapping_and_rebuild(self):
        class SampleForm(forms.Form):
            name = forms.CharField()
            protected = forms.CharField(disabled=True, required=False)
        mixin = ProjectPersistenceMixin()
        mixin.get_form_kwargs = lambda: {'data': {'name': ''}}
        mixin.get_form_class = lambda: SampleForm
        form = SampleForm(data={'name': ''})
        self.assertFalse(form.is_valid())
        mixin.add_validation_errors(form, ValidationError({'name': 'Name conflict', 'unknown': 'Unknown conflict', 'protected': 'Protected conflict'}))
        refreshed = mixin.rebuild_invalid_form(form)
        self.assertEqual(len(refreshed.errors['name']), 2)
        self.assertIn('Name conflict', refreshed.errors['name'])
        self.assertIn('Unknown conflict', refreshed.non_field_errors())
        self.assertIn('Protected conflict', refreshed.non_field_errors())

    def task(self, **overrides):
        data = dict(project=self.project, title='Dashboard task', created_by=self.manager, assigned_to=self.member, estimated_hours=10, actual_hours=0, status=Task.Status.TODO)
        data.update(overrides)
        task = Task(**data)
        task.full_clean()
        task.save()
        return task

    def dashboard(self, actor=None):
        response = ProjectDashboard.as_view()(self.make_request(actor or self.manager), project_pk=self.project.pk)
        self.assertEqual(response.status_code, 200)
        return response.context_data

    def global_dashboard(self, actor=None, **filters):
        request = RequestFactory().get('/', filters)
        request.user = actor or self.manager
        response = GlobalDashboard.as_view()(request)
        self.assertEqual(response.status_code, 200)
        return response.context_data

    def test_empty_dashboard(self):
        ctx = self.dashboard()
        self.assertEqual(ctx['total_tasks'], 0)
        self.assertEqual(ctx['hours_progress'], 0)
        self.assertEqual(ctx['health'], 'HEALTHY')
        self.assertEqual(ctx['deviation_status'], 'balanced')
        self.assertIsNone(ctx['predicted_date'])
        self.assertEqual(ctx['badges'], {})
        self.assertEqual(ctx['burndown_data'], [])

    def test_dashboard_access_scope(self):
        self.assertEqual(self.dashboard(self.member)['project'].pk, self.project.pk)
        with self.assertRaises(Http404):
            self.dashboard(self.external_member)

    def test_dashboard_overdue_and_prediction(self):
        today = timezone.localdate()
        now = timezone.now()
        Project.objects.filter(pk=self.project.pk).update(start_date=today-timedelta(days=10), end_date=today+timedelta(days=10), progress=50)
        self.task(status=Task.Status.DONE, started_at=now-timedelta(days=2), completed_at=now-timedelta(days=1), actual_hours=2)
        self.task(due_date=today-timedelta(days=1), actual_hours=None)
        ctx = self.dashboard()
        self.assertEqual(ctx['tasks_by_status_data'], [1, 0, 0, 1])
        self.assertEqual(ctx['overdue_tasks'], 1)
        self.assertEqual(ctx['health'], 'CRITICAL')
        self.assertEqual(ctx['deviation_status'], 'behind_hours')
        self.assertEqual(ctx['velocity'], 1)
        self.assertEqual(ctx['predicted_date'], today+timedelta(days=10))
        self.assertEqual(ctx['ranking'][0]['user'].pk, self.member.pk)
        self.assertEqual(len(ctx['badges'][self.member.pk]), 2)
        self.assertEqual(len(ctx['burndown_data']), 21)

    def test_dashboard_over_budget_and_completed(self):
        now = timezone.now()
        self.task(status=Task.Status.DONE, started_at=now-timedelta(hours=2), completed_at=now-timedelta(hours=1), actual_hours=20)
        ctx = self.dashboard()
        self.assertEqual(ctx['health'], 'AT RISK')
        self.assertEqual(ctx['hours_progress'], 200)
        self.assertEqual(ctx['hours_progress_width'], 100)
        self.assertEqual(ctx['deviation_status'], 'over_hours')
        self.assertEqual(ctx['predicted_date'], timezone.localdate())

    def test_dashboard_burndown_sampling(self):
        today = timezone.localdate()
        self.task(actual_hours=3)
        for days, expected in [(0, 1), (500, 366)]:
            with self.subTest(days=days):
                end = today+timedelta(days=days)
                Project.objects.filter(pk=self.project.pk).update(start_date=today, end_date=end)
                ctx = self.dashboard()
                self.assertEqual(len(ctx['burndown_data']), expected)
                self.assertEqual(ctx['burndown_labels'][0], today.strftime('%d %b'))
                self.assertEqual(ctx['burndown_labels'][-1], end.strftime('%d %b'))
                self.assertEqual(ctx['burndown_data'][-1], 7)

    def test_global_dashboard_scope_and_filters(self):
        for actor, expected in [(self.manager, [self.project.pk]), (self.member, [self.project.pk]), (self.admin, [self.project.pk, self.external_project.pk])]:
            with self.subTest(actor=actor):
                ctx = self.global_dashboard(actor)
                self.assertCountEqual([row['project'].pk for row in ctx['portfolio']], expected)
        for filters, count in [({'status': ' PLANNED '}, 1), ({'status': 'invalid'}, 0), ({'role': ' manager '}, 1), ({'role': 'X'*300}, 0), ({'role': self.role.code}, 0)]:
            with self.subTest(filters=filters):
                self.assertEqual(len(self.global_dashboard(**filters)['portfolio']), count)
        self.assertEqual(len(self.global_dashboard(self.member, role=self.role.code)['portfolio']), 1)

    def test_global_dashboard_risk_and_totals(self):
        self.task(due_date=timezone.localdate()-timedelta(days=1), actual_hours=3)
        ctx = self.global_dashboard(self.admin)
        self.assertEqual(ctx['portfolio_alerts'], ['red', 'yellow'])
        self.assertEqual(ctx['total_tasks_global'], 1)
        self.assertEqual(ctx['pending_global'], 1)
        self.assertEqual(ctx['overdue_global'], 1)
        self.assertEqual(ctx['total_estimated_hours'], 10)
        self.assertEqual(ctx['total_actual_hours'], 3)
        Project.objects.filter(pk=self.external_project.pk).update(progress=75)
        ctx = self.global_dashboard(self.admin)
        self.assertEqual(ctx['portfolio_alerts'], ['red', 'green'])


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ProjectAdminCoverageTests(TestCase):
    setUpTestData = classmethod(ProjectTests.setUpTestData.__func__)
    make_request = ProjectTests.make_request
    project_data = ProjectTests.project_data

    def setUp(self):
        self.model_admin = ProjectAdmin(Project, AdminSite())
        self.request = self.make_request(self.admin, method='POST')

    def test_admin_permissions(self):
        for actor in (self.admin, self.manager, self.member, AnonymousUser()):
            with self.subTest(actor=actor):
                request = self.make_request(actor)
                self.assertFalse(self.model_admin.has_add_permission(request))
                self.assertFalse(self.model_admin.has_delete_permission(request))
                self.assertFalse(self.model_admin.has_delete_permission(request, self.project))
                self.assertEqual(self.model_admin.has_change_permission(request, self.project), actor == self.admin)

    def test_save_model_persists_editable_fields_only(self):
        original_owner = self.project.created_by_id
        original_progress = self.project.progress
        form = ProjectForm(instance=self.project, data=self.project_data(
            name='Admin Updated Project', status=Project.Status.ACTIVE,
            estimated_hours=150, actual_hours=12,
            created_by=self.external_manager.pk, progress=99,
        ))
        self.assertTrue(form.is_valid(), form.errors.as_json())
        obj = form.save(commit=False)
        # Even an in-memory change to a protected field must not be persisted.
        obj.progress = 75
        self.model_admin.save_model(self.request, obj, form, change=True)
        obj.refresh_from_db()
        self.assertEqual(obj.name, 'Admin Updated Project')
        self.assertEqual(obj.status, Project.Status.ACTIVE)
        self.assertEqual(obj.estimated_hours, 150)
        self.assertEqual(obj.actual_hours, 12)
        self.assertEqual(obj.created_by_id, original_owner)
        self.assertEqual(obj.progress, original_progress)

    def test_save_model_without_editable_changes_does_not_write(self):
        original_updated_at = self.project.updated_at
        original_progress = self.project.progress
        self.project.progress = 80
        form = SimpleNamespace(changed_data=['progress', 'created_by'])
        with patch.object(self.project, 'save') as save:
            self.model_admin.save_model(self.request, self.project, form, change=True)
            save.assert_not_called()
        self.project.refresh_from_db()
        self.assertEqual(self.project.updated_at, original_updated_at)
        self.assertEqual(self.project.progress, original_progress)

    def test_save_model_revalidates_before_persistence(self):
        original_name = self.project.name
        self.project.name = ''
        form = SimpleNamespace(changed_data=['name'])
        with self.assertRaises(ValidationError):
            self.model_admin.save_model(self.request, self.project, form, change=True)
        self.project.refresh_from_db()
        self.assertEqual(self.project.name, original_name)


# ==========================================================
# PROJECT FORM COVERAGE TESTS
# ==========================================================


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ProjectFormCoverageTests(TestCase):
    setUpTestData = classmethod(ProjectTests.setUpTestData.__func__)
    project_data = ProjectTests.project_data

    def test_creation_rejects_unauthorized_users(self):
        for actor in (None, AnonymousUser(), self.member):
            with self.subTest(actor=actor):
                with self.assertRaisesMessage(PermissionDenied, 'You are not allowed to create projects.'):
                    ProjectForm(data=self.project_data(), user=actor)
        self.assertFalse(Project.objects.filter(name='New Project').exists())

    def test_creation_rejects_unsaved_manager(self):
        manager = User(account_type=User.AccountType.MANAGER, is_active=True)
        self.assertIsNone(manager.pk)
        with self.assertRaisesMessage(PermissionDenied, 'The project owner must be a saved user.'):
            ProjectForm(data=self.project_data(), user=manager)
        self.assertFalse(Project.objects.filter(name='New Project').exists())

    def test_model_validation_error_mapping(self):
        form = ProjectForm(data=self.project_data(), user=self.manager)
        self.assertTrue(form.is_valid(), form.errors.as_json())
        form._update_errors(ValidationError({'name': 'Invalid project name.', 'created_by': 'Invalid owner.'}))
        form._update_errors(ValidationError('General project error.'))
        self.assertIn('Invalid project name.', form.errors['name'])
        self.assertIn('Invalid owner.', form.non_field_errors())
        self.assertIn('General project error.', form.non_field_errors())
        self.assertFalse(form.is_valid())


# ==========================================================
# PROJECT UTILITY COVERAGE TESTS
# ==========================================================

from projects.utils import update_project_progress


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class ProjectUtilsCoverageTests(TestCase):
    setUpTestData = classmethod(ProjectTests.setUpTestData.__func__)

    def test_progress_rejects_unsaved_project(self):
        for project in (Project(), Project(pk=self.project.pk)):
            with self.subTest(pk=project.pk):
                self.assertTrue(project._state.adding)
                with self.assertRaisesMessage(
                    ValidationError, "Project progress requires a saved project."
                ):
                    update_project_progress(project)

    def test_progress_rejects_deleted_project(self):
        stale_project = Project.objects.get(pk=self.project.pk)
        self.project.delete()
        self.assertFalse(stale_project._state.adding)
        self.assertFalse(Project.objects.filter(pk=stale_project.pk).exists())

        with self.assertRaisesMessage(
            ValidationError, "The project does not exist."
        ):
            update_project_progress(stale_project)