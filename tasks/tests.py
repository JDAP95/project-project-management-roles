from datetime import timedelta, date, datetime
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from assignments.services import create_assignment
from projects.models import Project
from projects.services import create_project
from roles.models import Role
from users.models import User
from users.services import change_user_status

from .models import Task, validate_finite_hours
from .forms import TaskForm, TaskProgressForm
from .services import persist_task, delete_task, update_task_lifecycle
from .views import (TaskList, TaskDetail, TaskCreate, TaskUpdate,
                    TaskProgressUpdate, TaskDelete, TaskPersistenceMixin)

from django import forms
from django.db.models.deletion import ProtectedError, RestrictedError
from django.urls import reverse
from types import SimpleNamespace


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TaskTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(username='task_admin', email='task_admin@example.com', password='TaskTestPassword123!', account_type=User.AccountType.MANAGER)
        for name in ('manager', 'external_manager'):
            setattr(cls, name, User.objects.create_user(username=name, email=f'{name}@example.com', password='TaskTestPassword123!', account_type=User.AccountType.MANAGER))
        for name, owner in (('member', cls.manager), ('other_member', cls.manager), ('external_member', cls.external_manager), ('inactive_member', cls.manager), ('old_member', cls.manager)):
            setattr(cls, name, User.objects.create_user(username=name, email=f'{name}@example.com', password='TaskTestPassword123!', account_type=User.AccountType.MEMBER, created_by=owner))
        cls.role = Role.objects.create(code='TASK_DEV', name='Task Developer', is_active=True)
        cls.old_role = Role.objects.create(code='TASK_OLD', name='Task Old', is_active=True)
        for name, owner in (('project', cls.manager), ('external_project', cls.external_manager)):
            setattr(cls, name, create_project(project=Project(name=name, start_date=timezone.localdate(), estimated_hours=100), user=owner))
        for member in (cls.member, cls.other_member, cls.inactive_member):
            create_assignment(user=member, project=cls.project, role=cls.role)
        create_assignment(user=cls.old_member, project=cls.project, role=cls.old_role)
        create_assignment(user=cls.external_member, project=cls.external_project, role=cls.role)
        cls.inactive_member = change_user_status(actor=cls.manager, user_id=cls.inactive_member.pk, is_active=False)
        cls.task = persist_task(Task(title='Existing task', project=cls.project, created_by=cls.manager, assigned_to=cls.member, estimated_hours=10))
        cls.external_task = persist_task(Task(title='External task', project=cls.external_project, created_by=cls.external_manager, assigned_to=cls.external_member, estimated_hours=10))

    def make_task(self, **overrides):
        data = dict(title='New task', project=self.project, created_by=self.manager, assigned_to=self.member, estimated_hours=5)
        data.update(overrides)
        return Task(**data)

    def form_data(self, **overrides):
        data = dict(title='New task', description='', project=self.project.pk, status=Task.Status.TODO, priority=Task.Priority.MEDIUM, estimated_hours=5, actual_hours='', due_date='', assigned_to=self.member.pk)
        data.update(overrides)
        return data

    def request(self, actor, method='GET', data=None):
        request = getattr(RequestFactory(), method.lower())('/', data=data or {})
        request.user = actor
        return request

    def assert_model_error(self, task, field):
        with self.assertRaises(ValidationError) as error:
            task.full_clean()
        self.assertIn(field, error.exception.message_dict)

    # MODEL VALIDATION
    def test_valid_task(self):
        self.make_task().full_clean()

    def test_normalization(self):
        task = self.make_task(title='  Title  ', description='  Description  ')
        task.full_clean()
        self.assertEqual((task.title, task.description), ('Title', 'Description'))

    def test_invalid_title(self):
        for title in ('', '   ', 'x' * 201):
            with self.subTest(title=title):
                self.assert_model_error(self.make_task(title=title), 'title')

    def test_invalid_choices(self):
        for field in ('status', 'priority'):
            with self.subTest(field=field):
                self.assert_model_error(self.make_task(**{field: 'invalid'}), field)

    def test_invalid_hours(self):
        for field in ('estimated_hours', 'actual_hours'):
            for value in (-1, float('inf'), float('-inf'), float('nan')):
                with self.subTest(field=field, value=value):
                    self.assert_model_error(self.make_task(**{field: value}), field)

    def test_zero_and_optional_hours(self):
        self.make_task(estimated_hours=0, actual_hours=None).full_clean()
        self.make_task(estimated_hours=0, actual_hours=0).full_clean()

    def test_invalid_creator(self):
        for creator in (None, self.member, self.external_manager, self.inactive_member):
            with self.subTest(creator=creator):
                self.assert_model_error(self.make_task(created_by=creator), 'created_by')

    def test_superuser_creator(self):
        self.make_task(created_by=self.admin).full_clean()

    def test_invalid_project(self):
        task = self.make_task()
        task.project_id = 999999
        self.assert_model_error(task, 'project')

    def test_invalid_assignee(self):
        for user in (self.external_member, self.inactive_member):
            with self.subTest(user=user):
                self.assert_model_error(self.make_task(assigned_to=user), 'assigned_to')

    def test_unassigned_and_owner_assignee(self):
        self.make_task(assigned_to=None).full_clean()
        self.make_task(assigned_to=self.manager).full_clean()

    def test_inactive_role_rejects_new_assignee(self):
        Role.objects.filter(pk=self.old_role.pk).update(is_active=False)
        self.assert_model_error(self.make_task(assigned_to=self.old_member), 'assigned_to')
        form = TaskForm(self.form_data(assigned_to=self.old_member.pk), user=self.manager, project=self.project)
        self.assertFalse(form.is_valid())
        self.assertIn('assigned_to', form.errors)

    def test_existing_inactive_role_can_be_retained(self):
        task = persist_task(self.make_task(assigned_to=self.old_member))
        Role.objects.filter(pk=self.old_role.pk).update(is_active=False)
        task.full_clean()
        form = TaskForm(self.form_data(assigned_to=self.old_member.pk), user=self.manager, project=self.project, instance=task)
        self.assertTrue(form.is_valid(), form.errors)

    def test_existing_inactive_assignee(self):
        change_user_status(actor=self.manager, user_id=self.member.pk, is_active=False)
        self.task.full_clean()

    def test_immutable_project_and_creator(self):
        self.task.project = self.external_project
        self.assert_model_error(self.task, 'project')
        self.task.project = self.project
        self.task.created_by = self.admin
        self.assert_model_error(self.task, 'created_by')

    def test_immutable_start(self):
        task = persist_task(self.make_task(status=Task.Status.IN_PROGRESS))
        task.started_at += timedelta(seconds=1)
        self.assert_model_error(task, 'started_at')

    def test_required_lifecycle_dates(self):
        self.assert_model_error(self.make_task(status=Task.Status.IN_PROGRESS), 'started_at')
        self.assert_model_error(self.make_task(status=Task.Status.DONE), 'completed_at')

    def test_invalid_completion_dates(self):
        now = timezone.now()
        self.assert_model_error(self.make_task(completed_at=now), 'completed_at')
        self.assert_model_error(self.make_task(status=Task.Status.DONE, started_at=now, completed_at=now-timedelta(seconds=1)), 'completed_at')

    # DATABASE CONSTRAINTS (bypass model validation deliberately)
    def test_database_constraints(self):
        now = timezone.now()
        cases = [('', {'title': ''}), ('trim', {'title': ' x '}), ('status', {'status': 'invalid'}), ('priority', {'priority': 'invalid'}), ('estimated', {'estimated_hours': -1}), ('actual', {'actual_hours': -1}), ('chronology', {'status': Task.Status.DONE, 'started_at': now, 'completed_at': now-timedelta(seconds=1)}), ('start', {'status': Task.Status.IN_PROGRESS}), ('done', {'status': Task.Status.DONE}), ('completion', {'started_at': now, 'completed_at': now})]
        for label, fields in cases:
            with self.subTest(constraint=label):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Task.objects.filter(pk=self.task.pk).update(**fields)

    # LIFECYCLE AND SERVICES
    def test_lifecycle_in_memory(self):
        self.task.status = Task.Status.IN_PROGRESS
        self.assertIs(update_task_lifecycle(self.task), self.task)
        self.assertIsNotNone(self.task.started_at)
        self.assertIsNone(Task.objects.get(pk=self.task.pk).started_at)

    def test_lifecycle_invalid_status(self):
        with self.assertRaises(ValidationError):
            update_task_lifecycle(self.make_task(status='invalid'))

    def test_lifecycle_transitions(self):
        task = self.make_task()
        update_task_lifecycle(task)
        self.assertIsNone(task.started_at)
        task.status = Task.Status.IN_PROGRESS
        update_task_lifecycle(task)
        started = task.started_at
        self.assertIsNotNone(started)
        task.status = Task.Status.DONE
        update_task_lifecycle(task)
        completed = task.completed_at
        self.assertIsNotNone(completed)
        update_task_lifecycle(task)
        self.assertEqual(task.completed_at, completed)
        for status in (Task.Status.TODO, Task.Status.BLOCKED, Task.Status.IN_PROGRESS):
            task.status = Task.Status.DONE
            update_task_lifecycle(task)
            task.status = status
            update_task_lifecycle(task)
            self.assertEqual(task.started_at, started)
            self.assertIsNone(task.completed_at)

    def test_create_resets_supplied_dates(self):
        old = timezone.now()-timedelta(days=5)
        task = persist_task(self.make_task(status=Task.Status.DONE, started_at=old, completed_at=old))
        self.assertGreater(task.started_at, old)
        self.assertGreaterEqual(task.completed_at, task.started_at)

    def test_invalid_persistence_fields(self):
        for fields in ([], 'title', 123, [1], ['project'], ['unknown'], ['started_at']):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                persist_task(self.task, update_fields=fields)
        with self.assertRaises(ValidationError):
            persist_task(self.make_task(), update_fields=['title'])

    def test_invalid_service_instance(self):
        for service in (persist_task, delete_task):
            with self.subTest(service=service), self.assertRaises(ValidationError):
                service(None)

    def test_partial_update(self):
        self.task.title = 'Not persisted'
        self.task.actual_hours = 3
        result = persist_task(self.task, update_fields=['actual_hours'])
        result.refresh_from_db()
        self.assertEqual(result.title, 'Existing task')
        self.assertEqual(result.actual_hours, 3)

    def test_full_update(self):
        self.task.title = 'Updated task'
        result = persist_task(self.task)
        self.assertEqual(Task.objects.get(pk=result.pk).title, 'Updated task')

    def test_status_must_be_in_update_fields(self):
        self.task.status = Task.Status.DONE
        with self.assertRaises(ValidationError):
            persist_task(self.task, update_fields=['actual_hours'])

    def test_service_immutable_relations(self):
        self.task.created_by = self.admin
        with self.assertRaises(ValidationError):
            persist_task(self.task)
        self.task.created_by = self.manager
        self.task.project = self.external_project
        with self.assertRaises(ValidationError):
            persist_task(self.task)

    def test_progress_complete_reopen_delete(self):
        original_status = self.project.status
        task = persist_task(self.make_task(status=Task.Status.DONE))
        self.project.refresh_from_db()
        self.assertEqual(self.project.progress, 50)
        self.task.status = Task.Status.DONE
        current = persist_task(self.task)
        self.project.refresh_from_db()
        self.assertEqual(self.project.progress, 100)
        current.status = Task.Status.TODO
        persist_task(current)
        self.project.refresh_from_db()
        self.assertEqual(self.project.progress, 50)
        delete_task(task)
        self.project.refresh_from_db()
        self.assertEqual(self.project.progress, 0)
        delete_task(current)
        self.project.refresh_from_db()
        self.assertEqual(self.project.progress, 0)
        self.assertEqual(self.project.status, original_status)

    def test_create_rollback(self):
        count = Task.objects.count()
        with patch('tasks.services.update_project_progress', side_effect=ValidationError('failure')):
            with self.assertRaises(ValidationError):
                persist_task(self.make_task())
        self.assertEqual(Task.objects.count(), count)

    def test_update_rollback(self):
        self.task.status = Task.Status.DONE
        with patch('tasks.services.update_project_progress', side_effect=ValidationError('failure')):
            with self.assertRaises(ValidationError):
                persist_task(self.task)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.TODO)
        self.assertIsNone(self.task.completed_at)

    def test_delete_rollback(self):
        with patch('tasks.services.update_project_progress', side_effect=ValidationError('failure')):
            with self.assertRaises(ValidationError):
                delete_task(self.task)
        self.assertTrue(Task.objects.filter(pk=self.task.pk).exists())

    def test_delete_unsaved(self):
        with self.assertRaises(ValidationError):
            delete_task(self.make_task())

    # FORMS
    def test_management_form_valid(self):
        for actor in (self.manager, self.admin):
            form = TaskForm(self.form_data(status=Task.Status.DONE), user=actor, project=self.project)
            self.assertTrue(form.is_valid(), form.errors)
            self.assertIsNotNone(form.instance.completed_at)

    def test_management_form_denied(self):
        for actor in (self.member, self.external_manager, self.inactive_member):
            with self.subTest(actor=actor), self.assertRaises(PermissionDenied):
                TaskForm(user=actor, project=self.project)

    def test_management_form_project_immutable(self):
        form = TaskForm(self.form_data(project=self.external_project.pk), user=self.manager, project=self.project)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['project'], self.project)

    def test_management_form_invalid_assignee(self):
        for actor in (self.external_member, self.inactive_member):
            form = TaskForm(self.form_data(assigned_to=actor.pk), user=self.manager, project=self.project)
            self.assertFalse(form.is_valid())
            self.assertIn('assigned_to', form.errors)

    def test_management_form_retains_inactive_assignee(self):
        change_user_status(actor=self.manager, user_id=self.member.pk, is_active=False)
        form = TaskForm(self.form_data(), user=self.manager, project=self.project, instance=self.task)
        self.assertTrue(form.is_valid(), form.errors)

    def test_management_form_negative_hours(self):
        form = TaskForm(self.form_data(estimated_hours=-1, actual_hours=-1), user=self.manager, project=self.project)
        self.assertFalse(form.is_valid())
        self.assertIn('estimated_hours', form.errors)
        self.assertIn('actual_hours', form.errors)

    def test_management_form_unassigned(self):
        form = TaskForm(self.form_data(assigned_to=''), user=self.manager, project=self.project)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.cleaned_data['assigned_to'])

    def test_progress_form_allowed(self):
        for actor in (self.member, self.manager, self.admin):
            form = TaskProgressForm({'status': Task.Status.DONE, 'actual_hours': 2}, user=actor, instance=Task.objects.get(pk=self.task.pk))
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(set(form.fields), {'status', 'actual_hours'})

    def test_progress_form_denied(self):
        for actor in (self.other_member, self.external_member, self.external_manager, self.inactive_member):
            with self.subTest(actor=actor), self.assertRaises(PermissionDenied):
                TaskProgressForm(user=actor, instance=self.task)

    def test_progress_form_unsaved(self):
        with self.assertRaises(ValueError):
            TaskProgressForm(user=self.manager, instance=self.make_task())

    # VIEWS
    def test_list_visibility(self):
        for actor, expected in ((self.manager, {self.task.pk}), (self.member, {self.task.pk}), (self.other_member, {self.task.pk}), (self.external_manager, {self.external_task.pk}), (self.admin, {self.task.pk, self.external_task.pk})):
            with self.subTest(actor=actor):
                response = TaskList.as_view()(self.request(actor))
                self.assertEqual({task.pk for task in response.context_data['tasks']}, expected)

    def test_list_filters(self):
        for value in ('invalid', '-1', '9223372036854775808'):
            response = TaskList.as_view()(self.request(self.admin, data={'project': value}))
            self.assertEqual(len(response.context_data['tasks']), 2)
        response = TaskList.as_view()(self.request(self.admin, data={'project': self.project.pk}))
        self.assertEqual({task.pk for task in response.context_data['tasks']}, {self.task.pk})

    def test_list_anonymous(self):
        self.assertEqual(TaskList.as_view()(self.request(AnonymousUser())).status_code, 302)

    def test_detail_permissions(self):
        response = TaskDetail.as_view()(self.request(self.member), pk=self.task.pk)
        self.assertFalse(response.context_data['can_manage_task'])
        self.assertTrue(response.context_data['can_update_progress'])
        with self.assertRaises(Http404):
            TaskDetail.as_view()(self.request(self.external_member), pk=self.task.pk)

    def test_create_view(self):
        response = TaskCreate.as_view()(self.request(self.manager, 'POST', self.form_data()), pk=self.project.pk)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Task.objects.filter(project=self.project, title='New task', created_by=self.manager).exists())

    def test_create_view_denied(self):
        with self.assertRaises(PermissionDenied):
            TaskCreate.as_view()(self.request(self.member, 'POST', self.form_data()), pk=self.project.pk)
        with self.assertRaises(Http404):
            TaskCreate.as_view()(self.request(self.external_manager, 'POST', self.form_data()), pk=self.project.pk)

    def test_update_view(self):
        response = TaskUpdate.as_view()(self.request(self.manager, 'POST', self.form_data(title='Changed')), project_pk=self.project.pk, pk=self.task.pk)
        self.assertEqual(response.status_code, 302)
        self.task.refresh_from_db()
        self.assertEqual(self.task.title, 'Changed')

    def test_update_wrong_project(self):
        with self.assertRaises(Http404):
            TaskUpdate.as_view()(self.request(self.admin), project_pk=self.external_project.pk, pk=self.task.pk)

    def test_progress_view_ignores_extra_fields(self):
        response = TaskProgressUpdate.as_view()(self.request(self.member, 'POST', {'status': Task.Status.DONE, 'actual_hours': 4, 'title': 'Injected', 'priority': Task.Priority.HIGH, 'estimated_hours': 999, 'assigned_to': self.other_member.pk, 'project': self.external_project.pk}), project_pk=self.project.pk, pk=self.task.pk)
        self.assertEqual(response.status_code, 302)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.DONE)
        self.assertEqual(self.task.actual_hours, 4)
        self.assertEqual(self.task.title, 'Existing task')
        self.assertEqual(self.task.priority, Task.Priority.MEDIUM)
        self.assertEqual(self.task.estimated_hours, 10)
        self.assertEqual(self.task.assigned_to_id, self.member.pk)
        self.assertEqual(self.task.project_id, self.project.pk)

    def test_progress_view_denied(self):
        with self.assertRaises(Http404):
            TaskProgressUpdate.as_view()(self.request(self.other_member, 'POST', {'status': Task.Status.DONE}), project_pk=self.project.pk, pk=self.task.pk)

    def test_delete_view(self):
        response = TaskDelete.as_view()(self.request(self.manager, 'POST'), project_pk=self.project.pk, pk=self.task.pk)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Task.objects.filter(pk=self.task.pk).exists())

    def test_delete_view_denied(self):
        with self.assertRaises(PermissionDenied):
            TaskDelete.as_view()(self.request(self.member, 'POST'), project_pk=self.project.pk, pk=self.task.pk)
        self.assertTrue(Task.objects.filter(pk=self.task.pk).exists())

    # SECURITY REGRESSION
    def test_current_actor_rejects_stale_session_version(self):
        actor = User.objects.get(pk=self.member.pk)
        change_user_status(actor=self.manager, user_id=actor.pk, is_active=False)
        change_user_status(actor=self.manager, user_id=actor.pk, is_active=True)
        view = TaskPersistenceMixin()
        view.request = self.request(actor)
        with self.assertRaises(PermissionDenied):
            view.get_current_actor()

    def test_current_actor_rejects_deactivated_account(self):
        actor = User.objects.get(pk=self.member.pk)
        change_user_status(actor=self.manager, user_id=actor.pk, is_active=False)
        view = TaskPersistenceMixin()
        view.request = self.request(actor)
        with self.assertRaises(PermissionDenied):
            view.get_current_actor()



# ==========================================================
# TASK MODEL COVERAGE TESTS
# ==========================================================


class TaskModelCoverageTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        cls.manager = User.objects.create_user(
            username="task_coverage_manager",
            email="task_coverage_manager@example.com",
            password="SecurePassword123!",
            account_type=User.AccountType.MANAGER,
        )

        cls.project = create_project(
            project=Project(
                name="Task Coverage Project",
                description="Project for task coverage tests.",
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

                task = Task(
                    title=value,
                    description=value,
                )

                task.normalize_fields()

                self.assertEqual(
                    task.title,
                    value,
                )

                self.assertEqual(
                    task.description,
                    value,
                )

    def test_normalize_fields_strips_whitespace(self):

        task = Task(
            title="  Coverage Task  ",
            description="  Task description  ",
        )

        task.normalize_fields()

        self.assertEqual(
            task.title,
            "Coverage Task",
        )

        self.assertEqual(
            task.description,
            "Task description",
        )

    # ======================================================
    # NUMERIC VALIDATION
    # ======================================================

    def test_finite_hours_validator_accepts_finite_values(self):

        for value in (0, 1, 10.5, 100.0):

            with self.subTest(value=value):

                validate_finite_hours(value)

    def test_finite_hours_validator_rejects_non_finite_values(self):

        for value in (
            float("nan"),
            float("inf"),
            float("-inf"),
        ):

            with self.subTest(value=value):

                with self.assertRaises(
                    ValidationError
                ) as context:

                    validate_finite_hours(value)

                self.assertEqual(
                    context.exception.code,
                    "invalid_finite_hours",
                )

    # ======================================================
    # CHRONOLOGICAL VALIDATION
    # ======================================================

    def test_clean_rejects_incompatible_date_types(self):

        task = Task(
            title="Task With Incompatible Dates",
            project=self.project,
            created_by=self.manager,
            status=Task.Status.DONE,
            estimated_hours=10.0,
            started_at=timezone.now(),
            completed_at="invalid-completion-date",
        )

        with self.assertRaises(
            ValidationError
        ) as context:

            task.clean()

        self.assertIn(
            "completed_at",
            context.exception.message_dict,
        )

        self.assertIn(
            "The task dates cannot be compared.",
            context.exception.message_dict["completed_at"],
        )

        self.assertIsNone(task.pk)

    def test_clean_rejects_mixed_timezone_awareness(self):

        naive_datetime = datetime(
            2026, 12, 1, 10, 0,
        )

        aware_datetime = timezone.make_aware(
            datetime(2026, 12, 1, 12, 0),
        )

        date_combinations = (
            (naive_datetime, aware_datetime),
            (aware_datetime, naive_datetime),
        )

        for started_at, completed_at in date_combinations:

            with self.subTest(
                started_at=started_at,
                completed_at=completed_at,
            ):

                task = Task(
                    title="Task With Mixed Timezones",
                    project=self.project,
                    created_by=self.manager,
                    status=Task.Status.DONE,
                    estimated_hours=10.0,
                    started_at=started_at,
                    completed_at=completed_at,
                )

                with self.assertRaises(
                    ValidationError
                ) as context:

                    task.clean()

                self.assertIn(
                    "completed_at",
                    context.exception.message_dict,
                )

                self.assertIn(
                    "The task dates cannot be compared.",
                    context.exception.message_dict[
                        "completed_at"
                    ],
                )

                self.assertIsNone(task.pk)

    def test_clean_accepts_equal_start_and_completion_dates(self):

        timestamp = timezone.now()

        task = Task(
            title="Instant Completion Task",
            project=self.project,
            created_by=self.manager,
            status=Task.Status.DONE,
            estimated_hours=10.0,
            actual_hours=0.0,
            started_at=timestamp,
            completed_at=timestamp,
        )

        task.full_clean()

        self.assertEqual(
            task.started_at,
            task.completed_at,
        )

    # ======================================================
    # STRING REPRESENTATION
    # ======================================================

    def test_string_representation_returns_task_information(self):

        task = Task(
            title="Coverage Task",
            project=self.project,
            created_by=self.manager,
            estimated_hours=10.0,
        )

        expected = (
            f"{task.title} "
            f"({self.project.name})"
        )

        self.assertEqual(
            str(task),
            expected,
        )


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TaskViewsCoverageTests(TestCase):
    setUpTestData = classmethod(TaskTests.setUpTestData.__func__)
    request = TaskTests.request
    form_data = TaskTests.form_data
    make_task = TaskTests.make_task

    def test_create_context(self):
        response = TaskCreate.as_view()(self.request(self.manager), pk=self.project.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context_data['project'], self.project)

    def test_edit_and_delete_context_and_success_urls(self):
        for cls, actor in ((TaskUpdate, self.manager), (TaskProgressUpdate, self.member), (TaskDelete, self.manager)):
            with self.subTest(view=cls):
                request = self.request(actor)
                kwargs = dict(project_pk=self.project.pk, pk=self.task.pk)
                response = cls.as_view()(request, **kwargs)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context_data['project'], self.project)
                view = cls()
                view.object = self.task
                self.assertEqual(view.get_success_url(), reverse('projects:detail', args=[self.project.pk]))

    def test_assignee_revalidation(self):
        view = TaskPersistenceMixin()
        for assignee in (None, self.member, self.other_member):
            with self.subTest(assignee=assignee):
                task = self.make_task(assigned_to=assignee)
                view.validate_assignee(self.manager, task, previous_id=self.member.pk)
        task = self.make_task(assigned_to=self.inactive_member)
        with self.assertRaises(ValidationError) as caught:
            view.validate_assignee(self.manager, task)
        self.assertIn('assigned_to', caught.exception.message_dict)

    def test_create_persistence_errors(self):
        count = Task.objects.count()
        for error, field in ((ValidationError({'title': 'Invalid title', 'project': 'Invalid project', 'unknown': 'Unknown field'}), 'title'), (IntegrityError('conflict'), '__all__')):
            with self.subTest(error=error):
                with patch('tasks.views.persist_task', side_effect=error):
                    response = TaskCreate.as_view()(self.request(self.manager, 'POST', self.form_data()), pk=self.project.pk)
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context_data['form'].errors)
                self.assertIn('__all__', response.context_data['form'].errors)
                self.assertEqual(Task.objects.count(), count)

    def test_update_persistence_errors(self):
        for error in (ValidationError({'title': 'Rejected title'}), IntegrityError('conflict')):
            with self.subTest(error=error):
                with patch('tasks.views.persist_task', side_effect=error):
                    response = TaskUpdate.as_view()(self.request(self.manager, 'POST', self.form_data(title='Changed')), project_pk=self.project.pk, pk=self.task.pk)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context_data['form'].errors)
                self.assertEqual(response.context_data['object'].title, 'Existing task')
                self.task.refresh_from_db()
                self.assertEqual(self.task.title, 'Existing task')

    def test_progress_persistence_errors(self):
        for error in (ValidationError('Rejected progress'), IntegrityError('conflict')):
            with self.subTest(error=error):
                with patch('tasks.views.persist_task', side_effect=error):
                    response = TaskProgressUpdate.as_view()(self.request(self.member, 'POST', {'status': Task.Status.DONE, 'actual_hours': 4}), project_pk=self.project.pk, pk=self.task.pk)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context_data['form'].non_field_errors())
                self.task.refresh_from_db()
                self.assertEqual(self.task.status, Task.Status.TODO)
                self.assertEqual(response.context_data['object'].status, Task.Status.TODO)

    def test_delete_persistence_errors(self):
        for error in (ValidationError('Rejected deletion'), IntegrityError('conflict'), ProtectedError('protected', []), RestrictedError('restricted', [])):
            with self.subTest(error=error):
                with patch('tasks.views.delete_task', side_effect=error):
                    response = TaskDelete.as_view()(self.request(self.manager, 'POST'), project_pk=self.project.pk, pk=self.task.pk)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context_data['form'].non_field_errors())
                self.assertTrue(Task.objects.filter(pk=self.task.pk).exists())

    def test_unexpected_persistence_error_propagates(self):
        form = forms.Form(data={})
        error = RuntimeError('unexpected')
        with self.assertRaises(RuntimeError) as caught:
            TaskPersistenceMixin().add_persistence_error(form, error)
        self.assertIs(caught.exception, error)

    def test_rebuild_deduplicates_and_maps_errors(self):
        class ExampleForm(forms.Form):
            title = forms.CharField()
            project = forms.CharField(disabled=True, initial='project')

        class ExampleView(TaskPersistenceMixin):
            def get_form_kwargs(self):
                return {'data': {'title': ''}}

            def get_form_class(self):
                return ExampleForm

        form = ExampleForm(data={'title': ''})
        self.assertFalse(form.is_valid())
        form.add_error('project', 'Project error')
        form.add_error(None, 'General error')
        refreshed = ExampleView().rebuild_invalid_form(form, self.manager)
        self.assertEqual(len(refreshed.errors['title']), 1)
        self.assertCountEqual(refreshed.non_field_errors(), ['Project error', 'General error'])

    def test_create_rollback_after_persistence(self):
        count = Task.objects.count()
        with patch.object(TaskCreate, 'get_success_url', side_effect=ValidationError('Redirect failure')):
            response = TaskCreate.as_view()(self.request(self.manager, 'POST', self.form_data(status=Task.Status.DONE)), pk=self.project.pk)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context_data['form'].non_field_errors())
        self.assertEqual(Task.objects.count(), count)
        self.project.refresh_from_db()
        self.assertEqual(self.project.progress, 0)

    def test_update_rollback_after_persistence(self):
        with patch('tasks.views.reverse', side_effect=ValidationError('Redirect failure')):
            response = TaskUpdate.as_view()(self.request(self.manager, 'POST', self.form_data(title='Changed', status=Task.Status.DONE)), project_pk=self.project.pk, pk=self.task.pk)
        self.assertEqual(response.status_code, 200)
        self.task.refresh_from_db()
        self.project.refresh_from_db()
        self.assertEqual(self.task.title, 'Existing task')
        self.assertEqual(self.task.status, Task.Status.TODO)
        self.assertEqual(self.project.progress, 0)



@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TaskFormsCoverageTests(TestCase):
    setUpTestData = classmethod(TaskTests.setUpTestData.__func__)
    form_data = TaskTests.form_data

    def test_update_wrong_project(self):
        with self.assertRaisesMessage(PermissionDenied, 'The task does not belong to this project.'):
            TaskForm(user=self.admin, project=self.external_project, instance=self.task)

    def test_update_task_permission_denied(self):
        with patch('tasks.forms.get_manageable_tasks', return_value=Task.objects.none()):
            with self.assertRaisesMessage(PermissionDenied, 'You are not allowed to manage this task.'):
                TaskForm(user=self.manager, project=self.project, instance=self.task)

    def test_clean_project_defensive_checks(self):
        form = TaskForm(user=self.manager, project=self.project, instance=self.task)
        form.cleaned_data = {'project': self.external_project}
        with self.assertRaisesMessage(ValidationError, 'The task project cannot be modified.'):
            form.clean_project()
        form.cleaned_data = {'project': self.project}
        form.instance.project = self.external_project
        with self.assertRaisesMessage(ValidationError, 'An existing task cannot be moved to another project.'):
            form.clean_project()

    def test_assignee_permission_revalidation(self):
        form = TaskForm(user=self.manager, project=self.project, data=self.form_data())
        with patch('tasks.forms.get_task_assignable_users', return_value=User.objects.none()):
            self.assertFalse(form.is_valid())
        self.assertIn('This user cannot be assigned to this task.', form.errors['assigned_to'])

    def test_management_permission_revalidation(self):
        cases = (
            ('can_manage_projects', False, 'You are not allowed to manage tasks.'),
            ('get_manageable_projects', Project.objects.none(), 'You do not have permission to manage this project.'),
            ('get_manageable_tasks', Task.objects.none(), 'You do not have permission to manage this task.'),
        )
        for helper, result, message in cases:
            with self.subTest(helper=helper):
                task = Task.objects.get(pk=self.task.pk)
                form = TaskForm(user=self.manager, project=self.project, instance=task, data=self.form_data())
                with patch('tasks.forms.' + helper, return_value=result):
                    self.assertFalse(form.is_valid())
                self.assertIn(message, form.non_field_errors())

    def test_progress_permission_revalidation(self):
        form = TaskProgressForm(user=self.member, instance=self.task, data={'status': Task.Status.DONE, 'actual_hours': 2})
        with patch('tasks.forms.get_updatable_tasks', return_value=Task.objects.none()):
            self.assertFalse(form.is_valid())
        self.assertIn('You do not have permission to update this task.', form.non_field_errors())
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, Task.Status.TODO)

    def test_scalar_and_mapped_model_errors(self):
        form = TaskForm(user=self.manager, project=self.project, data=self.form_data())
        self.assertTrue(form.is_valid(), form.errors)
        form._update_errors(ValidationError('General error'))
        form._update_errors(ValidationError({'title': 'Title error', 'project': 'Protected project', 'unknown': 'Unknown field'}))
        self.assertIn('Title error', form.errors['title'])
        self.assertCountEqual(form.non_field_errors(), ['General error', 'Protected project', 'Unknown field'])

    def test_update_unassigned_task(self):
        task = persist_task(Task(title='Unassigned coverage task', project=self.project, created_by=self.manager, estimated_hours=5))
        form = TaskForm(user=self.manager, project=self.project, instance=task, data=self.form_data(assigned_to=self.other_member.pk))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['assigned_to'], self.other_member)

    def test_progress_instance_without_pk(self):
        task = Task.objects.get(pk=self.task.pk)
        task.pk = None
        with self.assertRaisesMessage(ValueError, 'TaskProgressForm requires an existing task.'):
            TaskProgressForm(user=self.manager, instance=task)
