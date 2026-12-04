from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.http import Http404
from django.test import TestCase, RequestFactory, override_settings
from django.utils import timezone
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch
from django.db.models.deletion import RestrictedError
from assignments.views import AssignmentPersistenceMixin

from users.models import User
from users.services import change_user_status
from roles.models import Role
from projects.models import Project
from projects.services import create_project
from tasks.models import Task
from tasks.services import persist_task

from .models import Assignment
from .forms import AssignmentForm
from .services import create_assignment, update_assignment_role
from .views import AssignmentList, AssignmentCreate, AssignmentUpdate, AssignmentDelete
from django.contrib.admin import AdminSite
from assignments.admin import AssignmentAdmin


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AssignmentTests(TestCase):

    # ======================================================
    # TEST DATA
    # ======================================================

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            username="assignment_admin", email="assignment_admin@example.com",
            password="AssignmentTestPassword123!", account_type=User.AccountType.MANAGER,
        )
        for name in ("manager", "external_manager"):
            setattr(cls, name, User.objects.create_user(
                username=name, email=f"{name}@example.com",
                password="AssignmentTestPassword123!", account_type=User.AccountType.MANAGER,
            ))
        for name, owner in (("member", cls.manager), ("available_member", cls.manager),
                            ("external_member", cls.external_manager), ("inactive_member", cls.manager)):
            setattr(cls, name, User.objects.create_user(
                username=name, email=f"{name}@example.com", password="AssignmentTestPassword123!",
                account_type=User.AccountType.MEMBER, created_by=owner,
            ))
        cls.inactive_member = change_user_status(
            actor=cls.manager,
            user_id=cls.inactive_member.pk,
            is_active=False,
        )
        cls.role = Role.objects.create(code="ASSIGNMENT_DEV", name="Assignment Developer", is_active=True)
        cls.other_role = Role.objects.create(code="ASSIGNMENT_QA", name="Assignment QA", is_active=True)
        cls.inactive_role = Role.objects.create(code="ASSIGNMENT_OLD", name="Assignment Old", is_active=False)
        for name, owner in (("project", cls.manager), ("external_project", cls.external_manager)):
            setattr(cls, name, create_project(
                project=Project(name=name, start_date=timezone.localdate(), estimated_hours=100), user=owner,
            ))
        cls.owner_assignment = Assignment.objects.get(user=cls.manager, project=cls.project)
        cls.manager_role = cls.owner_assignment.role
        cls.assignment = create_assignment(user=cls.member, project=cls.project, role=cls.role)
        cls.external_assignment = create_assignment(user=cls.external_member, project=cls.external_project, role=cls.role)

    # ======================================================
    # TEST HELPERS
    # ======================================================

    def make_assignment(self, **overrides):
        data = dict(user=self.available_member, project=self.project, role=self.role)
        data.update(overrides)
        return Assignment(**data)

    def form_data(self, **overrides):
        data = dict(user=self.available_member.pk, project=self.project.pk, role=self.role.pk)
        data.update(overrides)
        return data

    def request(self, actor, method="GET", data=None):
        factory = RequestFactory()
        request = factory.post("/", data=data or {}) if method == "POST" else factory.get("/", data=data or {})
        request.user = actor
        return request

    def make_task(self):
        return persist_task(Task(title="Assignment protection task", project=self.project,
                                 created_by=self.manager, assigned_to=self.member, estimated_hours=10))

    def assert_model_error(self, assignment, field):
        with self.assertRaises(ValidationError) as error:
            assignment.full_clean()
        self.assertIn(field, error.exception.message_dict)

    # ======================================================
    # MODEL VALIDATION
    # ======================================================

    def test_valid_assignment(self):
        self.make_assignment().full_clean()

    def test_missing_related_objects(self):
        for field in ("user", "role", "project"):
            with self.subTest(field=field):
                self.assert_model_error(self.make_assignment(**{field: None}), field)

    def test_duplicate_assignment_validation(self):
        with self.assertRaises(ValidationError):
            self.make_assignment(user=self.member).full_clean()

    def test_duplicate_assignment_database_constraint(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_assignment(user=self.member).save(force_insert=True)

    def test_user_and_project_are_immutable(self):
        for field, value in (("user", self.available_member), ("project", self.external_project)):
            with self.subTest(field=field):
                assignment = Assignment.objects.get(pk=self.assignment.pk)
                setattr(assignment, field, value)
                self.assert_model_error(assignment, field)

    def test_owner_requires_manager_role(self):
        self.assert_model_error(self.make_assignment(user=self.manager), "role")

    def test_manager_role_reserved_for_owner(self):
        self.assert_model_error(self.make_assignment(role=self.manager_role), "role")

    def test_manager_assignment_role_immutable(self):
        self.owner_assignment.role = self.other_role
        self.assert_model_error(self.owner_assignment, "role")

    def test_manager_and_superuser_cannot_be_ordinary_members(self):
        for user in (self.external_manager, self.admin):
            with self.subTest(user=user):
                self.assert_model_error(self.make_assignment(user=user), "user")

    def test_staff_cannot_be_ordinary_member(self):
        User.objects.filter(pk=self.available_member.pk).update(is_staff=True)
        self.assert_model_error(self.make_assignment(), "user")

    def test_inactive_user_cannot_be_newly_assigned(self):
        self.assert_model_error(self.make_assignment(user=self.inactive_member), "user")

    def test_inactive_role_cannot_be_newly_assigned(self):
        self.assert_model_error(self.make_assignment(role=self.inactive_role), "role")

    def test_role_cannot_change_to_inactive(self):
        self.assignment.role = self.inactive_role
        self.assert_model_error(self.assignment, "role")

    def test_existing_inactive_role_can_be_retained(self):
        Role.objects.filter(pk=self.role.pk).update(is_active=False)
        self.assignment.full_clean()

    def test_existing_inactive_user_can_be_retained(self):
        self.member = change_user_status(
            actor=self.manager,
            user_id=self.member.pk,
            is_active=False,
        )
        self.assignment.full_clean()

    # ======================================================
    # DELETION AND RELATIONSHIPS
    # ======================================================

    def test_owner_assignment_cannot_be_deleted(self):
        with self.assertRaises(ValidationError):
            self.owner_assignment.delete()
        self.assertTrue(Assignment.objects.filter(pk=self.owner_assignment.pk).exists())

    def test_assignment_with_tasks_cannot_be_deleted(self):
        task = self.make_task()
        with self.assertRaises(ValidationError):
            self.assignment.delete()
        self.assertTrue(Assignment.objects.filter(pk=self.assignment.pk).exists())
        self.assertTrue(Task.objects.filter(pk=task.pk).exists())

    def test_assignment_without_tasks_can_be_deleted(self):
        pk = self.assignment.pk
        self.assignment.delete()
        self.assertFalse(Assignment.objects.filter(pk=pk).exists())

    def test_assigned_role_is_protected(self):
        with self.assertRaises(ProtectedError):
            self.role.delete()

    def test_project_deletion_cascades_assignments(self):
        pk = self.project.pk
        self.project.delete()
        self.assertFalse(Assignment.objects.filter(project_id=pk).exists())
        self.assertTrue(Assignment.objects.filter(pk=self.external_assignment.pk).exists())

    def test_member_deletion_cascades_assignments(self):
        pk = self.assignment.pk
        self.member.delete()
        self.assertFalse(Assignment.objects.filter(pk=pk).exists())

    # ======================================================
    # SERVICES
    # ======================================================

    def test_create_assignment_persists(self):
        assignment = create_assignment(user=self.available_member, project=self.project, role=self.role)
        self.assertTrue(Assignment.objects.filter(pk=assignment.pk, user=self.available_member).exists())

    def test_create_assignment_rejects_invalid_data(self):
        count = Assignment.objects.count()
        for user, role in ((self.member, self.role), (self.inactive_member, self.role),
                           (self.available_member, self.inactive_role), (self.available_member, self.manager_role)):
            with self.subTest(user=user, role=role):
                with self.assertRaises(ValidationError):
                    create_assignment(user=user, project=self.project, role=role)
        self.assertEqual(Assignment.objects.count(), count)

    def test_update_role_preserves_relationships(self):
        self.assignment.user = self.available_member
        self.assignment.project = self.external_project
        updated = update_assignment_role(assignment=self.assignment, role=self.other_role)
        updated.refresh_from_db()
        self.assertEqual(updated.role_id, self.other_role.pk)
        self.assertEqual(updated.user_id, self.member.pk)
        self.assertEqual(updated.project_id, self.project.pk)

    def test_update_requires_persisted_assignment(self):
        for assignment in (None, self.make_assignment()):
            with self.subTest(assignment=assignment):
                with self.assertRaises(ValidationError):
                    update_assignment_role(assignment=assignment, role=self.other_role)

    def test_invalid_role_update_preserves_database(self):
        for assignment, role in ((self.assignment, self.inactive_role), (self.owner_assignment, self.other_role)):
            with self.subTest(assignment=assignment):
                original = assignment.role_id
                with self.assertRaises(ValidationError):
                    update_assignment_role(assignment=assignment, role=role)
                assignment.refresh_from_db()
                self.assertEqual(assignment.role_id, original)

    # ======================================================
    # FORMS
    # ======================================================

    def test_form_accepts_valid_data(self):
        form = AssignmentForm(user=self.manager, data=self.form_data())
        self.assertTrue(form.is_valid(), form.errors.as_json())
        self.assertIsNone(form.save(commit=False).pk)

    def test_form_rejects_unauthorized_actors(self):
        for actor in (AnonymousUser(), self.member, self.inactive_member):
            with self.subTest(actor=actor):
                with self.assertRaises(PermissionDenied):
                    AssignmentForm(user=actor)

    def test_form_limits_choices(self):
        form = AssignmentForm(user=self.manager)
        self.assertCountEqual(form.fields["project"].queryset, [self.project])
        self.assertCountEqual(form.fields["user"].queryset, [self.member, self.available_member])
        self.assertIn(self.role, form.fields["role"].queryset)
        self.assertNotIn(self.manager_role, form.fields["role"].queryset)
        self.assertNotIn(self.inactive_role, form.fields["role"].queryset)

    def test_form_rejects_unauthorized_choices(self):
        for field, value in (("project", self.external_project.pk), ("user", self.external_member.pk),
                             ("user", self.inactive_member.pk), ("role", self.manager_role.pk), ("role", self.inactive_role.pk)):
            with self.subTest(field=field, value=value):
                form = AssignmentForm(user=self.manager, data=self.form_data(**{field: value}))
                self.assertFalse(form.is_valid())
                self.assertIn(field, form.errors)

    def test_form_rejects_duplicate(self):
        form = AssignmentForm(user=self.manager, data=self.form_data(user=self.member.pk))
        self.assertFalse(form.is_valid())

    def test_update_form_ignores_tampered_relationships(self):
        form = AssignmentForm(user=self.manager, instance=self.assignment,
                              data=self.form_data(user=self.external_member.pk, project=self.external_project.pk,
                                                  role=self.other_role.pk))
        self.assertTrue(form.fields["user"].disabled)
        self.assertTrue(form.fields["project"].disabled)
        self.assertTrue(form.is_valid(), form.errors.as_json())
        assignment = form.save(commit=False)
        self.assertEqual(assignment.user_id, self.member.pk)
        self.assertEqual(assignment.project_id, self.project.pk)
        self.assertEqual(assignment.role_id, self.other_role.pk)

    def test_update_form_rejects_protected_assignments(self):
        for assignment in (self.external_assignment, self.owner_assignment):
            with self.subTest(assignment=assignment):
                with self.assertRaises(PermissionDenied):
                    AssignmentForm(user=self.manager, instance=assignment)

    # ======================================================
    # VIEW AUTHORIZATION AND PERSISTENCE
    # ======================================================

    def test_anonymous_list_redirects(self):
        self.assertEqual(AssignmentList.as_view()(self.request(AnonymousUser())).status_code, 302)

    def test_list_respects_actor_scope(self):
        for actor, projects in ((self.manager, [self.project]), (self.member, [self.project]),
                                (self.external_manager, [self.external_project]),
                                (self.admin, [self.project, self.external_project])):
            with self.subTest(actor=actor):
                response = AssignmentList.as_view()(self.request(actor))
                self.assertEqual(response.status_code, 200)
                expected = Assignment.objects.filter(project__in=projects)
                self.assertCountEqual(response.context_data["assignments"], expected)

    def test_list_filters_and_invalid_values(self):
        for field, value in (("user", self.member.pk), ("role", self.role.pk), ("project", self.project.pk)):
            with self.subTest(field=field):
                response = AssignmentList.as_view()(self.request(self.admin, data={field: value}))
                self.assertCountEqual(response.context_data["assignments"], Assignment.objects.filter(**{field + "_id": value}))
        for value in ("abc", "0", "-1", "9223372036854775808"):
            with self.subTest(value=value):
                response = AssignmentList.as_view()(self.request(self.manager, data={"user": value}))
                self.assertCountEqual(response.context_data["assignments"], Assignment.objects.filter(project=self.project))

    def test_list_external_filter_cannot_expand_scope(self):
        response = AssignmentList.as_view()(self.request(self.manager, data={"project": self.external_project.pk}))
        self.assertFalse(response.context_data["assignments"].exists())

    def test_member_cannot_manage_assignments(self):
        for view, kwargs in ((AssignmentCreate, {}), (AssignmentUpdate, {"pk": self.assignment.pk}),
                             (AssignmentDelete, {"pk": self.assignment.pk})):
            for method in ("GET", "POST"):
                with self.subTest(view=view, method=method):
                    with self.assertRaises(PermissionDenied):
                        view.as_view()(self.request(self.member, method, self.form_data()), **kwargs)

    def test_external_manager_cannot_modify_assignment(self):
        for view in (AssignmentUpdate, AssignmentDelete):
            for method in ("GET", "POST"):
                with self.subTest(view=view, method=method):
                    with self.assertRaises(Http404):
                        view.as_view()(self.request(self.external_manager, method, self.form_data()), pk=self.assignment.pk)

    def test_owner_assignment_protected_even_from_superuser(self):
        for actor in (self.manager, self.admin):
            for view in (AssignmentUpdate, AssignmentDelete):
                for method in ("GET", "POST"):
                    with self.subTest(actor=actor, view=view, method=method):
                        with self.assertRaises(Http404):
                            view.as_view()(self.request(actor, method, self.form_data()), pk=self.owner_assignment.pk)

    def test_manager_creates_assignment(self):
        response = AssignmentCreate.as_view()(self.request(self.manager, "POST", self.form_data()))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Assignment.objects.filter(user=self.available_member, project=self.project, role=self.role).exists())

    def test_manager_updates_assignment(self):
        response = AssignmentUpdate.as_view()(self.request(self.manager, "POST", self.form_data(role=self.other_role.pk)), pk=self.assignment.pk)
        self.assertEqual(response.status_code, 302)
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.role_id, self.other_role.pk)
        self.assertEqual(self.assignment.user_id, self.member.pk)

    def test_manager_deletes_assignment_without_tasks(self):
        pk = self.assignment.pk
        response = AssignmentDelete.as_view()(self.request(self.manager, "POST"), pk=pk)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Assignment.objects.filter(pk=pk).exists())

    def test_manager_cannot_delete_assignment_with_tasks(self):
        self.make_task()
        response = AssignmentDelete.as_view()(self.request(self.manager, "POST"), pk=self.assignment.pk)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context_data["form"].errors)
        self.assertTrue(Assignment.objects.filter(pk=self.assignment.pk).exists())



# ==========================================================
# ASSIGNMENT MODEL COVERAGE TESTS
# ==========================================================


class AssignmentModelCoverageTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        cls.manager = User.objects.create_user(
            username="assignment_coverage_manager",
            email="assignment_coverage_manager@example.com",
            password="SecurePassword123!",
            account_type=User.AccountType.MANAGER,
        )

        cls.member = User.objects.create_user(
            username="assignment_coverage_member",
            email="assignment_coverage_member@example.com",
            password="SecurePassword123!",
            account_type=User.AccountType.MEMBER,
            created_by=cls.manager,
        )

        cls.manager_role = Role.objects.get(
            code=Role.MANAGER_CODE,
        )

        cls.regular_role = Role.objects.create(
            code="COVERAGE_ASSIGNMENT",
            name="Coverage Assignment",
            description="Role for assignment coverage tests.",
            is_active=True,
        )

        cls.project = create_project(
            project=Project(
                name="Assignment Coverage Project",
                description="Project for assignment coverage.",
                status=Project.Status.PLANNED,
                start_date=date(2026, 12, 1),
                end_date=date(2026, 12, 31),
                estimated_hours=100.0,
            ),
            user=cls.manager,
        )

        cls.assignment = Assignment(
            user=cls.member,
            role=cls.regular_role,
            project=cls.project,
        )

        cls.assignment.full_clean()

        cls.assignment.save()

    # ======================================================
    # PROJECT OWNER VALIDATION
    # ======================================================

    def test_project_owner_must_be_manager_or_superuser(self):

        # Deliberately simulate an inconsistent database
        # state by bypassing project model validation.

        Project.objects.filter(
            pk=self.project.pk,
        ).update(
            created_by_id=self.member.pk,
        )

        project = Project.objects.get(
            pk=self.project.pk,
        )

        assignment = Assignment(
            user=self.member,
            role=self.manager_role,
            project=project,
        )

        with self.assertRaises(
            ValidationError
        ) as context:

            assignment.clean()

        self.assertIn(
            "user",
            context.exception.message_dict,
        )

        self.assertIn(
            "The project owner must be "
            "a manager or superuser.",
            context.exception.message_dict["user"],
        )

        self.assertFalse(
            Assignment.objects.filter(
                user=self.member,
                project=project,
                role=self.manager_role,
            ).exists()
        )

    # ======================================================
    # DELETION VALIDATION
    # ======================================================

    def test_validate_deletion_accepts_unsaved_assignment(self):

        assignment = Assignment(
            user=self.member,
            role=self.regular_role,
            project=self.project,
        )

        original_count = Assignment.objects.count()

        self.assertIsNone(assignment.pk)

        self.assertTrue(assignment._state.adding)

        result = assignment.validate_deletion()

        self.assertIsNone(result)

        self.assertEqual(
            Assignment.objects.count(),
            original_count,
        )

    def test_validate_deletion_accepts_nonexistent_assignment(self):

        nonexistent_pk = (
            Assignment.objects
            .order_by("-pk")
            .first()
            .pk + 1
        )

        assignment = Assignment(
            pk=nonexistent_pk,
            user=self.member,
            role=self.regular_role,
            project=self.project,
        )

        self.assertFalse(
            Assignment.objects.filter(
                pk=nonexistent_pk,
            ).exists()
        )

        result = assignment.validate_deletion()

        self.assertIsNone(result)

        self.assertTrue(
            Assignment.objects.filter(
                pk=self.assignment.pk,
            ).exists()
        )

    # ======================================================
    # STRING REPRESENTATION
    # ======================================================

    def test_string_representation_returns_assignment_information(self):

        expected = (
            f"{self.member.username} → "
            f"{self.regular_role.name} "
            f"({self.project.name})"
        )

        self.assertEqual(
            str(self.assignment),
            expected,
        )

    def test_manager_assignment_string_representation(self):

        assignment = Assignment.objects.get(
            user=self.manager,
            project=self.project,
            role=self.manager_role,
        )

        expected = (
            f"{self.manager.username} → "
            f"{self.manager_role.name} "
            f"({self.project.name})"
        )

        self.assertEqual(
            str(assignment),
            expected,
        )


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AssignmentViewsCoverageTests(TestCase):
    setUpTestData = classmethod(AssignmentTests.setUpTestData.__func__)
    form_data = AssignmentTests.form_data
    request = AssignmentTests.request
    make_task = AssignmentTests.make_task

    def test_current_manager_rejects_member(self):
        view = AssignmentPersistenceMixin()
        view.request = self.request(self.member)
        with self.assertRaises(PermissionDenied):
            view.get_current_manager()

    def test_current_manager_rejects_stale_credentials(self):
        actor = User.objects.get(pk=self.manager.pk)
        current = User.objects.get(pk=actor.pk)
        current.set_password('ChangedAssignmentPassword123!')
        current.save(update_fields=['password'])
        view = AssignmentPersistenceMixin()
        view.request = self.request(actor)
        with self.assertRaises(PermissionDenied):
            view.get_current_manager()

    def test_unavailable_user_and_role(self):
        view = AssignmentPersistenceMixin()
        for method, pk, field in (
            (view.get_current_assignable_user, self.inactive_member.pk, 'user'),
            (view.get_current_assignable_role, self.inactive_role.pk, 'role'),
        ):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError) as caught:
                    method(self.manager, pk)
                self.assertIn(field, caught.exception.message_dict)

    def test_create_validation_errors(self):
        for error, field in (
            (ValidationError({'user': ['Unavailable user']}), 'user'),
            (ValidationError('Creation rejected'), '__all__'),
        ):
            with self.subTest(field=field), patch('assignments.views.create_assignment', side_effect=error):
                response = AssignmentCreate.as_view()(self.request(self.manager, 'POST', self.form_data()))
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context_data['form'].errors)
                self.assertFalse(Assignment.objects.filter(user=self.available_member, project=self.project).exists())

    def test_create_integrity_error_without_duplicate(self):
        with patch('assignments.views.create_assignment', side_effect=IntegrityError('Conflict')):
            response = AssignmentCreate.as_view()(self.request(self.manager, 'POST', self.form_data()))
        self.assertEqual(response.status_code, 200)
        self.assertIn('integrity conflict', str(response.context_data['form'].non_field_errors()))
        self.assertFalse(Assignment.objects.filter(user=self.available_member, project=self.project).exists())

    def test_create_integrity_error_with_duplicate(self):
        # Simulate a competing insertion after initial form validation.
        view = AssignmentCreate()
        view.setup(self.request(self.manager, 'POST', self.form_data()))
        view.object = None
        form = view.get_form()
        self.assertTrue(form.is_valid(), form.errors.as_json())
        existing = create_assignment(user=self.available_member, project=self.project, role=self.role)
        with patch('assignments.views.create_assignment', side_effect=IntegrityError('Duplicate')):
            response = view.form_valid(form)
        self.assertEqual(response.status_code, 200)
        self.assertIn('This user is already assigned to this project.', response.context_data['form'].errors['user'])
        self.assertTrue(Assignment.objects.filter(pk=existing.pk).exists())

    def test_update_persistence_errors(self):
        for error, field in (
            (ValidationError({'role': ['Role rejected']}), 'role'),
            (ValidationError({'user': ['Protected user'], 'unknown': ['Unknown field']}), '__all__'),
            (IntegrityError('Conflict'), '__all__'),
        ):
            with self.subTest(error=error), patch('assignments.views.update_assignment_role', side_effect=error):
                response = AssignmentUpdate.as_view()(self.request(self.manager, 'POST', self.form_data(role=self.other_role.pk)), pk=self.assignment.pk)
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context_data['form'].errors)
                self.assertEqual(response.context_data['object'].role_id, self.role.pk)
                self.assignment.refresh_from_db()
                self.assertEqual(self.assignment.role_id, self.role.pk)

    def test_delete_persistence_errors(self):
        for error in (ProtectedError('Protected', []), RestrictedError('Restricted', []), IntegrityError('Conflict')):
            with self.subTest(error=error), patch.object(Assignment, 'delete', side_effect=error):
                response = AssignmentDelete.as_view()(self.request(self.manager, 'POST'), pk=self.assignment.pk)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context_data['form'].non_field_errors())
                self.assertTrue(Assignment.objects.filter(pk=self.assignment.pk).exists())

    def test_rebuild_preserves_and_deduplicates_errors(self):
        view = AssignmentCreate()
        view.setup(self.request(self.manager, 'POST', self.form_data(role='')))
        view.object = None
        form = view.get_form()
        self.assertFalse(form.is_valid())
        original = list(form.errors['role'])
        view.add_validation_errors(form, ValidationError({'role': ['Additional role error'], 'unknown': ['Unknown field']}))
        refreshed = view.rebuild_invalid_form(form, self.manager)
        self.assertEqual(list(refreshed.errors['role']), original + ['Additional role error'])
        self.assertIn('Unknown field', refreshed.non_field_errors())

    def test_create_rolls_back_after_persistence(self):
        with patch.object(AssignmentCreate, 'get_success_url', side_effect=IntegrityError('Late conflict')):
            response = AssignmentCreate.as_view()(self.request(self.manager, 'POST', self.form_data()))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Assignment.objects.filter(user=self.available_member, project=self.project).exists())

    def test_update_rolls_back_after_persistence(self):
        with patch.object(AssignmentUpdate, 'get_success_url', side_effect=IntegrityError('Late conflict')):
            response = AssignmentUpdate.as_view()(self.request(self.manager, 'POST', self.form_data(role=self.other_role.pk)), pk=self.assignment.pk)
        self.assertEqual(response.status_code, 200)
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.role_id, self.role.pk)


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AssignmentAdminCoverageTests(TestCase):
    setUpTestData = classmethod(AssignmentTests.setUpTestData.__func__)

    def setUp(self):
        self.model_admin = AssignmentAdmin(Assignment, AdminSite())

    def test_is_project_owner(self):
        self.assertIs(self.model_admin.is_project_owner(self.owner_assignment), True)
        self.assertIs(self.model_admin.is_project_owner(self.assignment), False)
        self.assertIs(self.model_admin.is_project_owner(self.external_assignment), False)

    def test_is_system_role(self):
        self.assertIs(self.model_admin.is_system_role(self.owner_assignment), True)
        self.assertIs(self.model_admin.is_system_role(self.assignment), False)
        self.assertIs(self.model_admin.is_system_role(self.external_assignment), False)

# ==========================================================
# ASSIGNMENT FORM COVERAGE TESTS
# ==========================================================

@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AssignmentFormsCoverageTests(TestCase):
    setUpTestData = classmethod(AssignmentTests.setUpTestData.__func__)
    form_data = AssignmentTests.form_data

    def test_clean_rechecks_manager_authorization(self):
        form = AssignmentForm(user=self.manager, data=self.form_data())
        with patch('assignments.forms.can_manage_projects', return_value=False):
            self.assertFalse(form.is_valid())
        self.assertIn('You are not allowed to manage assignments.', form.non_field_errors())

    def test_clean_rechecks_project_authorization(self):
        form = AssignmentForm(user=self.manager, data=self.form_data())
        with patch('assignments.forms.get_manageable_projects', return_value=Project.objects.none()):
            self.assertFalse(form.is_valid())
        self.assertIn('You do not have permission to manage this project.', form.errors['project'])

    def test_clean_rechecks_assignment_authorization(self):
        form = AssignmentForm(user=self.manager, instance=self.assignment,
                              data=self.form_data(role=self.other_role.pk))
        with patch('assignments.forms.get_manageable_assignments', return_value=Assignment.objects.none()):
            self.assertFalse(form.is_valid())
        self.assertIn('You do not have permission to modify this assignment.', form.non_field_errors())
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.role_id, self.role.pk)

    def test_clean_rechecks_assignable_user(self):
        form = AssignmentForm(user=self.manager, data=self.form_data())
        with patch('assignments.forms.get_assignable_users', return_value=User.objects.none()):
            self.assertFalse(form.is_valid())
        self.assertIn('You cannot assign this user.', form.errors['user'])

    def test_clean_rechecks_assignable_role(self):
        form = AssignmentForm(user=self.manager, data=self.form_data())
        with patch('assignments.forms.get_assignable_roles', return_value=Role.objects.none()):
            self.assertFalse(form.is_valid())
        self.assertIn('This role cannot be assigned.', form.errors['role'])

    def test_model_validation_error_mapping(self):
        form = AssignmentForm(user=self.manager, instance=self.assignment,
                              data=self.form_data(role=self.other_role.pk))
        self.assertTrue(form.is_valid(), form.errors.as_json())
        form._update_errors(ValidationError({'role': 'Role error', 'user': 'Protected user error',
                                             'unknown': 'Unknown field error'}))
        form._update_errors(ValidationError('General validation error'))
        self.assertIn('Role error', form.errors['role'])
        for message in ('Protected user error', 'Unknown field error', 'General validation error'):
            self.assertIn(message, form.non_field_errors())
        self.assertNotIn('user', form.errors)
        self.assertNotIn('unknown', form.errors)
