from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
)

from django.db import (
    IntegrityError,
    OperationalError,
    close_old_connections,
    connections,
    transaction,
)

from django.test import (
    TransactionTestCase,
    override_settings,
)

from django.utils import timezone

from users.models import User
from users.services import change_user_status

from roles.models import Role
from projects.models import Project
from assignments.models import Assignment

from tasks.models import Task
from tasks.services import persist_task

from messaging.models import Chat, Message, MessageRead

from messaging.services import (
    get_or_create_public_chat,
    send_message,
    mark_message_as_read,
)


# ==========================================================
# CONCURRENCY TESTS
# ==========================================================


@override_settings(
    PASSWORD_HASHERS=[
        "django.contrib.auth.hashers.MD5PasswordHasher",
    ],
)
class ConcurrencyTests(TransactionTestCase):

    PASSWORD = "ConcurrencyPassword123!"

    def setUp(self):

        self.manager = User.objects.create_user(
            username="concurrent_manager",
            email="manager@example.com",
            password=self.PASSWORD,
            account_type=User.AccountType.MANAGER,
        )

        self.member = User.objects.create_user(
            username="concurrent_member",
            email="member@example.com",
            password=self.PASSWORD,
            account_type=User.AccountType.MEMBER,
            created_by=self.manager,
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

        self.project = Project.objects.create(
            name="Concurrency Project",
            description="Concurrent operations",
            start_date=timezone.localdate(),
            estimated_hours=100,
            created_by=self.manager,
        )

        Assignment.objects.create(
            user=self.manager,
            project=self.project,
            role=self.manager_role,
        )

    # ======================================================
    # CONCURRENT EXECUTION
    # ======================================================

    def run_concurrently(self, operation):

        barrier = Barrier(2, timeout=15)

        def worker(index):

            close_old_connections()

            try:

                barrier.wait()

                return (
                    "success",
                    operation(index),
                )

            except IntegrityError:

                return ("integrity_conflict", None)

            except ValidationError:

                return ("validation_conflict", None)

            except OperationalError as error:

                if "locked" not in str(error).lower():

                    raise

                return ("database_locked", None)

            finally:

                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:

            futures = [
                executor.submit(worker, index)
                for index in range(2)
            ]

            return [
                future.result(timeout=45)
                for future in futures
            ]

    def assert_successful_operation(self, results):

        self.assertIn(
            "success",
            [result[0] for result in results],
        )

    def assign_member(self):

        return Assignment.objects.create(
            user=self.member,
            project=self.project,
            role=self.member_role,
        )

    # ======================================================
    # DATABASE CONFIGURATION
    # ======================================================

    def test_sqlite_transaction_configuration(self):

        connection = connections["default"]

        self.assertEqual(
            connection.vendor,
            "sqlite",
        )

        self.assertEqual(
            connection.settings_dict["OPTIONS"][
                "transaction_mode"
            ],
            "IMMEDIATE",
        )

        self.assertFalse(
            connection.features.has_select_for_update,
        )

    # ======================================================
    # USER STATUS CONCURRENCY
    # ======================================================

    def test_concurrent_deactivation_increments_version_once(self):

        original_version = self.member.session_version

        def operation(index):

            actor = User.objects.get(
                pk=self.manager.pk,
            )

            return change_user_status(
                actor=actor,
                user_id=self.member.pk,
                is_active=False,
            ).session_version

        results = self.run_concurrently(operation)

        self.assert_successful_operation(results)

        self.member.refresh_from_db()

        self.assertFalse(self.member.is_active)

        self.assertEqual(
            self.member.session_version,
            original_version + 1,
        )

    # ======================================================
    # PASSWORD CONCURRENCY
    # ======================================================

    def test_concurrent_password_changes_have_one_winner(self):

        users = [
            User.objects.get(pk=self.member.pk),
            User.objects.get(pk=self.member.pk),
        ]

        passwords = [
            "FirstPassword123!",
            "SecondPassword456!",
        ]

        for index, user in enumerate(users):

            user.set_password(passwords[index])

        def operation(index):

            users[index].save(
                update_fields=["password"],
            )

            return index

        results = self.run_concurrently(operation)

        successful = [
            result[1]
            for result in results
            if result[0] == "success"
        ]

        self.assertEqual(len(successful), 1)

        self.member.refresh_from_db()

        winner = successful[0]

        self.assertTrue(
            self.member.check_password(
                passwords[winner],
            )
        )

        self.assertFalse(
            self.member.check_password(
                passwords[1 - winner],
            )
        )

    # ======================================================
    # ASSIGNMENT CONCURRENCY
    # ======================================================

    def test_concurrent_assignments_cannot_duplicate(self):

        def operation(index):

            with transaction.atomic():

                return Assignment.objects.create(
                    user_id=self.member.pk,
                    project_id=self.project.pk,
                    role_id=self.member_role.pk,
                ).pk

        results = self.run_concurrently(operation)

        self.assert_successful_operation(results)

        self.assertEqual(
            Assignment.objects.filter(
                user=self.member,
                project=self.project,
            ).count(),
            1,
        )

    # ======================================================
    # PUBLIC CHAT CONCURRENCY
    # ======================================================

    def test_concurrent_public_chat_creation_is_unique(self):

        def operation(index):

            project = Project.objects.get(
                pk=self.project.pk,
            )

            return get_or_create_public_chat(
                project,
            ).pk

        results = self.run_concurrently(operation)

        self.assert_successful_operation(results)

        self.assertEqual(
            Chat.objects.filter(
                project=self.project,
                is_private=False,
            ).count(),
            1,
        )

    # ======================================================
    # READ RECEIPT CONCURRENCY
    # ======================================================

    def test_concurrent_read_receipts_are_unique(self):

        self.assign_member()

        chat = get_or_create_public_chat(
            self.project,
        )

        message = send_message(
            user=self.manager,
            chat=chat,
            content="Concurrent read receipt",
        )

        def operation(index):

            user = User.objects.get(
                pk=self.member.pk,
            )

            current_message = Message.objects.get(
                pk=message.pk,
            )

            mark_message_as_read(
                user=user,
                message=current_message,
            )

        results = self.run_concurrently(operation)

        self.assert_successful_operation(results)

        self.assertEqual(
            MessageRead.objects.filter(
                user=self.member,
                message=message,
            ).count(),
            1,
        )

    # ======================================================
    # TASK CONCURRENCY
    # ======================================================

    def test_concurrent_task_creation_preserves_records(self):

        self.assign_member()

        def operation(index):

            task = Task(
                title=f"Concurrent Task {index}",
                description="Concurrent persistence",
                project_id=self.project.pk,
                created_by_id=self.manager.pk,
                assigned_to_id=self.member.pk,
                estimated_hours=10,
                status=Task.Status.TODO,
            )

            return persist_task(task).pk

        results = self.run_concurrently(operation)

        self.assert_successful_operation(results)

        successful = [
            result
            for result in results
            if result[0] == "success"
        ]

        self.assertEqual(
            Task.objects.filter(
                project=self.project,
            ).count(),
            len(successful),
        )

        self.project.refresh_from_db()

        self.assertEqual(
            self.project.progress,
            0,
        )

    # ======================================================
    # STALE CREDENTIALS
    # ======================================================

    def test_revoked_credentials_cannot_send_messages(self):

        self.assign_member()

        chat = get_or_create_public_chat(
            self.project,
        )

        stale = User.objects.get(
            pk=self.member.pk,
        )

        change_user_status(
            actor=self.manager,
            user_id=self.member.pk,
            is_active=False,
        )

        change_user_status(
            actor=self.manager,
            user_id=self.member.pk,
            is_active=True,
        )

        with self.assertRaises(PermissionDenied):

            send_message(
                user=stale,
                chat=chat,
                content="Unauthorized stale message",
            )

        self.assertFalse(
            Message.objects.filter(
                chat=chat,
                content="Unauthorized stale message",
            ).exists()
        )

    def test_previous_password_credentials_cannot_send_messages(self):

        self.assign_member()

        chat = get_or_create_public_chat(
            self.project,
        )

        stale = User.objects.get(
            pk=self.member.pk,
        )

        current = User.objects.get(
            pk=self.member.pk,
        )

        current.set_password(
            "ReplacementPassword456!",
        )

        current.save(
            update_fields=["password"],
        )

        with self.assertRaises(PermissionDenied):

            send_message(
                user=stale,
                chat=chat,
                content="Unauthorized old credentials",
            )

        self.assertFalse(
            Message.objects.filter(
                chat=chat,
                content="Unauthorized old credentials",
            ).exists()
        )