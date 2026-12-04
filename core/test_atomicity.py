from types import SimpleNamespace
from unittest.mock import patch

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from users.models import User
from users.forms import RegisterForm
from users.services import (
    change_user_status,
    UserStatusConflictError,
)

from roles.models import Role

from projects.models import Project
from projects.views import ProjectCreate

from assignments.models import Assignment
from assignments.views import (
    AssignmentCreate,
    AssignmentUpdate,
)

from tasks.models import Task
from tasks.services import persist_task, delete_task
from tasks.services import update_project_progress

from messaging.models import Chat, Message, MessageRead
from messaging.services import (
    get_or_create_public_chat,
    create_private_chat,
    send_message,
    mark_message_as_read,
    mark_chat_as_read,
)


# ==========================================================
# CONTROLLED FAILURE
# ==========================================================


class ForcedRollbackError(Exception):

    """Simulates a failure after database persistence."""


# ==========================================================
# TRANSACTION ATOMICITY TESTS
# ==========================================================


@override_settings(
    PASSWORD_HASHERS=[
        "django.contrib.auth.hashers.MD5PasswordHasher",
    ],
)
class AtomicityTests(TransactionTestCase):

    PASSWORD = "AtomicityPassword123!"

    # ======================================================
    # TEST DATA
    # ======================================================

    def setUp(self):

        self.manager = User.objects.create_user(
            username="atomic_manager",
            email="manager@example.com",
            password=self.PASSWORD,
            account_type=User.AccountType.MANAGER,
        )

        self.member = User.objects.create_user(
            username="atomic_member",
            email="member@example.com",
            password=self.PASSWORD,
            account_type=User.AccountType.MEMBER,
            created_by=self.manager,
        )

        self.admin_user = User.objects.create_superuser(
            username="atomic_admin",
            email="admin@example.com",
            password=self.PASSWORD,
            account_type=User.AccountType.MANAGER,
        )

        self.manager_role, _ = Role.objects.get_or_create(
            code=Role.MANAGER_CODE,
            defaults={
                "name": "Manager",
                "is_active": True,
            },
        )

        self.member_role = Role.objects.create(
            code="DEVELOPER",
            name="Developer",
            is_active=True,
        )

        self.alternative_role = Role.objects.create(
            code="TESTER",
            name="Tester",
            is_active=True,
        )

        self.project = Project.objects.create(
            name="Atomicity Project",
            description="Transaction testing",
            start_date=timezone.localdate(),
            estimated_hours=100,
            created_by=self.manager,
        )

        Assignment.objects.create(
            user=self.manager,
            project=self.project,
            role=self.manager_role,
        )

        self.assignment = Assignment.objects.create(
            user=self.member,
            project=self.project,
            role=self.member_role,
        )

        self.chat = get_or_create_public_chat(
            self.project,
        )

    # ======================================================
    # HELPERS
    # ======================================================

    def assert_transaction_recovered(self):

        self.assertFalse(
            connection.in_atomic_block,
        )

        self.assertFalse(
            connection.needs_rollback,
        )

        self.assertTrue(
            connection.get_autocommit(),
        )

        self.assertTrue(
            User.objects.filter(
                pk=self.manager.pk,
            ).exists()
        )

    def make_task(self):

        return Task(
            title="Atomicity Task",
            description="Rollback testing",
            project=self.project,
            created_by=self.manager,
            assigned_to=self.member,
            estimated_hours=10,
            status=Task.Status.TODO,
        )

    def fail_after_progress_update(self, project):

        update_project_progress(project)

        raise ForcedRollbackError(
            "Failure after project progress update."
        )

    # ======================================================
    # USER CREATION
    # ======================================================

    def test_registration_rolls_back_after_user_insert(self):

        form = RegisterForm(
            data={
                "username": "rollback_registration",
                "email": "registration@example.com",
                "job_title": "Developer",
                "password1": self.PASSWORD,
                "password2": self.PASSWORD,
            },
        )

        self.assertTrue(
            form.is_valid(),
            form.errors,
        )

        original_save = User.save

        def failing_save(instance, *args, **kwargs):

            original_save(instance, *args, **kwargs)

            if instance.username == "rollback_registration":

                self.assertTrue(
                    User.objects.filter(
                        pk=instance.pk,
                    ).exists()
                )

                raise ForcedRollbackError()

        with patch.object(
            User,
            "save",
            new=failing_save,
        ):

            with self.assertRaises(ForcedRollbackError):

                form.save()

        self.assertFalse(
            User.objects.filter(
                username="rollback_registration",
            ).exists()
        )

        self.assert_transaction_recovered()

    # ======================================================
    # USER STATUS
    # ======================================================

    def test_status_transition_rolls_back_on_final_failure(self):

        previous_version = self.member.session_version
        previous_updated_at = self.member.updated_at

        def fail_after_status_update(**kwargs):

            persisted = User.objects.get(
                pk=self.member.pk,
            )

            self.assertFalse(persisted.is_active)

            self.assertEqual(
                persisted.session_version,
                previous_version + 1,
            )

            raise UserStatusConflictError(
                "Forced final validation failure."
            )

        with patch(
            "users.services._get_status_transition_result",
            side_effect=fail_after_status_update,
        ):

            with self.assertRaises(UserStatusConflictError):

                change_user_status(
                    actor=self.manager,
                    user_id=self.member.pk,
                    is_active=False,
                )

        self.member.refresh_from_db()

        self.assertTrue(self.member.is_active)

        self.assertEqual(
            self.member.session_version,
            previous_version,
        )

        self.assertEqual(
            self.member.updated_at,
            previous_updated_at,
        )

        self.assert_transaction_recovered()

    # ======================================================
    # PASSWORD PERSISTENCE
    # ======================================================

    def test_password_change_rolls_back_on_notification_failure(self):

        original_password = self.member.password
        original_updated_at = self.member.updated_at

        self.member.set_password(
            "UpdatedPassword456!",
        )

        new_password = self.member.password

        def fail_after_password_update(*args, **kwargs):

            persisted = User.objects.get(
                pk=self.member.pk,
            )

            self.assertEqual(
                persisted.password,
                new_password,
            )

            raise ForcedRollbackError()

        with patch(
            "users.models.password_changed",
            side_effect=fail_after_password_update,
        ):

            with self.assertRaises(ForcedRollbackError):

                self.member.save(
                    update_fields=["password"],
                )

        persisted = User.objects.get(
            pk=self.member.pk,
        )

        self.assertEqual(
            persisted.password,
            original_password,
        )

        self.assertEqual(
            persisted.updated_at,
            original_updated_at,
        )

        self.assert_transaction_recovered()

    # ======================================================
    # ADMINISTRATIVE USER UPDATE
    # ======================================================

    def test_admin_update_rolls_back_when_status_change_fails(self):

        original_email = self.member.email
        original_version = self.member.session_version

        obj = User.objects.get(pk=self.member.pk)

        obj.email = "changed@example.com"
        obj.is_active = False

        form = SimpleNamespace(
            changed_data=[
                "email",
                "is_active",
            ],
        )

        request = SimpleNamespace(
            user=self.admin_user,
        )

        model_admin = admin.site._registry[User]

        def fail_after_ordinary_update(**kwargs):

            persisted = User.objects.get(
                pk=self.member.pk,
            )

            self.assertEqual(
                persisted.email,
                "changed@example.com",
            )

            raise UserStatusConflictError()

        with patch(
            "users.admin.change_user_status",
            side_effect=fail_after_ordinary_update,
        ):

            with self.assertRaises(UserStatusConflictError):

                model_admin.save_model(
                    request,
                    obj,
                    form,
                    change=True,
                )

        self.member.refresh_from_db()

        self.assertEqual(
            self.member.email,
            original_email,
        )

        self.assertTrue(self.member.is_active)

        self.assertEqual(
            self.member.session_version,
            original_version,
        )

        self.assert_transaction_recovered()

    # ======================================================
    # PROJECT CREATION
    # ======================================================

    def test_project_creation_rolls_back_all_related_records(self):

        project_count = Project.objects.count()
        assignment_count = Assignment.objects.count()
        chat_count = Chat.objects.count()

        project = Project(
            name="Rollback Project",
            description="Must not persist",
            start_date=timezone.localdate(),
            estimated_hours=50,
        )

        form = SimpleNamespace(
            save=lambda commit=False: project,
            save_m2m=lambda: None,
        )

        view = ProjectCreate()

        view.request = SimpleNamespace(
            user=self.manager,
        )

        view.object = None

        def fail_after_chat_creation(*, project):

            chat = get_or_create_public_chat(
                project,
            )

            self.assertTrue(
                Project.objects.filter(
                    pk=project.pk,
                ).exists()
            )

            self.assertTrue(
                Assignment.objects.filter(
                    project=project,
                    user=self.manager,
                ).exists()
            )

            self.assertTrue(
                Chat.objects.filter(
                    pk=chat.pk,
                ).exists()
            )

            raise ForcedRollbackError()

        with patch(
            "projects.services.get_or_create_public_chat",
            side_effect=fail_after_chat_creation,
        ):

            with self.assertRaises(ForcedRollbackError):

                view.form_valid(form)

        self.assertEqual(
            Project.objects.count(),
            project_count,
        )

        self.assertEqual(
            Assignment.objects.count(),
            assignment_count,
        )

        self.assertEqual(
            Chat.objects.count(),
            chat_count,
        )

        self.assert_transaction_recovered()

    # ======================================================
    # ASSIGNMENT CREATION
    # ======================================================

    def test_assignment_creation_rolls_back(self):

        new_member = User.objects.create_user(
            username="unassigned_member",
            email="unassigned@example.com",
            password=self.PASSWORD,
            account_type=User.AccountType.MEMBER,
            created_by=self.manager,
        )

        form = SimpleNamespace(
            cleaned_data={
                "user": new_member,
                "project": self.project,
                "role": self.member_role,
            },
        )

        view = AssignmentCreate()

        view.request = SimpleNamespace(
            user=self.manager,
        )

        view.object = None

        def fail_after_assignment_insert():

            self.assertTrue(
                Assignment.objects.filter(
                    user=new_member,
                    project=self.project,
                ).exists()
            )

            raise ForcedRollbackError()

        with patch.object(
            view,
            "get_success_url",
            side_effect=fail_after_assignment_insert,
        ):

            with self.assertRaises(ForcedRollbackError):

                view.form_valid(form)

        self.assertFalse(
            Assignment.objects.filter(
                user=new_member,
                project=self.project,
            ).exists()
        )

        self.assert_transaction_recovered()

    # ======================================================
    # ASSIGNMENT UPDATE
    # ======================================================

    def test_assignment_update_rolls_back(self):

        original_role_id = self.assignment.role_id

        form = SimpleNamespace(
            cleaned_data={
                "user": self.member,
                "project": self.project,
                "role": self.alternative_role,
            },
        )

        view = AssignmentUpdate()

        view.request = SimpleNamespace(
            user=self.manager,
        )

        view.object = self.assignment

        original_save = Assignment.save

        def failing_save(instance, *args, **kwargs):

            original_save(instance, *args, **kwargs)

            persisted = Assignment.objects.get(
                pk=instance.pk,
            )

            self.assertEqual(
                persisted.role_id,
                self.alternative_role.pk,
            )

            raise ForcedRollbackError()

        with patch.object(
            Assignment,
            "save",
            new=failing_save,
        ):

            with self.assertRaises(ForcedRollbackError):

                view.form_valid(form)

        self.assignment.refresh_from_db()

        self.assertEqual(
            self.assignment.role_id,
            original_role_id,
        )

        self.assert_transaction_recovered()

    # ======================================================
    # TASK CREATION
    # ======================================================

    def test_task_creation_rolls_back(self):

        original_count = Task.objects.count()
        original_progress = self.project.progress

        with patch(
            "tasks.services.update_project_progress",
            side_effect=self.fail_after_progress_update,
        ):

            with self.assertRaises(ForcedRollbackError):

                persist_task(self.make_task())

        self.project.refresh_from_db()

        self.assertEqual(
            Task.objects.count(),
            original_count,
        )

        self.assertEqual(
            self.project.progress,
            original_progress,
        )

        self.assert_transaction_recovered()

    # ======================================================
    # TASK UPDATE
    # ======================================================

    def test_task_completion_and_progress_roll_back(self):

        task = persist_task(self.make_task())

        self.project.refresh_from_db()

        original_progress = self.project.progress
        original_status = task.status
        original_started_at = task.started_at
        original_completed_at = task.completed_at

        task.status = Task.Status.DONE
        task.actual_hours = 10

        with patch(
            "tasks.services.update_project_progress",
            side_effect=self.fail_after_progress_update,
        ):

            with self.assertRaises(ForcedRollbackError):

                persist_task(
                    task,
                    update_fields=[
                        "status",
                        "actual_hours",
                    ],
                )

        task.refresh_from_db()
        self.project.refresh_from_db()

        self.assertEqual(
            task.status,
            original_status,
        )

        self.assertEqual(
            task.started_at,
            original_started_at,
        )

        self.assertEqual(
            task.completed_at,
            original_completed_at,
        )

        self.assertEqual(
            self.project.progress,
            original_progress,
        )

        self.assert_transaction_recovered()

    # ======================================================
    # TASK DELETION
    # ======================================================

    def test_task_deletion_rolls_back(self):

        task = persist_task(self.make_task())

        task_pk = task.pk

        self.project.refresh_from_db()

        original_progress = self.project.progress

        with patch(
            "tasks.services.update_project_progress",
            side_effect=self.fail_after_progress_update,
        ):

            with self.assertRaises(ForcedRollbackError):

                delete_task(task)

        self.project.refresh_from_db()

        self.assertTrue(
            Task.objects.filter(
                pk=task_pk,
            ).exists()
        )

        self.assertEqual(
            self.project.progress,
            original_progress,
        )

        self.assert_transaction_recovered()

    # ======================================================
    # PRIVATE CHAT CREATION
    # ======================================================

    def test_private_chat_and_participants_roll_back(self):

        chat_count = Chat.objects.count()

        through_model = Chat.participants.through

        participant_count = (
            through_model.objects.count()
        )

        related_manager = type(
            self.chat.participants,
        )

        original_set = related_manager.set

        def failing_set(instance, *args, **kwargs):

            original_set(instance, *args, **kwargs)

            self.assertEqual(
                instance.count(),
                2,
            )

            raise ForcedRollbackError()

        with patch.object(
            related_manager,
            "set",
            new=failing_set,
        ):

            with self.assertRaises(ForcedRollbackError):

                create_private_chat(
                    user=self.manager,
                    project=self.project,
                    participants=[self.member],
                    name="Rollback Chat",
                )

        self.assertEqual(
            Chat.objects.count(),
            chat_count,
        )

        self.assertEqual(
            through_model.objects.count(),
            participant_count,
        )

        self.assert_transaction_recovered()

    # ======================================================
    # MESSAGE PERSISTENCE
    # ======================================================

    def test_message_creation_rolls_back(self):

        original_count = Message.objects.count()
        original_save = Message.save

        def failing_save(instance, *args, **kwargs):

            original_save(instance, *args, **kwargs)

            self.assertTrue(
                Message.objects.filter(
                    pk=instance.pk,
                ).exists()
            )

            raise ForcedRollbackError()

        with patch.object(
            Message,
            "save",
            new=failing_save,
        ):

            with self.assertRaises(ForcedRollbackError):

                send_message(
                    user=self.manager,
                    chat=self.chat,
                    content="Rollback message",
                )

        self.assertEqual(
            Message.objects.count(),
            original_count,
        )

        self.assert_transaction_recovered()

    # ======================================================
    # INDIVIDUAL READ RECEIPT
    # ======================================================

    def test_individual_read_receipt_rolls_back(self):

        message = send_message(
            user=self.manager,
            chat=self.chat,
            content="Read receipt test",
        )

        original_save = MessageRead.save

        def failing_save(instance, *args, **kwargs):

            original_save(instance, *args, **kwargs)

            self.assertTrue(
                MessageRead.objects.filter(
                    pk=instance.pk,
                ).exists()
            )

            raise IntegrityError(
                "Forced read receipt failure."
            )

        with patch.object(
            MessageRead,
            "save",
            new=failing_save,
        ):

            with self.assertRaises(IntegrityError):

                mark_message_as_read(
                    user=self.member,
                    message=message,
                )

        self.assertFalse(
            MessageRead.objects.filter(
                message=message,
                user=self.member,
            ).exists()
        )

        self.assert_transaction_recovered()

    # ======================================================
    # BULK READ RECEIPTS
    # ======================================================

    def test_bulk_read_receipts_roll_back(self):

        first = send_message(
            user=self.manager,
            chat=self.chat,
            content="First message",
        )

        second = send_message(
            user=self.manager,
            chat=self.chat,
            content="Second message",
        )

        original_bulk_create = (
            MessageRead.objects.bulk_create
        )

        def failing_bulk_create(*args, **kwargs):

            result = original_bulk_create(
                *args,
                **kwargs,
            )

            self.assertEqual(
                MessageRead.objects.filter(
                    user=self.member,
                    message_id__in=[
                        first.pk,
                        second.pk,
                    ],
                ).count(),
                2,
            )

            raise ForcedRollbackError()

        with patch.object(
            MessageRead.objects,
            "bulk_create",
            side_effect=failing_bulk_create,
        ):

            with self.assertRaises(ForcedRollbackError):

                mark_chat_as_read(
                    user=self.member,
                    chat=self.chat,
                    message_ids=[
                        first.pk,
                        second.pk,
                    ],
                )

        self.assertFalse(
            MessageRead.objects.filter(
                user=self.member,
                message_id__in=[
                    first.pk,
                    second.pk,
                ],
            ).exists()
        )

        self.assert_transaction_recovered()