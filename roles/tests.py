from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.http import Http404
from django.test import TestCase, RequestFactory, override_settings
from django.utils import timezone
from unittest.mock import patch
from types import SimpleNamespace
from django import forms
from django.urls import reverse
from django.db.models.deletion import RestrictedError
from roles.views import RolePersistenceMixin
from users.models import User
from django.contrib.admin import AdminSite
from roles.admin import RoleAdmin
from roles.models import Role
from roles.forms import RoleForm
from django.test import SimpleTestCase
from roles.views import (
    RoleList,
    RoleCreate,
    RoleUpdate,
    RoleDelete,
)

from projects.models import Project
from projects.services import create_project

from assignments.services import create_assignment


@override_settings(
    PASSWORD_HASHERS=[
        "django.contrib.auth.hashers.MD5PasswordHasher",
    ]
)
class RoleTests(TestCase):

    # ======================================================
    # TEST DATA
    # ======================================================

    @classmethod
    def setUpTestData(cls):

        cls.admin = User.objects.create_superuser(
            username="roles_admin",
            email="roles_admin@example.com",
            password="RoleTestPassword123!",
            account_type=User.AccountType.MANAGER,
        )

        cls.manager = User.objects.create_user(
            username="roles_manager",
            email="roles_manager@example.com",
            password="RoleTestPassword123!",
            account_type=User.AccountType.MANAGER,
        )

        cls.member = User.objects.create_user(
            username="roles_member",
            email="roles_member@example.com",
            password="RoleTestPassword123!",
            account_type=User.AccountType.MEMBER,
            created_by=cls.manager,
        )

        cls.manager_role = Role.objects.get(
            code=Role.MANAGER_CODE,
        )

        cls.role = Role.objects.create(
            code="ROLE_DEVELOPER",
            name="Role Developer",
            description="Development role",
            is_active=True,
        )

        cls.inactive_role = Role.objects.create(
            code="ROLE_INACTIVE",
            name="Inactive Role",
            is_active=False,
        )

    # ======================================================
    # TEST HELPERS
    # ======================================================

    def role_data(self, **overrides):

        data = {
            "code": "ROLE_TESTER",
            "name": "Role Tester",
            "description": "Testing role",
            "is_active": True,
        }

        data.update(overrides)

        return data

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

    def assert_database_rejects_update(self, role, **fields):

        with self.assertRaises(IntegrityError):

            with transaction.atomic():

                Role.objects.filter(
                    pk=role.pk,
                ).update(**fields)

    # ======================================================
    # MODEL AND NORMALIZATION — 6 TESTS
    # ======================================================

    def test_valid_role_model(self):

        role = Role(
            **self.role_data()
        )

        role.full_clean()

    def test_role_code_is_normalized(self):

        role = Role(
            **self.role_data(
                code="  role_tester  ",
            )
        )

        role.full_clean()

        self.assertEqual(
            role.code,
            "ROLE_TESTER",
        )

    def test_role_name_is_normalized(self):

        role = Role(
            **self.role_data(
                name="  Role Tester  ",
            )
        )

        role.full_clean()

        self.assertEqual(
            role.name,
            "Role Tester",
        )

    def test_empty_role_code_is_rejected(self):

        for value in ("", "   "):

            with self.subTest(value=value):

                role = Role(
                    **self.role_data(code=value)
                )

                with self.assertRaises(ValidationError):

                    role.full_clean()

    def test_empty_role_name_is_rejected(self):

        for value in ("", "   "):

            with self.subTest(value=value):

                role = Role(
                    **self.role_data(name=value)
                )

                with self.assertRaises(ValidationError):

                    role.full_clean()

    def test_duplicate_role_code_is_rejected(self):

        for value in (
            self.role.code,
            self.role.code.lower(),
        ):

            with self.subTest(value=value):

                role = Role(
                    **self.role_data(code=value)
                )

                with self.assertRaises(ValidationError):

                    role.full_clean()

    # ======================================================
    # SYSTEM ROLE PROTECTION — 5 TESTS
    # ======================================================

    def test_manager_role_exists_once(self):

        self.assertEqual(
            Role.objects.filter(
                code__iexact=Role.MANAGER_CODE,
            ).count(),
            1,
        )

        self.assertTrue(
            self.manager_role.is_active
        )

    def test_manager_role_is_reserved(self):

        self.assertTrue(
            self.manager_role.is_reserved
        )

        self.assertFalse(
            self.role.is_reserved
        )

    def test_manager_role_cannot_be_deactivated(self):

        self.manager_role.is_active = False

        with self.assertRaises(ValidationError):

            self.manager_role.full_clean()

    def test_manager_role_cannot_be_modified(self):

        self.manager_role.name = "Modified Manager"

        with self.assertRaises(ValidationError):

            self.manager_role.full_clean()

    def test_manager_role_cannot_be_deleted(self):

        with self.assertRaises(ValidationError):

            self.manager_role.delete()

        self.assertTrue(
            Role.objects.filter(
                code=Role.MANAGER_CODE,
            ).exists()
        )

    # ======================================================
    # DATABASE CONSTRAINTS — 6 TESTS
    # ======================================================

    def test_database_rejects_empty_role_code(self):

        self.assert_database_rejects_update(
            self.role,
            code="",
        )

    def test_database_rejects_empty_role_name(self):

        self.assert_database_rejects_update(
            self.role,
            name="",
        )

    def test_database_rejects_non_normalized_code(self):

        for value in (
            "role_developer",
            " ROLE_DEVELOPER ",
        ):

            with self.subTest(value=value):

                self.assert_database_rejects_update(
                    self.role,
                    code=value,
                )

    def test_database_rejects_non_normalized_name(self):

        self.assert_database_rejects_update(
            self.role,
            name=" Role Developer ",
        )

    def test_database_rejects_duplicate_role_code(self):

        self.assert_database_rejects_update(
            self.inactive_role,
            code=self.role.code,
        )

    def test_database_rejects_inactive_manager_role(self):

        self.assert_database_rejects_update(
            self.manager_role,
            is_active=False,
        )

    # ======================================================
    # ROLE FORM — 6 TESTS
    # ======================================================

    def test_role_form_creates_role(self):

        form = RoleForm(
            data=self.role_data(),
        )

        self.assert_valid_form(form)

        role = form.save()

        self.assertTrue(
            Role.objects.filter(
                pk=role.pk,
                code="ROLE_TESTER",
            ).exists()
        )

    def test_role_form_normalizes_fields(self):

        form = RoleForm(
            data=self.role_data(
                code="  role_tester  ",
                name="  Role Tester  ",
                description="  Testing role  ",
            ),
        )

        self.assert_valid_form(form)

        role = form.save()

        self.assertEqual(
            role.code,
            "ROLE_TESTER",
        )

        self.assertEqual(
            role.name,
            "Role Tester",
        )

        self.assertEqual(
            role.description,
            "Testing role",
        )

    def test_role_form_rejects_reserved_code(self):

        for value in (
            "MANAGER",
            "manager",
            " Manager ",
        ):

            with self.subTest(value=value):

                form = RoleForm(
                    data=self.role_data(
                        code=value,
                    ),
                )

                self.assertFalse(form.is_valid())

                self.assertIn(
                    "code",
                    form.errors,
                )

    def test_role_form_rejects_duplicate_code(self):

        form = RoleForm(
            data=self.role_data(
                code=self.role.code.lower(),
            ),
        )

        self.assertFalse(form.is_valid())

    def test_role_form_updates_ordinary_role(self):

        form = RoleForm(
            instance=self.role,
            data=self.role_data(
                code=self.role.code,
                name="Senior Developer",
                is_active=False,
            ),
        )

        self.assert_valid_form(form)

        form.save()

        self.role.refresh_from_db()

        self.assertEqual(
            self.role.name,
            "Senior Developer",
        )

        self.assertFalse(
            self.role.is_active
        )

    def test_role_form_rejects_manager_modification(self):

        form = RoleForm(
            instance=self.manager_role,
            data=self.role_data(
                code="MANAGER",
                name="Modified Manager",
            ),
        )

        self.assertFalse(form.is_valid())

    # ======================================================
    # VIEW AUTHORIZATION — 6 TESTS
    # ======================================================

    def test_active_member_can_access_role_list(self):

        response = RoleList.as_view()(
            self.make_request(self.member),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

    def test_anonymous_user_cannot_access_role_list(self):

        response = RoleList.as_view()(
            self.make_request(AnonymousUser()),
        )

        self.assertEqual(
            response.status_code,
            302,
        )

    def test_non_superusers_cannot_create_roles(self):

        for actor in (
            self.manager,
            self.member,
        ):

            for method in ("GET", "POST"):

                with self.subTest(
                    actor=actor,
                    method=method,
                ):

                    with self.assertRaises(PermissionDenied):

                        RoleCreate.as_view()(
                            self.make_request(
                                actor,
                                method=method,
                                data=self.role_data(),
                            ),
                        )

        self.assertFalse(
            Role.objects.filter(
                code="ROLE_TESTER",
            ).exists()
        )

    def test_non_superusers_cannot_update_or_delete_roles(self):

        for actor in (
            self.manager,
            self.member,
        ):

            for view_class in (
                RoleUpdate,
                RoleDelete,
            ):

                for method in ("GET", "POST"):

                    with self.subTest(
                        actor=actor,
                        view=view_class.__name__,
                        method=method,
                    ):

                        with self.assertRaises(PermissionDenied):

                            view_class.as_view()(
                                self.make_request(
                                    actor,
                                    method=method,
                                    data=self.role_data(),
                                ),
                                pk=self.role.pk,
                            )

        self.role.refresh_from_db()

        self.assertEqual(
            self.role.name,
            "Role Developer",
        )

    def test_superuser_can_access_role_crud(self):

        response = RoleCreate.as_view()(
            self.make_request(self.admin),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        for view_class in (
            RoleUpdate,
            RoleDelete,
        ):

            with self.subTest(
                view=view_class.__name__,
            ):

                response = view_class.as_view()(
                    self.make_request(self.admin),
                    pk=self.role.pk,
                )

                self.assertEqual(
                    response.status_code,
                    200,
                )

    def test_superuser_cannot_update_or_delete_manager_role(self):

        for view_class in (
            RoleUpdate,
            RoleDelete,
        ):

            for method in ("GET", "POST"):

                with self.subTest(
                    view=view_class.__name__,
                    method=method,
                ):

                    with self.assertRaises(Http404):

                        view_class.as_view()(
                            self.make_request(
                                self.admin,
                                method=method,
                                data=self.role_data(),
                            ),
                            pk=self.manager_role.pk,
                        )

        self.assertTrue(
            Role.objects.filter(
                pk=self.manager_role.pk,
                code=Role.MANAGER_CODE,
                is_active=True,
            ).exists()
        )

    # ======================================================
    # ASSIGNMENT PROTECTION — 1 TEST
    # ======================================================

    def test_assigned_role_cannot_be_deleted(self):

        project = create_project(
            project=Project(
                name="Role Protection Project",
                description="Role deletion protection",
                start_date=timezone.localdate(),
                estimated_hours=100,
            ),
            user=self.manager,
        )

        assignment = create_assignment(
            user=self.member,
            project=project,
            role=self.role,
        )

        with self.assertRaises(ProtectedError):

            self.role.delete()

        self.assertTrue(
            Role.objects.filter(
                pk=self.role.pk,
            ).exists()
        )

        assignment.refresh_from_db()

        self.assertEqual(
            assignment.role_id,
            self.role.pk,
        )


# ==========================================================
# ROLE MODEL COVERAGE TESTS
# ==========================================================


class RoleModelCoverageTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        cls.manager_role = Role.objects.get(
            code=Role.MANAGER_CODE,
        )

        cls.regular_role = Role.objects.create(
            code="COVERAGE_DEVELOPER",
            name="Coverage Developer",
            description="Role for model coverage tests.",
            is_active=True,
        )

    # ======================================================
    # FIELD NORMALIZATION
    # ======================================================

    def test_normalize_fields_preserves_non_string_values(self):

        for value in (None, 123):

            with self.subTest(value=value):

                role = Role(
                    code=value,
                    name=value,
                    description=value,
                )

                role.normalize_fields()

                self.assertEqual(role.code, value)

                self.assertEqual(role.name, value)

                self.assertEqual(role.description, value)

                self.assertFalse(role.is_reserved)

    def test_normalize_fields_normalizes_string_values(self):

        role = Role(
            code="  coverage_test  ",
            name="  Coverage Test  ",
            description="  Test description  ",
        )

        role.normalize_fields()

        self.assertEqual(
            role.code,
            "COVERAGE_TEST",
        )

        self.assertEqual(
            role.name,
            "Coverage Test",
        )

        self.assertEqual(
            role.description,
            "Test description",
        )

    # ======================================================
    # MODEL VALIDATION
    # ======================================================

    def test_clean_accepts_unpersisted_role_with_explicit_pk(self):

        nonexistent_pk = (
            Role.objects.order_by("-pk").first().pk + 1
        )

        role = Role(
            pk=nonexistent_pk,
            code="COVERAGE_NEW_ROLE",
            name="Coverage New Role",
            description="Unpersisted role.",
            is_active=True,
        )

        self.assertTrue(role._state.adding)

        role.clean()

        self.assertFalse(
            Role.objects.filter(
                pk=nonexistent_pk,
            ).exists()
        )

    def test_clean_accepts_unchanged_manager_role(self):

        role = Role.objects.get(
            pk=self.manager_role.pk,
        )

        original_state = (
            role.code,
            role.name,
            role.description,
            role.is_active,
        )

        role.clean()

        self.assertEqual(
            (
                role.code,
                role.name,
                role.description,
                role.is_active,
            ),
            original_state,
        )

        self.assertTrue(role.is_reserved)

        self.assertTrue(role.is_active)

    def test_manager_role_can_be_saved_without_modifications(self):

        role = Role.objects.get(
            pk=self.manager_role.pk,
        )

        original_state = (
            role.code,
            role.name,
            role.description,
            role.is_active,
        )

        role.save()

        role.refresh_from_db()

        self.assertEqual(
            (
                role.code,
                role.name,
                role.description,
                role.is_active,
            ),
            original_state,
        )

    # ======================================================
    # RESERVED ROLE PROTECTION
    # ======================================================

    def test_regular_role_cannot_be_converted_to_manager(self):

        role = Role.objects.get(
            pk=self.regular_role.pk,
        )

        original_code = role.code

        role.code = "  manager  "

        with self.assertRaises(ValidationError) as context:

            role.clean()

        self.assertIn(
            "code",
            context.exception.message_dict,
        )

        self.assertIn(
            "MANAGER is a reserved system role.",
            context.exception.message_dict["code"],
        )

        persisted = Role.objects.get(pk=role.pk)

        self.assertEqual(
            persisted.code,
            original_code,
        )

        self.assertFalse(persisted.is_reserved)

    def test_reserved_role_conversion_is_rejected_on_save(self):

        role = Role.objects.get(
            pk=self.regular_role.pk,
        )

        original_code = role.code

        role.code = Role.MANAGER_CODE

        with self.assertRaises(ValidationError) as context:

            role.save()

        self.assertIn(
            "code",
            context.exception.message_dict,
        )

        self.assertIn(
            "MANAGER is a reserved system role.",
            context.exception.message_dict["code"],
        )

        role.refresh_from_db()

        self.assertEqual(
            role.code,
            original_code,
        )

        self.assertEqual(
            Role.objects.filter(
                code=Role.MANAGER_CODE,
            ).count(),
            1,
        )

    # ======================================================
    # STRING REPRESENTATION
    # ======================================================

    def test_string_representation_returns_role_name(self):

        self.assertEqual(
            str(self.regular_role),
            self.regular_role.name,
        )

        self.assertEqual(
            str(self.manager_role),
            self.manager_role.name,
        )


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class RoleViewsCoverageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(username='view_role_admin', email='view_role_admin@example.com', password='RoleTestPassword123!', account_type=User.AccountType.MANAGER)
        cls.manager = User.objects.create_user(username='view_role_manager', email='view_role_manager@example.com', password='RoleTestPassword123!', account_type=User.AccountType.MANAGER)
        cls.member = User.objects.create_user(username='view_role_member', email='view_role_member@example.com', password='RoleTestPassword123!', account_type=User.AccountType.MEMBER, created_by=cls.manager)
        cls.role = Role.objects.create(code='VIEW_DEVELOPER', name='View Developer', is_active=True)

    def setUp(self):
        self.client.force_login(self.admin)

    def data(self, **kwargs):
        return dict(code='VIEW_TESTER', name='View Tester', description='Testing', is_active=True) | kwargs

    def url(self, action):
        return reverse('roles:' + action, kwargs={'pk': self.role.pk} if action in ('update', 'delete') else None)

    def test_create_success(self):
        response = self.client.post(self.url('create'), self.data())
        self.assertRedirects(response, self.url('list'), fetch_redirect_response=False)
        self.assertTrue(Role.objects.filter(code='VIEW_TESTER').exists())

    def test_update_success(self):
        response = self.client.post(self.url('update'), self.data(code=self.role.code, name='Updated', is_active=False))
        self.assertRedirects(response, self.url('list'), fetch_redirect_response=False)
        self.role.refresh_from_db()
        self.assertEqual(self.role.name, 'Updated')
        self.assertFalse(self.role.is_active)

    def test_delete_success(self):
        response = self.client.post(self.url('delete'))
        self.assertRedirects(response, self.url('list'), fetch_redirect_response=False)
        self.assertFalse(Role.objects.filter(pk=self.role.pk).exists())

    def test_delete_assigned_role(self):
        project = create_project(project=Project(name='View Role Project', start_date=timezone.localdate(), estimated_hours=10), user=self.manager)
        create_assignment(user=self.member, project=project, role=self.role)
        response = self.client.get(self.url('delete'))
        self.assertEqual(response.context['assignments_count'], 1)
        self.assertFalse(response.context['can_delete_role'])
        response = self.client.post(self.url('delete'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('assigned to one or more', str(response.context['form'].non_field_errors()))
        self.assertTrue(Role.objects.filter(pk=self.role.pk).exists())

    def test_delete_unassigned_context(self):
        response = self.client.get(self.url('delete'))
        self.assertEqual(response.context['assignments_count'], 0)
        self.assertTrue(response.context['can_delete_role'])

    def test_create_persistence_errors(self):
        for error in (ValidationError({'name': 'Invalid name at persistence.'}), IntegrityError('private database details')):
            with self.subTest(error=type(error).__name__):
                with patch.object(Role, 'save', side_effect=error):
                    response = self.client.post(self.url('create'), self.data())
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['form'].errors)
                self.assertNotIn('private database details', str(response.context['form'].errors))
                self.assertFalse(Role.objects.filter(code='VIEW_TESTER').exists())

    def test_update_persistence_errors(self):
        for error in (ValidationError({'name': 'Invalid update.'}), IntegrityError('private database details')):
            with self.subTest(error=type(error).__name__):
                with patch.object(Role, 'save', side_effect=error):
                    response = self.client.post(self.url('update'), self.data(code=self.role.code, name='Changed'))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['form'].errors)
                self.assertEqual(response.context['object'].name, 'View Developer')
                self.role.refresh_from_db()
                self.assertEqual(self.role.name, 'View Developer')

    def test_delete_persistence_errors(self):
        for error in (ProtectedError('protected', []), RestrictedError('restricted', []), ValidationError('Invalid deletion.'), IntegrityError('private database details')):
            with self.subTest(error=type(error).__name__):
                with patch.object(Role, 'delete', side_effect=error):
                    response = self.client.post(self.url('delete'))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['form'].non_field_errors())
                self.assertTrue(Role.objects.filter(pk=self.role.pk).exists())

    def test_create_rolls_back_after_insert(self):
        with patch.object(RoleCreate, 'get_success_url', side_effect=IntegrityError('late conflict')):
            response = self.client.post(self.url('create'), self.data())
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Role.objects.filter(code='VIEW_TESTER').exists())

    def test_update_rolls_back_after_save(self):
        with patch.object(RoleUpdate, 'get_success_url', side_effect=IntegrityError('late conflict')):
            response = self.client.post(self.url('update'), self.data(code=self.role.code, name='Changed'))
        self.assertEqual(response.status_code, 200)
        self.role.refresh_from_db()
        self.assertEqual(self.role.name, 'View Developer')

    def test_current_superuser_rejects_regular_manager(self):
        view = RolePersistenceMixin()
        view.request = SimpleNamespace(user=self.manager)
        with self.assertRaises(PermissionDenied):
            view.validate_superuser()

    def test_current_superuser_rejects_stale_credentials(self):
        actor = User.objects.get(pk=self.admin.pk)
        current = User.objects.get(pk=self.admin.pk)
        current.set_password('ChangedRolePassword456!')
        current.save(update_fields=['password'])
        view = RolePersistenceMixin()
        view.request = SimpleNamespace(user=actor)
        with self.assertRaises(PermissionDenied):
            view.validate_superuser()

    def test_validation_error_mapping_and_rebuild(self):
        class SampleForm(forms.Form):
            name = forms.CharField()
            disabled_field = forms.CharField(required=False, disabled=True)
        view = RolePersistenceMixin()
        form = SampleForm(data={'name': 'Valid'})
        self.assertTrue(form.is_valid())
        view.add_validation_errors(form, ValidationError({'name': 'Name error', 'disabled_field': 'Disabled error', 'unknown': 'Unknown error'}))
        view.add_validation_errors(form, ValidationError('General error'))
        view.get_form = lambda: SampleForm(data={'name': 'Valid'})
        rebuilt = view.rebuild_invalid_form(form)
        self.assertIn('Name error', rebuilt.errors['name'])
        for message in ('Disabled error', 'Unknown error', 'General error'):
            self.assertIn(message, rebuilt.non_field_errors())

    def test_rebuild_preserves_existing_error_without_duplication(self):
        form = RoleForm(data=self.data())
        self.assertTrue(form.is_valid())
        form.add_error('name', 'Existing error')
        view = RolePersistenceMixin()
        view.get_form = lambda: form
        rebuilt = view.rebuild_invalid_form(form)
        self.assertEqual(list(rebuilt.errors['name']), ['Existing error'])


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class RoleAdminCoverageTests(TestCase):

    setUpTestData = classmethod(RoleTests.setUpTestData.__func__)
    make_request = RoleTests.make_request

    def setUp(self):
        self.role_admin = RoleAdmin(Role, AdminSite())
        self.request = self.make_request(self.admin)

    def test_system_role_display(self):
        self.assertTrue(self.role_admin.is_system_role(self.manager_role))
        self.assertFalse(self.role_admin.is_system_role(self.role))
        self.assertFalse(self.role_admin.is_system_role(self.inactive_role))

    def test_non_superusers_cannot_change_or_delete_roles(self):
        for actor in (self.manager, self.member, AnonymousUser()):
            request = self.make_request(actor)
            for obj in (None, self.role, self.manager_role):
                with self.subTest(actor=actor, obj=obj):
                    self.assertFalse(self.role_admin.has_change_permission(request, obj))
                    self.assertFalse(self.role_admin.has_delete_permission(request, obj))

    def test_superuser_change_permissions(self):
        self.assertTrue(self.role_admin.has_change_permission(self.request))
        self.assertTrue(self.role_admin.has_change_permission(self.request, self.role))
        self.assertTrue(self.role_admin.has_change_permission(self.request, self.inactive_role))
        self.assertFalse(self.role_admin.has_change_permission(self.request, self.manager_role))

    def test_superuser_delete_permissions(self):
        self.assertTrue(self.role_admin.has_delete_permission(self.request))
        self.assertTrue(self.role_admin.has_delete_permission(self.request, self.role))
        self.assertTrue(self.role_admin.has_delete_permission(self.request, self.inactive_role))
        self.assertFalse(self.role_admin.has_delete_permission(self.request, self.manager_role))

        project = create_project(
            project=Project(
                name="Admin Role Protection Project",
                start_date=timezone.localdate(),
                estimated_hours=10,
            ),
            user=self.manager,
        )
        assignment = create_assignment(
            user=self.member, project=project, role=self.role,
        )
        self.assertFalse(self.role_admin.has_delete_permission(self.request, self.role))
        self.assertTrue(self.role_admin.has_change_permission(self.request, self.role))
        self.assertTrue(Role.objects.filter(pk=self.role.pk).exists())
        self.assertEqual(assignment.role_id, self.role.pk)


# ==========================================================
# ROLE FORM COVERAGE TESTS
# ==========================================================

class RoleFormCoverageTests(SimpleTestCase):

    def test_clean_code_rejects_empty_code(self):
        for value in ("", "   "):
            with self.subTest(value=value):
                form = RoleForm()
                form.cleaned_data = {"code": value}
                with self.assertRaises(ValidationError) as caught:
                    form.clean_code()
                self.assertEqual(caught.exception.code, "empty_role_code")

    def test_clean_code_rejects_excessive_normalized_length(self):
        maximum = Role._meta.get_field("code").max_length
        form = RoleForm()
        form.cleaned_data = {"code": "a" * (maximum + 1)}
        with self.assertRaises(ValidationError) as caught:
            form.clean_code()
        self.assertEqual(caught.exception.code, "invalid_role_code_length")
        form.cleaned_data = {"code": "a" * maximum}
        self.assertEqual(form.clean_code(), "A" * maximum)

    def test_clean_name_rejects_empty_name(self):
        for value in ("", "   "):
            with self.subTest(value=value):
                form = RoleForm()
                form.cleaned_data = {"name": value}
                with self.assertRaises(ValidationError) as caught:
                    form.clean_name()
                self.assertEqual(caught.exception.code, "empty_role_name")


# ==========================================================
# ROLE SIGNAL COVERAGE TESTS
# ==========================================================

class RoleSignalCoverageTests(TestCase):

    def test_signal_respects_database_router(self):
        from roles.signals import create_default_roles

        before = list(Role.objects.order_by('pk').values())
        with patch('roles.signals.router.allow_migrate_model', return_value=False) as allowed:
            with patch.object(Role.objects, 'using') as using:
                create_default_roles(sender=SimpleNamespace(label='roles'), using='default')
                allowed.assert_called_once_with('default', Role)
                using.assert_not_called()
        self.assertEqual(list(Role.objects.order_by('pk').values()), before)

    def test_signal_rejects_inconsistent_system_role(self):
        from django.core.exceptions import ImproperlyConfigured
        from roles.signals import create_default_roles

        before = list(Role.objects.order_by('pk').values())
        for code, active in (('INVALID', True), (Role.MANAGER_CODE, False)):
            with self.subTest(code=code, active=active):
                invalid_role = SimpleNamespace(code=code, is_active=active)
                with patch.object(Role.objects, 'using') as using:
                    using.return_value.get_or_create.return_value = (invalid_role, False)
                    with self.assertRaisesMessage(ImproperlyConfigured, "The MANAGER system role is inconsistent in database 'default'."):
                        create_default_roles(sender=SimpleNamespace(label='roles'), using='default')
                    using.assert_called_once_with('default')
                    using.return_value.get_or_create.assert_called_once_with(
                        code=Role.MANAGER_CODE,
                        defaults={'name': 'Manager', 'description': 'Project Manager', 'is_active': True},
                    )
        self.assertEqual(list(Role.objects.order_by('pk').values()), before)
