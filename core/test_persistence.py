from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from users.models import User
from roles.models import Role
from projects.models import Project
from assignments.models import Assignment
from messaging.models import Chat

from projects.services import create_project

from assignments.services import (
    create_assignment,
    update_assignment_role,
)


@override_settings(
    PASSWORD_HASHERS=[
        "django.contrib.auth.hashers.MD5PasswordHasher",
    ],
)
class PersistenceTests(TestCase):

    @classmethod
    def setUpTestData(cls):

        cls.manager = User.objects.create_user(
            username="persistence_manager",
            email="manager@example.com",
            password="PersistencePassword123!",
            account_type=User.AccountType.MANAGER,
        )

        cls.member = User.objects.create_user(
            username="persistence_member",
            email="member@example.com",
            password="PersistencePassword123!",
            account_type=User.AccountType.MEMBER,
            created_by=cls.manager,
        )

        cls.manager_role, _ = Role.objects.get_or_create(
            code=Role.MANAGER_CODE,
            defaults={
                "name": "Manager",
                "is_active": True,
            },
        )

        cls.developer_role = Role.objects.create(
            code="DEVELOPER",
            name="Developer",
            is_active=True,
        )

        cls.tester_role = Role.objects.create(
            code="TESTER",
            name="Tester",
            is_active=True,
        )

    def make_project(self):

        return Project(
            name="Persistence Project",
            description="Service integration testing",
            start_date=timezone.localdate(),
            estimated_hours=100,
        )

    def persist_project(self):

        return create_project(
            project=self.make_project(),
            user=self.manager,
        )

    # ======================================================
    # PROJECT SERVICES
    # ======================================================

    def test_project_service_creates_project(self):

        project = self.persist_project()

        self.assertTrue(
            Project.objects.filter(
                pk=project.pk,
                created_by=self.manager,
            ).exists()
        )

    def test_project_service_creates_manager_assignment(self):

        project = self.persist_project()

        self.assertEqual(
            Assignment.objects.filter(
                project=project,
                user=self.manager,
                role=self.manager_role,
            ).count(),
            1,
        )

    def test_project_service_creates_public_chat(self):

        project = self.persist_project()

        self.assertEqual(
            Chat.objects.filter(
                project=project,
                is_private=False,
            ).count(),
            1,
        )

    def test_project_service_rejects_existing_project(self):

        project = self.persist_project()

        with self.assertRaises(ValidationError):

            create_project(
                project=project,
                user=self.manager,
            )

        self.assertEqual(
            Project.objects.count(),
            1,
        )

    def test_project_service_requires_manager_role(self):

        with patch(
            "projects.services.Role.objects.filter",
        ) as role_filter:

            role_filter.return_value.first.return_value = None

            with self.assertRaises(ValidationError):

                self.persist_project()

        self.assertEqual(
            Project.objects.count(),
            0,
        )

    def test_project_service_rolls_back_on_chat_failure(self):

        with patch(
            "projects.services.get_or_create_public_chat",
            side_effect=RuntimeError("Forced failure"),
        ):

            with self.assertRaises(RuntimeError):

                self.persist_project()

        self.assertEqual(Project.objects.count(), 0)
        self.assertEqual(Assignment.objects.count(), 0)
        self.assertEqual(Chat.objects.count(), 0)

    # ======================================================
    # ASSIGNMENT SERVICES
    # ======================================================

    def test_assignment_service_creates_assignment(self):

        project = self.persist_project()

        assignment = create_assignment(
            user=self.member,
            project=project,
            role=self.developer_role,
        )

        self.assertTrue(
            Assignment.objects.filter(
                pk=assignment.pk,
                user=self.member,
                project=project,
                role=self.developer_role,
            ).exists()
        )

    def test_assignment_service_rejects_duplicates(self):

        project = self.persist_project()

        create_assignment(
            user=self.member,
            project=project,
            role=self.developer_role,
        )

        with self.assertRaises(ValidationError):

            create_assignment(
                user=self.member,
                project=project,
                role=self.tester_role,
            )

        self.assertEqual(
            Assignment.objects.filter(
                user=self.member,
                project=project,
            ).count(),
            1,
        )

    def test_assignment_service_updates_only_role(self):

        project = self.persist_project()

        assignment = create_assignment(
            user=self.member,
            project=project,
            role=self.developer_role,
        )

        updated = update_assignment_role(
            assignment=assignment,
            role=self.tester_role,
        )

        updated.refresh_from_db()

        self.assertEqual(
            updated.pk,
            assignment.pk,
        )

        self.assertEqual(
            updated.role_id,
            self.tester_role.pk,
        )

        self.assertEqual(
            updated.user_id,
            self.member.pk,
        )

        self.assertEqual(
            updated.project_id,
            project.pk,
        )

    def test_assignment_service_rejects_unsaved_assignment(self):

        with self.assertRaises(ValidationError):

            update_assignment_role(
                assignment=Assignment(),
                role=self.tester_role,
            )